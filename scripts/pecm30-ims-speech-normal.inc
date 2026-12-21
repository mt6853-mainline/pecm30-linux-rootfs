def check_idle_audio(speech, field):
    platform = field(speech, 'cold-platform', 'a{sv}')
    require('failure' not in speech and 'failure' not in platform and
            field(speech, 'phase', 's') == 'idle' and field(speech, 'backend-attached', 'b') is True and
            field(speech, 'normal-channel-release-supported', 'b') is True, 'speech backend not bound')
    for key in ('attempted', 'audio-ready', 'operation-pending', 'shutdown-requested', 'channel-retired',
                'start-inhibited', 'call-quiet-known'):
        require(field(speech, key, 'b') is False, 'not a fresh speech owner: ' + key)
    for key in ('operation-generation', 'call-id', 'transaction-id'):
        require(field(speech, key, 't') == 0, 'prior speech operation: ' + key)
    require(field(platform, 'state', 's') == 'claimed-idle' and field(platform, 'epoch', 'u') == 1 and
            field(platform, 'generation', 'u') == 1 and field(platform, 'negotiated-profile', 'b') is False and
            field(platform, 'requires-cold-opt-in', 'b') is True, 'cold speech claim incomplete')
    profile = field(platform, 'configured-profile', 'a{sv}')
    require(field(profile, 'policy', 's') == 'handset-wired-cold-idle' and
            field(profile, 'modem-pcm-hz', 'u') == 48000 and field(profile, 'volume', 'u') == 0 and
            field(profile, 'output-device', 'u') == 1, 'unexpected initial profile')


def check_service(name, status):
    expected = 0x2210c0 if name == 'ModemManager' else 0x201000
    require(all(int(status[key], 16) == expected for key in ('CapEff', 'CapBnd', 'CapPrm')) and
            not any(int(status[key], 16) for key in ('CapInh', 'CapAmb')) and
            status['Uid'].split() == ['0'] * 4 and status['NoNewPrivs'].strip() == '1', 'unexpected service rights')


def check_channel(helper, boot, modules, manager):
    from types import SimpleNamespace

    net = helper['NET']
    session = net.SessionIdentity
    binding = f"{boot}:{SERIAL}:{modules[session.modules[0]]}:{modules[session.modules[1]]}:1"
    view = SimpleNamespace(read=session.read, parameter=session.parameter, modules=session.modules, binding=binding)
    dropins = command('systemctl', 'show', 'ModemManager', '-p', 'DropInPaths', '--value').split()
    expected = ['/etc/systemd/system/ModemManager.service.d/' + name for name in
                ('20-radio-start.conf', '40-pecm30-ims-stop.conf')]
    require(dropins == expected and sorted(map(str, Path(expected[0]).parent.iterdir())) == expected,
            'additional or missing ModemManager drop-in')
    require(not any(os.path.lexists(Path('/var/lib/pecm30-speech-media', marker))
                    for marker in ('blocked', 'blocked.next')), 'unresolved media guard')
    return net.ColdSpeech.inspect(view, Path('/proc', str(manager[0])), boot, '1')
