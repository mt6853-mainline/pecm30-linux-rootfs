import ctypes
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
import sys
from types import SimpleNamespace


assert __debug__ and 'ims_speech_replay=1' in Path('/proc/cmdline').read_text().split()
assert Path('/real/firmware/devicetree/base/compatible').read_bytes()==b'oppo,pecm30\0linux,dummy-virt\0'
assert os.environ['DBUS_SYSTEM_BUS_ADDRESS']=='unix:path=/run/isolated'
loader=Path('/real/module/speech_replay/parameters')
journal=Path('/var/lib/pecm30-speech-owner')
boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
net=runpy.run_path('/run/scripts/pecm30-ims-netagent.py')
session=net['SessionIdentity']
proof=net['ColdSpeech']
checks=runpy.run_path('/run/check.py')


def simulate_providers():
    assert not Path('/dev/ccci_aud').exists() and not journal.exists()
    library=ctypes.CDLL(None,use_errno=True)
    with Path('/run/speech_replay.ko').open('rb') as module:
        if library.syscall(273,module.fileno(),b'',0):
            raise OSError(ctypes.get_errno(),os.strerror(ctypes.get_errno()))
    subprocess.run(['mount','--bind',loader,'/sys/module/pecm30_md_loader/parameters'],check=True)
    owner=Path('/sys/module/pecm30_md_resource_owner/parameters')
    for name,value in dict(available='Y',pinned='Y',client_ready='Y',release_attempted='N',last_error=0,fault_events=0).items():
        (owner/name).write_text(f'{value}\n')
    proof.endpoint.parent.mkdir(parents=True)
    endpoint=Path('/real/class/misc/ccci_aud/dev').read_text()
    proof.endpoint.write_text(endpoint)
    os.mknod(proof.device,stat.S_IFCHR|0o600,os.makedev(*map(int,endpoint.split(':'))))
    with Path('/etc/group').open('a') as group:
        group.write('audio:x:995:\n')
    journal.mkdir(parents=True,mode=0o700)
    print('initrd root mode:',oct(stat.S_IMODE(os.stat('/').st_mode)),flush=True)
    os.chmod('/',0o555)
    for directory,mode,name in [('/var/lib/pecm30-speech-media',0o2750,'owner.lock'),('/run/pecm30-audio',0o750,'route.lock')]:
        base=Path(directory)
        base.mkdir()
        os.chown(base,0,995)
        base.chmod(mode)
        guard=base/name
        guard.touch()
        os.chown(guard,0,995)
        guard.chmod(0o640)
    log=proof.runs/boot/'runtime/at.log'
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps(dict(transport='ttyCCCI0',binding=identity().binding,completed=3,tty_tx_sent=18,released=True)))


def identity():
    owner,provider=session.provider_identity()
    return SimpleNamespace(parameter=session.parameter,read=session.read,modules=session.modules,
                           binding=f'{boot}:{session.serial}:{owner}:{provider}:1')


def expect(**values):
    snapshot={name:session.read(loader/name) for name in values}
    assert snapshot==values,(snapshot,values)


def manager_proof(phase,process):
    status=json.loads(Path('passive.json' if phase=='claim' else 'stopped.json').read_bytes())['data'][0]
    speech=status['speech-audio']['data']
    print('speech platform:',speech.get('cold-platform'),speech.get('failure'),flush=True)
    checks['check_service']('ModemManager',dict(line.split(':',1) for line in (process/'status').read_text().splitlines()))
    anchor=json.loads(Path('/run/pecm30-gsm-mux/ready.json').read_bytes())['pid']
    mux=Path(f'/proc/{anchor}/status').read_text().splitlines()
    checks['check_service']('pecm30-gsm-mux',dict(line.split(':',1) for line in mux))
    checks['check_idle_audio'](speech,lambda record,name,kind:record[name]['data'])
    expect(ims_speech_state='claimed-idle',speech_released='N',speech_client='Y',replay_retired='-16')
    receipt=json.dumps(proof.inspect(identity(),process,boot,'1'))
    if Path('/run/handoff').exists():
        view=identity()
        handoff=net['SpeechHandoff'](view,process,boot,'1')
        handoff.check(view,process,boot,'1')
        assert handoff.publication[:2]==(2,'channel-idle')
        print('verified sealed speech receipt:',phase,flush=True)
    if phase=='claim':
        Path('claim').write_text(receipt)
    else:
        assert Path('claim').read_text()==receipt
    print('cold ownership verified:',phase,flush=True)


def retirement(process):
    status=json.loads(Path('shutdown.json').read_bytes())['data'][0]
    speech=status['speech-audio']['data']
    assert status['shutdown-requested']['data'] and not status['registered']['data']
    assert all(speech[key]['data'] for key in ('shutdown-requested','channel-retired','start-inhibited'))
    assert not any(speech[key]['data'] for key in ('operation-pending','audio-ready','attempted'))
    expect(ims_speech_state='retired',speech_released='Y',speech_client='N',replay_retired='0',speech_fault='0')
    assert not any((journal/name).exists() for name in ('intent','intent.next'))
    assert str(proof.device) not in {os.readlink(entry) for entry in (process/'fd').iterdir()}
    if Path('/run/handoff').exists():
        expect(ims_speech_owner='unconfirmed')
        assert net['SpeechPublication'].label not in {os.readlink(entry) for entry in (process/'fd').iterdir()}
    print('PrepareShutdown: kernel retirement confirmed',flush=True)


action=sys.argv[1]
rx_count='2' if Path('/run/alive').exists() else '1'
if action=='setup':
    simulate_providers()
    expect(ims_speech_state='unconfirmed',speech_rx_packets=rx_count,speech_tx_packets='0',speech_client='N')
elif action in ('claim','stopped'):
    manager_proof(action,Path('/proc',sys.argv[2]))
elif action=='retired':
    retirement(Path('/proc',sys.argv[2]))
else:
    assert action=='lost' and (journal/'intent').is_file()
    expect(ims_speech_state='unconfirmed',speech_released='N',speech_client='N',replay_retired='-16')
    print('owner lost: retirement refused',flush=True)
if action!='setup':
    expect(speech_shm_ready='Y',speech_usip_ready='Y',speech_rx_packets=rx_count,speech_tx_packets='1',speech_rx_rejected='0',
           speech_tx_records='0',speech_tx_cancelled='0',speech_shm_voice_started='N',speech_shm_params_copied='N')
