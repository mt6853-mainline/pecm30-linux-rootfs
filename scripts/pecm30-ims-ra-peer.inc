def peer_identity():
    entry = PEER / 'pecm30-ims-admission.py'
    require(Path(__file__) == entry, 'wrong client location')
    for directory in PEER.parents:
        info = directory.lstat()
        require(stat.S_ISDIR(info.st_mode) and info.st_uid == 0 and not info.st_mode & 0o022, 'unsafe parent')
    identity = [private(PEER, stat.S_IFDIR, 0o500)]
    require(set(PEER.iterdir()) == {entry, *(PEER / name for name in PAYLOAD)}, 'wrong peer contents')
    for path in (entry, *(PEER / name for name in PAYLOAD)):
        node = private(path, stat.S_IFREG, 0o400)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        require(path == entry or digest == PAYLOAD[path.name], 'wrong peer file: ' + path.name)
        require(private(path, stat.S_IFREG, 0o400) == node, 'peer changed during read')
        identity.append((node, digest))
    return tuple(identity)


def load_peer(reader, files):
    require(files['candidate/plugin'] == PLUGIN and reader['BUILDS']['pecm30_md_loader'] == LOADER,
            'peer does not match release')
    for name in ('pecm30-ims-netagent.py', 'pecm30-netagent-codec.py'):
        require(files['isolated/' + name] == PAYLOAD[name], 'changed protocol')
    identity = peer_identity()
    helper = reader['pinned'](HELPER, PAYLOAD[HELPER.name])
    require(helper['MODULE'] == PEER / 'pecm30-dpmaif.ko' and helper['MODULE_SHA'] == PAYLOAD[helper['MODULE'].name]
            and helper['NOTES'] == {'pecm30_md_loader': LOADER, 'pecm30_dpmaif': DRIVER_NOTE}
            and helper['DRIVER'] == 'pecm30_dpmaif' and peer_identity() == identity, 'unmatched private driver')
    return helper, identity
