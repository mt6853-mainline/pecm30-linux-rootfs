"""Read-only proof for an initial idle voice owner, embedded in a separate IMS helper."""


class ColdSpeech:
    directory = Path('/var/lib/pecm30-speech-owner')
    runs = Path('/var/lib/pecm30-radio-startup/assets/runs')
    device = Path('/dev/ccci_aud')
    endpoint = Path('/sys/class/misc/ccci_aud/dev')
    config = Path('/etc/pecm30-speech.ini')
    policy = ('[speech]\nschema=1\nenabled=true\npolicy=handset-wired-cold-idle\n'
              'catalog-sha256=9132e134e8065e3243ae4c6b83e4dd24ebac3fd39d43f862d45cf3ad77eaf171\n'
              'sample-rate=48000\noutput-device=1\nvolume=0\noperation-timeout-ms=15000\nack-timeout-ms=3000')

    @staticmethod
    def record(binding, epoch, generation, nonce):
        return ("{'schema': <'pecm30-native-speech-owner-v1'>, 'binding': <'" + binding + "'>, "
                f"'epoch': <uint32 {epoch}>, 'generation': <uint32 {generation}>, 'owner': <'{nonce}'>, "
                "'sequence': <uint64 2>, 'phase': <'channel-idle'>, 'call-id': <uint64 0>, "
                "'transaction-id': <uint64 0>, 'kernel-phase': <uint32 0>, 'kernel-flags': <uint32 1>, "
                "'last-ack-id': <uint32 0>, 'expected-call-id': <uint64 0>, 'expected-transaction-id': <uint64 0>}")

    @staticmethod
    def metadata(path, kind, mode):
        info = path.lstat()
        require(kind(info.st_mode) and stat.S_IMODE(info.st_mode) == mode and info.st_uid == 0 and
                (kind == stat.S_ISDIR or info.st_nlink == 1), 'unsafe speech ownership file')
        return info

    @staticmethod
    def descriptors(process, targets):
        held = {}
        for entry in (process / 'fd').iterdir():
            try:
                path = Path(os.readlink(entry))
            except FileNotFoundError:
                continue
            if path not in targets:
                continue
            require(path not in held and os.path.samestat(entry.stat(), targets[path]), 'ambiguous MM speech fd')
            fields = (process / 'fdinfo' / entry.name).read_text(encoding='ascii').splitlines()
            flags, = [int(line.split()[1], 8) for line in fields if line.startswith('flags:')]
            required = os.O_NONBLOCK | os.O_RDWR | os.O_CLOEXEC
            require(flags & (required | os.O_ACCMODE) == required, 'incorrect MM speech fd access')
            if path.name == 'owner.lock':
                locks = [line.split() for line in fields if line.startswith('lock:')]
                info = targets[path]
                number = f'{os.major(info.st_dev):02x}:{os.minor(info.st_dev):02x}:{info.st_ino}'
                require(len(locks) == 1 and locks[0][2:] == ['FLOCK', 'ADVISORY', 'WRITE', process.name,
                                                             number, '0', 'EOF'], 'missing MM speech journal lock')
            held[path] = entry.name
        require(held.keys() == targets.keys(), 'MM no longer owns speech channel and journal')
        return tuple(held[path] for path in targets)

    @classmethod
    def inspect(cls, session, process, boot, generation):
        loader = session.modules[1]
        state = lambda: session.parameter(loader, 'ims_speech_state')
        require(state() == 'claimed-idle' and session.read(cls.config) == cls.policy, 'expected idle cold speech policy')
        for name, value in dict(speech_port='Y', speech_client='Y', speech_released='N', speech_online='Y',
                                speech_fault='0', speech_epoch='1', resource_generation=generation,
                                ims_stop_enabled='Y', ims_stop_stage='0', ims_stop_error='0').items():
            require(session.parameter(loader, name) == value, 'changed speech provider: ' + name)
        log = cls.runs / boot / 'runtime/at.log'
        expected = dict(transport='ttyCCCI0', binding=session.binding, completed=3, tty_tx_sent=18, released=True)
        require(session.read(log) == json.dumps(expected), 'not the same pre-MUX TTY session')
        directory = cls.metadata(cls.directory, stat.S_ISDIR, 0o700)
        intent, lock = cls.directory / 'intent', cls.directory / 'owner.lock'
        journal = cls.metadata(intent, stat.S_ISREG, 0o600)
        guard = cls.metadata(lock, stat.S_ISREG, 0o600)
        require(not guard.st_size and not os.path.lexists(cls.directory / 'intent.next'), 'speech intent changing')
        value = session.read(intent)
        nonce, = re.findall(r"'owner': <'([a-f0-9-]{36})'>", value)
        require(str(uuid.UUID(nonce, version=4)) == nonce and value == cls.record(session.binding, '1', generation, nonce),
                'not an initial idle speech owner')
        device = cls.metadata(cls.device, stat.S_ISCHR, 0o600)
        require(session.read(cls.endpoint) == f'{os.major(device.st_rdev)}:{os.minor(device.st_rdev)}',
                'wrong speech endpoint')
        held = cls.descriptors(process, {lock: guard, cls.device: device})
        paths = ((cls.directory, directory), (intent, journal), (lock, guard), (cls.device, device))
        require(all(os.path.samestat(path.lstat(), info) for path, info in paths) and
                not os.path.lexists(cls.directory / 'intent.next') and session.read(intent) == value and
                state() == 'claimed-idle', 'speech ownership changed during inspection')
        return nonce, held, tuple((info.st_dev, info.st_ino, info.st_ctime_ns) for _, info in paths)
