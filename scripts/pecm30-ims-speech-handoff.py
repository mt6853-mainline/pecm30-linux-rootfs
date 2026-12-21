"""Validate MM's sealed publication and the original speech lease across call steps."""

import fcntl
import hashlib


class SpeechPublication:
    label = '/memfd:pecm30-speech-v1 (deleted)'
    seals = fcntl.F_SEAL_SEAL | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_WRITE
    phases = {'channel-idle', 'parameter-copy-intent', 'route-before-write', 'pcm-prepare-intent',
              'pcm-start-intent', 'on-intent', 'call-active', 'cancel-intent', 'off-intent', 'reset-intent',
              'pcm-stop-intent', 'route-restore-intent', 'media-unblock-intent', 'call-idle'}

    @staticmethod
    def stamp(info):
        seconds, nanos = divmod(info.st_ctime_ns, 1000000000)
        return f'{info.st_dev} {info.st_ino} {seconds} {nanos}'

    @classmethod
    def sealed(cls, process):
        descriptors = []
        for entry in (process / 'fd').iterdir():
            try:
                if os.readlink(entry) == cls.label:
                    descriptors.append(entry)
            except FileNotFoundError:
                continue
        require(len(descriptors) == 1, 'missing or competing MM speech publications')
        entry = descriptors[0]
        with entry.open('rb', buffering=0) as stream:
            info = os.fstat(stream.fileno())
            require(stat.S_ISREG(info.st_mode) and not info.st_nlink and not info.st_uid and
                    stat.S_IMODE(info.st_mode) == 0o400 and 0 < info.st_size <= 512 and
                    fcntl.fcntl(stream.fileno(), fcntl.F_GET_SEALS) & cls.seals == cls.seals,
                    'unsealed speech publication')
            value = stream.read(513)
            require(len(value) == info.st_size and os.readlink(entry) == cls.label and
                    os.path.samestat(entry.stat(), info), 'changed MM speech publication')
        return entry.name, cls.stamp(info), value

    @classmethod
    def read(cls, process, directory, nonce, binding, epoch, generation):
        path = directory / 'intent'
        before = cls.sealed(process)
        parent = ColdSpeech.metadata(directory, stat.S_ISDIR, 0o700)
        journal = ColdSpeech.metadata(path, stat.S_ISREG, 0o600)
        require(not os.path.lexists(directory / 'intent.next') and 0 < journal.st_size <= 65536,
                'incomplete or oversized speech journal')
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC), 'rb') as stream:
            data = stream.read(65537)
            require(len(data) == journal.st_size and os.path.samestat(os.fstat(stream.fileno()), journal),
                    'changed intent during read')
        fields = before[2].decode('ascii').split(' ')
        require(len(fields) == 13 and fields[3] in cls.phases and re.fullmatch('[1-9][0-9]{0,19}', fields[2]),
                'invalid MM speech publication')
        sequence, phase = int(fields[2]), fields[3]
        require(2 <= sequence < 2**64 and (sequence == 2) == (phase == 'channel-idle'), 'bad publication sequence')
        expected = (f'speech-v1 {nonce} {sequence} {phase} {cls.stamp(parent)} {cls.stamp(journal)} '
                    f'{hashlib.sha256(data).hexdigest()}\n').encode('ascii')
        require(before[2] == expected, 'speech publication differs from MM commit')
        prefix = ColdSpeech.record(binding, epoch, generation, nonce).partition("'sequence':")[0]
        prefix += f"'sequence': <uint64 {sequence}>, 'phase': <'{phase}'>, "
        require(data.startswith(prefix.encode('ascii')) and data.endswith(b'}') and b'\0' not in data,
                'speech publication is not for this channel')
        match = re.match(rb"'call-id': <uint64 ([0-9]+)>, 'transaction-id': <uint64 ([0-9]+)>, "
                         rb"'kernel-phase': <uint32 ([0-9]+)>, 'kernel-flags': <uint32 ([0-9]+)>, "
                         rb"'last-ack-id': <uint32 ([0-9]+)>, 'expected-call-id': <uint64 ([0-9]+)>, "
                         rb"'expected-transaction-id': <uint64 ([0-9]+)>", data[len(prefix):])
        require(match is not None, 'incomplete committed speech status')
        require(before == cls.sealed(process) and cls.stamp(parent) == cls.stamp(directory.lstat()) and
                cls.stamp(journal) == cls.stamp(path.lstat()) and not os.path.lexists(directory / 'intent.next'),
                'changing speech publication')
        return sequence, phase, tuple(map(int, match.groups())), before


class SpeechHandoff:
    def __init__(self, session, process, boot, generation):
        self.identity = ColdSpeech.inspect(session, process, boot, generation)
        self.binding = session.binding
        self.boot = boot
        self.generation = generation
        self.process = process
        self.loader = session.modules[1]
        self.tracker = SpeechContinuity(int(generation), session.parameter(self.loader, 'ims_speech_owner'))
        self.publication = None
        self.failed = False
        self.check(session, process, boot, generation)

    def check(self, session, process, boot, generation):
        require(not self.failed, 'speech handoff already lost')
        self.failed = True
        require((self.binding, self.process, self.boot, self.generation) == (session.binding, process, boot, generation),
                'speech session replaced')
        for attempt in range(4):
            try:
                captured = self.capture(session)
                break
            except (FileNotFoundError, InterfaceError):
                if attempt == 3:
                    raise
                time.sleep(0.005)
        publication, owner = captured
        sequence, phase, status, stamp = publication
        if self.publication is None:
            require(sequence == 2 and ColdSpeech.inspect(session, process, boot, generation) == self.identity,
                    'cannot adopt a live speech session')
        else:
            require(sequence > self.publication[0] or publication == self.publication,
                    'speech publication replaced or reversed')
        try:
            kernel = self.tracker.observe(owner)
        except ValueError as error:
            raise InterfaceError('speech kernel continuity lost') from error
        call, transaction, state, flags, ack, expected_call, expected_transaction = status
        require(call <= kernel.call <= call + 1 and transaction <= kernel.transaction <= transaction + 1 and
                flags & 1 and not flags & ~15, 'speech journal is not current')
        if phase in ('channel-idle', 'call-active', 'call-idle'):
            require((call, transaction, state, flags, ack) ==
                    (kernel.call, kernel.transaction, kernel.phase, kernel.flags, kernel.ack) and
                    (expected_call, expected_transaction) == (call, transaction) and
                    state == (3 if phase == 'call-active' else 0) and (phase == 'channel-idle') == (call == 0),
                    'speech journal and stable kernel state disagree')
        elif phase == 'on-intent':
            require((expected_call, expected_transaction) == (call + 1, transaction + 1) and
                    (kernel.call, kernel.transaction) in ((call, transaction), (expected_call, expected_transaction)),
                    'foreign ON transaction')
        elif phase == 'off-intent':
            require((expected_call, expected_transaction) == (call, transaction + 1) and kernel.call == call,
                    'foreign OFF transaction')
        else:
            require((kernel.call, kernel.transaction) == (call, transaction), 'unexpected transaction advance')
        self.publication = publication
        self.failed = False

    def capture(self, session):
        nonce, held, original = self.identity
        directory = ColdSpeech.directory
        lock = directory / 'owner.lock'
        device = ColdSpeech.device
        owner = session.parameter(self.loader, 'ims_speech_owner')
        require(session.read(ColdSpeech.config) == ColdSpeech.policy, 'speech policy replaced')
        expected = dict(transport='ttyCCCI0', binding=self.binding, completed=3, tty_tx_sent=18, released=True)
        require(session.read(ColdSpeech.runs / self.boot / 'runtime/at.log') == json.dumps(expected), 'TTY session changed')
        for name, value in dict(speech_port='Y', speech_client='Y', speech_released='N', speech_online='Y',
                                speech_fault='0', speech_epoch='1', resource_generation=self.generation,
                                ims_stop_enabled='Y', ims_stop_stage='0', ims_stop_error='0').items():
            require(session.parameter(self.loader, name) == value, 'changed speech provider: ' + name)
        directory_info = ColdSpeech.metadata(directory, stat.S_ISDIR, 0o700)
        guard = ColdSpeech.metadata(lock, stat.S_ISREG, 0o600)
        endpoint = ColdSpeech.metadata(device, stat.S_ISCHR, 0o600)
        require(original[0][:2] == (directory_info.st_dev, directory_info.st_ino) and not guard.st_size and
                original[2:] == tuple((info.st_dev, info.st_ino, info.st_ctime_ns) for info in (guard, endpoint)) and
                session.read(ColdSpeech.endpoint) == f'{os.major(endpoint.st_rdev)}:{os.minor(endpoint.st_rdev)}',
                'speech directory, guard or endpoint replaced')
        publication = SpeechPublication.read(self.process, directory, nonce, self.binding, '1', self.generation)
        require(ColdSpeech.descriptors(self.process, {lock: guard, device: endpoint}) == held and
                owner == session.parameter(self.loader, 'ims_speech_owner') and
                publication[3] == SpeechPublication.sealed(self.process), 'changed channel during speech proof')
        return publication, owner
