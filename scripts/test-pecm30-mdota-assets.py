#!/usr/bin/env python3
"""Offline EROFS fixture, byte preservation and hostile-boundary tests for MDOTA."""

import argparse
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
SPECIFICATION = importlib.util.spec_from_file_location('mdota_build', ROOT / 'scripts/build-pecm30-mdota-assets.py')
BUILD = importlib.util.module_from_spec(SPECIFICATION)
SPECIFICATION.loader.exec_module(BUILD)
FIXTURE_BYTES = {
    'MTK_MD_OTA_CONFIG.ini': b'[Critical]\r\nTagName=\r\n\x00\xff\r\n',
    'MTK_OPOTA_GENERAL.mcfopota': b'\x00GENERAL\xff\r\n',
    'MTK_OPOTA_SBPID_1.mcfopota': b'\xfeSBPID1\x00\r\n',
    'MTK_OTA_CMCC.mcfota': bytes(range(256)),
}


class MdotaTests(unittest.TestCase):
    def setUp(self):
        with BUILD.private_root(BUILD.OUT_ROOT):
            self.temporary = tempfile.TemporaryDirectory(prefix='tests-', dir=BUILD.OUT_ROOT)
        self.addCleanup(self.temporary.cleanup)
        self.work = Path(self.temporary.name)
        self.refusals = 0

    def fixture(self, mutate=None):
        directory = Path(tempfile.mkdtemp(prefix='fixture-', dir=self.work))
        source = directory / 'source'
        mdota = source / 'etc/mdota'
        mdota.mkdir(mode=0o700, parents=True)
        for name, content in FIXTURE_BYTES.items():
            BUILD.write_new(mdota / name, content)
        outside = source / 'vendor/etc/mdota'
        outside.mkdir(mode=0o700, parents=True)
        BUILD.write_new(outside / 'MTK_OUTSIDE.ini', b'must never appear in the package')
        BUILD.write_new(source / 'etc/MTK_OUTSIDE.ini', b'outside the selected directory')
        if mutate:
            mutate(mdota)
        image = directory / 'vendor.erofs'
        subprocess.run(['/usr/bin/mkfs.erofs', '--quiet', '-T0', '--all-root',
                        '-U00000000-0000-0000-0000-000000000001', str(image), str(source)],
                       check=True, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, timeout=30,
                       env={'LC_ALL': 'C', 'PATH': '/usr/bin:/bin'})
        return image

    def settings(self, image, **changes):
        values = {'SOURCE': image, 'SOURCE_SIZE': image.stat().st_size,
                  'SOURCE_SHA256': BUILD.digest_bytes(image.read_bytes()),
                  'OUT_ROOT': self.work / 'output', 'ARTIFACT_ROOT': self.work / 'reports'}
        values.update(changes)
        return patch.multiple(BUILD, **values)

    def assert_refused(self, image, pattern=None, **changes):
        self.refusals += 1
        name = f'refused-{self.refusals}'
        with self.settings(image, **changes):
            with self.assertRaises((ValueError, OSError, UnicodeError)) as caught:
                BUILD.build(name)
            if pattern:
                self.assertRegex(str(caught.exception), pattern)
            self.assertFalse((BUILD.OUT_ROOT / name / 'manifest.json').exists())
            self.assertFalse((BUILD.ARTIFACT_ROOT / name / 'build.json').exists())

    def test_fixed_current_image_pins_and_paths(self):
        self.assertEqual(BUILD.SOURCE_SIZE, 389038080)
        self.assertEqual(BUILD.SOURCE_SHA256, 'a8d147f28916ac676791c6dafdfc4bbc2a111700296e3d738df510d245a093b0')
        self.assertEqual(BUILD.SOURCE, ROOT / 'artifacts/pecm30-modem-sim-20261207/vendor-ril/live-vendor.erofs')
        self.assertEqual(BUILD.OUT_ROOT, ROOT / 'out/pecm30-mdota-assets-20261211')
        self.assertEqual(BUILD.ARTIFACT_ROOT, ROOT / 'artifacts/pecm30-mdota-assets-20261211')

    def test_real_fixture_extraction_boundary_and_exact_binary_bytes(self):
        image = self.fixture()
        before = image.read_bytes()
        with self.settings(image):
            report = BUILD.build()
            output = BUILD.OUT_ROOT / 'assets'
            manifest = json.loads((output / 'manifest.json').read_bytes())
            self.assertEqual(manifest['file_count'], len(FIXTURE_BYTES))
            self.assertEqual(manifest['total_file_bytes'], sum(map(len, FIXTURE_BYTES.values())))
            self.assertEqual({entry['name'] for entry in manifest['files']}, set(FIXTURE_BYTES))
            self.assertEqual(manifest['source']['sha256_before'], manifest['source']['sha256_after'])
            self.assertEqual(manifest['status'], 'candidate-not-deployed')
            limitations = ' '.join(manifest['limitations'])
            for phrase in ('sole registration root cause', 'unproven', 'before MD initialization', 'separately gated'):
                self.assertIn(phrase, limitations)
            self.assertEqual(report['tar_sha256'], BUILD.digest_bytes((output / 'mdota.tar').read_bytes()))
            for name, content in FIXTURE_BYTES.items():
                self.assertEqual((output / 'tree/vendor/etc/mdota' / name).read_bytes(), content)
            self.assertEqual(image.read_bytes(), before)
            self.assertFalse(list(output.glob('scratch-*')))

    def test_reproducible_tar_root_ownership_readonly_modes_and_checksums(self):
        image = self.fixture()
        with self.settings(image):
            BUILD.build('first')
            BUILD.build('second')
            first, second = BUILD.OUT_ROOT / 'first', BUILD.OUT_ROOT / 'second'
            for name in ('mdota.tar', 'manifest.json', 'SHA256SUMS'):
                self.assertEqual((first / name).read_bytes(), (second / name).read_bytes())
            with tarfile.open(first / 'mdota.tar', 'r:') as archive:
                members = archive.getmembers()
                self.assertEqual([entry.name for entry in members], sorted(entry.name for entry in members))
                self.assertEqual({entry.name for entry in members if entry.isdir()},
                                 {'vendor', 'vendor/etc', 'vendor/etc/mdota'})
                self.assertEqual({entry.name for entry in members if entry.isfile()},
                                 {f'vendor/etc/mdota/{name}' for name in FIXTURE_BYTES})
                for entry in members:
                    self.assertEqual((entry.uid, entry.gid, entry.mtime), (0, 0, 0))
                    self.assertEqual((entry.uname, entry.gname), ('root', 'root'))
                    self.assertEqual(entry.mode, 0o555 if entry.isdir() else 0o444)
                    self.assertFalse(entry.issym() or entry.islnk())
                    if entry.isfile():
                        self.assertEqual(archive.extractfile(entry).read(), FIXTURE_BYTES[Path(entry.name).name])
            for line in (first / 'SHA256SUMS').read_text().splitlines():
                digest, name = line.split('  ', 1)
                self.assertEqual(BUILD.digest_bytes((first / name).read_bytes()), digest)
            for root in (BUILD.OUT_ROOT, BUILD.ARTIFACT_ROOT):
                for path in (root, *root.rglob('*')):
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700 if path.is_dir() else 0o600)

    def test_existing_run_is_never_overwritten(self):
        image = self.fixture()
        with self.settings(image):
            BUILD.build()
            manifest = (BUILD.OUT_ROOT / 'assets/manifest.json').read_bytes()
            with self.assertRaises(FileExistsError):
                BUILD.build()
            self.assertEqual((BUILD.OUT_ROOT / 'assets/manifest.json').read_bytes(), manifest)

    def test_output_traversal_and_absolute_names_are_refused(self):
        for name in ('', '.', '..', '../escape', '/tmp/escape', 'a/b', 'a\\b', 'a\n', '-option'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                BUILD.build(name)

    def test_output_symlink_is_refused(self):
        image = self.fixture()
        outside = self.work / 'outside'
        outside.mkdir(mode=0o700)
        (self.work / 'output').symlink_to(outside, target_is_directory=True)
        self.assert_refused(image)
        self.assertEqual(list(outside.iterdir()), [])

    def test_output_parent_symlink_is_refused(self):
        image = self.fixture()
        outside = self.work / 'outside'
        outside.mkdir(mode=0o700)
        alias = self.work / 'alias'
        alias.symlink_to(outside, target_is_directory=True)
        self.assert_refused(image, OUT_ROOT=alias / 'output')
        self.assertEqual(list(outside.iterdir()), [])

    def test_existing_output_permissions_are_not_changed(self):
        image = self.fixture()
        output = self.work / 'output'
        output.mkdir(mode=0o700)
        output.chmod(0o755)
        self.assert_refused(image, '0700')
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o755)

    def test_source_symlink_is_refused(self):
        image = self.fixture()
        alias = self.work / 'alias.erofs'
        alias.symlink_to(image)
        self.assert_refused(image, SOURCE=alias)

    def test_source_parent_symlink_is_refused(self):
        image = self.fixture()
        alias = self.work / 'alias'
        alias.symlink_to(image.parent, target_is_directory=True)
        self.assert_refused(image, SOURCE=alias / image.name)

    def test_hardlinked_source_is_refused(self):
        image = self.fixture()
        os.link(image, self.work / 'image-hardlink')
        self.assert_refused(image, 'hardlinks')

    def test_nonregular_source_fifo_does_not_block(self):
        image = self.fixture()
        fifo = self.work / 'fifo'
        os.mkfifo(fifo, 0o600)
        self.assert_refused(image, 'regular file', SOURCE=fifo)

    def test_wrong_image_size_is_refused_before_tool_execution(self):
        image = self.fixture()
        with patch.object(BUILD, 'dump_image') as dump:
            self.assert_refused(image, 'size', SOURCE_SIZE=image.stat().st_size + 1)
            dump.assert_not_called()

    def test_wrong_image_hash_is_refused_before_tool_execution(self):
        image = self.fixture()
        with patch.object(BUILD, 'dump_image') as dump:
            self.assert_refused(image, 'SHA256', SOURCE_SHA256='0' * 64)
            dump.assert_not_called()

    def test_image_changes_during_hashing_are_refused(self):
        image = self.fixture()
        original = BUILD.digest_fd

        def changed(descriptor):
            digest = original(descriptor)
            with image.open('r+b') as stream:
                stream.write(b'X')
            return digest

        with patch.object(BUILD, 'digest_fd', side_effect=changed):
            self.assert_refused(image, 'changed')

    def test_image_changes_during_extraction_are_refused(self):
        image = self.fixture()
        original = BUILD.extract_assets

        def changed(descriptor, scratch):
            assets = original(descriptor, scratch)
            with image.open('r+b') as stream:
                stream.write(b'X')
            return assets

        with patch.object(BUILD, 'extract_assets', side_effect=changed):
            self.assert_refused(image, 'changed')

    def test_final_hash_is_checked_independently_of_metadata(self):
        image = self.fixture()
        with self.settings(image), BUILD.opened_source() as (descriptor, baseline):
            with image.open('r+b') as stream:
                stream.write(b'X')
            with patch.object(BUILD, 'fingerprint', return_value=('unchanged-metadata',)):
                with self.assertRaisesRegex(ValueError, 'SHA256'):
                    BUILD.verify_source(descriptor, baseline)

    def test_source_hash_read_rejects_growth_and_truncation(self):
        image = self.fixture()
        with self.settings(image), BUILD.opened_source() as (descriptor, _baseline):
            with patch.object(BUILD, 'SOURCE_SIZE', image.stat().st_size - 1):
                with self.assertRaisesRegex(ValueError, 'grew'):
                    BUILD.digest_fd(descriptor)
            with patch.object(BUILD, 'SOURCE_SIZE', image.stat().st_size + 1):
                with self.assertRaisesRegex(ValueError, 'truncated'):
                    BUILD.digest_fd(descriptor)

    def test_open_fd_survives_path_swap_and_final_verification_refuses_it(self):
        image = self.fixture()
        with self.settings(image), BUILD.opened_source() as (descriptor, baseline):
            original = image.with_name('original.erofs')
            image.rename(original)
            BUILD.write_new(image, b'replaced pathname must never reach the extractor')
            assets = BUILD.extract_assets(descriptor, self.work)
            self.assertEqual(assets, FIXTURE_BYTES)
            with self.assertRaisesRegex(ValueError, 'changed|replaced'):
                BUILD.verify_source(descriptor, baseline)

    def test_missing_required_assets_including_cmcc_are_refused(self):
        for name in sorted(FIXTURE_BYTES):
            with self.subTest(name=name):
                image = self.fixture(lambda directory: (directory / name).unlink())
                self.assert_refused(image, 'required stock assets')

    def test_asset_symlink_is_refused(self):
        image = self.fixture(lambda directory: (directory / 'MTK_LINK.ini').symlink_to('../MTK_OUTSIDE.ini'))
        self.assert_refused(image, 'links|nonregular')

    def test_asset_hardlink_alias_is_refused(self):
        image = self.fixture(lambda directory: os.link(directory / 'MTK_MD_OTA_CONFIG.ini', directory / 'MTK_ALIAS.ini'))
        self.assert_refused(image, 'hardlink')

    def test_asset_hardlink_outside_selected_directory_is_refused(self):
        image = self.fixture(lambda directory: os.link(directory / 'MTK_MD_OTA_CONFIG.ini', directory.parent / 'outside-link'))
        self.assert_refused(image, 'hardlink')

    def test_nested_extra_directory_is_refused(self):
        def nested(directory):
            child = directory / 'MTK_NESTED.ini'
            child.mkdir(mode=0o700)
            BUILD.write_new(child / 'MTK_ESCAPE.ini', b'nested payload')

        self.assert_refused(self.fixture(nested), 'flat directory|extra directories')

    def test_nonregular_asset_fifo_is_refused(self):
        self.assert_refused(self.fixture(lambda directory: os.mkfifo(directory / 'MTK_FIFO.ini', 0o600)), 'nonregular')

    def test_unsafe_asset_basenames_are_refused(self):
        for name in ('MTK_bad..ini', 'MTK_bad\\evil.ini', 'MTK_bad name.ini',
                     'MTK_bad;command.ini', 'MTK_é.ini', '.hidden', 'other.ini'):
            with self.subTest(name=name):
                image = self.fixture(lambda directory: BUILD.write_new(directory / name, b'hostile name'))
                self.assert_refused(image)

    def test_file_count_is_bounded(self):
        image = self.fixture(lambda directory: BUILD.write_new(directory / 'MTK_EXTRA.ini', b'extra'))
        self.assert_refused(image, 'count', MAX_FILES=len(FIXTURE_BYTES))

    def test_individual_file_size_is_bounded(self):
        self.assert_refused(self.fixture(), 'size exceeds', MAX_FILE_BYTES=128)

    def test_aggregate_file_size_is_bounded(self):
        self.assert_refused(self.fixture(), 'size exceeds', MAX_TOTAL_BYTES=sum(map(len, FIXTURE_BYTES.values())) - 1)

    def test_malformed_and_traversal_directory_rows_are_refused(self):
        image = self.fixture()
        with self.settings(image), BUILD.opened_source() as (descriptor, _baseline):
            listing = BUILD.dump_image(descriptor, ['--ls', '--path=/etc/mdota'], BUILD.MAX_METADATA_BYTES, self.work)
        for row in ('9999 1 ../MTK_ESCAPE.ini', '9999 1 /MTK_ESCAPE.ini',
                    '9999 1 MTK_/ESCAPE.ini', '9999 1 MTK_BAD.ini trailing', 'unparseable'):
            with self.subTest(row=row), self.assertRaises(ValueError):
                BUILD.directory_entries(listing + (row + '\n').encode('ascii'))
        duplicated = listing + b'9999 1 MTK_MD_OTA_CONFIG.ini\n'
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            BUILD.directory_entries(duplicated)

    def test_truncated_file_content_is_refused(self):
        image = self.fixture()
        original = BUILD.dump_image

        def truncated(descriptor, arguments, limit, scratch):
            content = original(descriptor, arguments, limit, scratch)
            return content[:-1] if '--cat' in arguments else content

        with patch.object(BUILD, 'dump_image', side_effect=truncated):
            self.assert_refused(image, 'content length')

    def test_inode_listing_disagreement_is_refused(self):
        image = self.fixture()
        original = BUILD.dump_image

        def wrong_inode(descriptor, arguments, limit, scratch):
            content = original(descriptor, arguments, limit, scratch)
            if len(arguments) == 1 and arguments[0].startswith('--path='):
                return re.sub(rb'NID: [0-9]+', b'NID: 9999999', content)
            return content

        with patch.object(BUILD, 'dump_image', side_effect=wrong_inode):
            self.assert_refused(image, 'inode changed')

    def test_tool_output_is_bounded(self):
        image = self.fixture()
        with self.settings(image), BUILD.opened_source() as (descriptor, _baseline):
            with self.assertRaisesRegex(ValueError, 'output bound'):
                BUILD.dump_image(descriptor, ['--ls', '--path=/etc/mdota'], 32, self.work)

    def test_corrupt_pinned_fixture_tool_failure_is_refused(self):
        image = self.fixture()
        with image.open('r+b') as stream:
            stream.seek(1024)
            stream.write(b'BROKEN')
        self.assert_refused(image, 'dump.erofs failed')

    def test_tool_timeout_is_reported_without_manifest(self):
        image = self.fixture()
        with self.settings(image), patch.object(BUILD.subprocess, 'run', side_effect=subprocess.TimeoutExpired('dump.erofs', 30)):
            with self.assertRaises(subprocess.TimeoutExpired):
                BUILD.build()
            self.assertFalse((BUILD.OUT_ROOT / 'assets/manifest.json').exists())

    def test_evidence_must_confirm_missing_directory(self):
        evidence = self.work / 'evidence'
        evidence.mkdir(mode=0o700)
        BUILD.write_new(evidence / 'device-fs-log.json', BUILD.json_bytes({'lines': []}))
        BUILD.write_new(evidence / 'device-vendor-paths.json', BUILD.json_bytes({'paths': {'/vendor/etc/mdota': {}}}))
        with patch.object(BUILD, 'EVIDENCE_ROOT', evidence):
            with self.assertRaisesRegex(ValueError, 'authoritative evidence'):
                BUILD.read_evidence()

    def test_cli_has_no_source_override_or_deployment_action(self):
        for argument in ('--source', '--install', '--deploy', '--mount', '--device', '--execute'):
            with self.subTest(argument=argument), patch.object(sys, 'argv', ['build', argument]), \
                    patch.object(sys, 'stderr', io.StringIO()), patch.object(BUILD, 'build') as build:
                with self.assertRaises(SystemExit) as caught:
                    BUILD.main()
                self.assertEqual(caught.exception.code, 2)
                build.assert_not_called()


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report-name', default='tests', help='new artifact report basename')
    arguments = parser.parse_args()
    if not BUILD.RUN_PATTERN.fullmatch(arguments.report_name):
        parser.error('report name must be a safe single basename')
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(MdotaTests)
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    log = stream.getvalue().encode('utf-8')
    sys.stderr.write(stream.getvalue())
    report = {'tests_run': result.testsRun, 'failures': len(result.failures),
              'errors': len(result.errors), 'skipped': len(result.skipped),
              'successful': result.wasSuccessful(), 'hardware_access': False,
              'fixtures': 'locally generated EROFS; dump.erofs and mkfs.erofs host tools only',
              'test_log_sha256': BUILD.digest_bytes(log)}
    with BUILD.new_run(BUILD.ARTIFACT_ROOT, arguments.report_name) as output:
        BUILD.write_new(output / 'tests.log', log)
        BUILD.write_new(output / 'tests.json', BUILD.json_bytes(report))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if result.wasSuccessful() else 1


if __name__ == '__main__':
    sys.exit(main())
