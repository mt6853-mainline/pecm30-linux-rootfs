import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import threading
import time


assert os.geteuid()==0 and os.environ['DBUS_SYSTEM_BUS_ADDRESS']=='unix:path=/run/isolated'
assert not Path('/sys/module').exists() and not Path('/var/lib').exists() and not Path('/run/dbus').exists()
before=int(sys.argv[1])
detach=sys.argv[2]=='detach'
readback=sys.argv[2]=='readback'
settle=Path('/run/settle').is_file()
assert not settle or readback
queries=[]
enabled=None
confirmed=None
assert os.stat('/proc/self/ns/net').st_ino != before and socket.if_nameindex()==[(1,'lo')]
spec=importlib.util.spec_from_file_location('fixture', '/run/scripts/test-pecm30-ims-private.py')
fixture=importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixture)


def observe_mapping(helper, dma, journal, namespace, binding):
    start = dma.start

    def observed_start():
        journal('creating')
        journal('loading', netns=namespace)
        journal('starting')
        start()
        journal('running')
        index = socket.if_nametoindex('ccmni0')
        journal('ready', helper.NET.Receipt(binding, namespace, index, 0, 0, True, True))
        previous = dma.agent.journal

        def record(*event):
            previous(*event)
            journal(*event)

        dma.agent.journal = record

    dma.start = observed_start


def session(binary,scenario,original,tun):
    helper=fixture.PRIVATE
    helper.STATE.mkdir(mode=0o700)
    with socket.socket(socket.AF_UNIX,socket.SOCK_SEQPACKET) as listener:
        listener.bind(str(helper.SOCKET))
        helper.SOCKET.chmod(0o600)
        listener.listen(1)
        journal = None
        if Path('/run/admission.py').is_file():
            journal = helper.Journal(Path('/run/fixture-events.jsonl'))
            journal('listening')
        Path('/run/helper-ready').touch()
        peer,_=listener.accept()
        with peer,fixture.patch.object(fixture.NET.PrivateInterface,'original_namespace',return_value=original):
            verb,binding,transaction=helper.receive(peer).split(' ')
            assert verb=='BEGIN-PREFIX-V1' and binding.startswith(Path('/proc/sys/kernel/random/boot_id').read_text().strip()+':')
            assert len(transaction)==36
            dma=fixture.SimulatedDma(scenario,tun)
            if readback:
                original_slot=dma.link.read_slot
                def delayed_slot():
                    if not getattr(dma.link,'arrived',False):
                        elapsed=time.monotonic()-enabled
                        if elapsed<55:
                            return f'waiting generation={dma.link.generation}'
                        assert len(queries)==2 and 11<queries[1]<25
                        dma.link.received=dma.link.clock()
                        dma.link.arrived=True
                        print('readback: prefix ready',round(elapsed,3),flush=True)
                    return original_slot()
                dma.link.read_slot=delayed_slot
            if Path('/run/speech.py').is_file():
                manager,uid,gid=struct.unpack('3i',peer.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,struct.calcsize('3i')))
                assert uid==gid==0 and manager>1
                start=int(Path(f'/proc/{manager}/stat').read_text().rpartition(')')[2].split()[19])
                helper.check_manager(manager,start,sys.argv[3])
                owner=helper.NET.SessionIdentity(binding,transaction,manager,start)
                namespace=os.stat('/proc/self/ns/net').st_ino
                def guard():
                    with fixture.patch.object(helper.NET.PrivateInterface,'original_namespace',return_value=namespace):
                        owner.check_owner()
                guard()
                dma.guard=guard
                if journal:
                    journal('accepted', binding=binding, transaction=transaction)
                    observe_mapping(helper, dma, journal, namespace, binding)
                print('MM peer and both leases verified',flush=True)
            try:
                helper.serve(peer,dma)
            except fixture.NET.InterfaceError as error:
                assert detach and str(error)=='interface confirmation rejected; release unproved'
                assert dma.held and not dma.released
                Path('/run/held').touch()
                return
            finally:
                if journal:
                    journal.stream.close()
                print('agent events:',[event[0] for event in dma.events],flush=True)
            assert dma.released and any(event[0]=='prefix-derived' for event in dma.events)
            Path('/run/released').touch()


fixture.session=session
threading.Thread(target=fixture.tunnel,args=(None,'prefix-absent' if detach else 'prefix-infinite',before),daemon=True).start()
for iteration in range(60):
    if Path('/run/helper-ready').exists():
        break
    time.sleep(0.05)
assert Path('/run/helper-ready').exists()
ports = ['gsmtty'+str(number) for number in (1,2,3,5,59,45,44,58)]
terminals={}
descriptors=[]
for name in ['ttyCCCI0', *ports]:
    node=Path('/dev',name)
    if Path('/run/readback').exists() and name in ('gsmtty3','gsmtty59'):
        master,slave=os.openpty()
        node.touch(exist_ok=False)
        subprocess.run(['mount','--bind',os.ttyname(slave),node],check=True)
        terminals[name]=master
        descriptors.append(node.open('r+b',buffering=0))
        os.close(slave)
        assert os.readlink(f'/proc/self/fd/{descriptors[-1].fileno()}')==str(node)
    else:
        descriptors.append(node.open('xb'))
for name, parameter, value in [('resource_owner','generation','1'), ('loader','md_exceptions','0')]:
    directory = Path('/sys/module/pecm30_md_' + name, 'parameters')
    directory.mkdir(parents=True)
    (directory/parameter).write_text(value+'\n')
mux = Path('/run/pecm30-gsm-mux')
mux.mkdir(mode=0o700)
anchor=None
if Path('/run/speech.py').is_file():
    anchor=subprocess.Popen(['setpriv','--bounding-set=-all,+sys_admin,+net_admin','--no-new-privs',
                             '--inh-caps=-all','--ambient-caps=-all','--','sleep','150'],
                            pass_fds=[stream.fileno() for stream in descriptors])
    for stream in descriptors:
        stream.close()
    for iteration in range(100):
        if Path(f'/proc/{anchor.pid}/comm').read_text().strip()=='sleep':
            break
        time.sleep(0.02)
    assert anchor.poll() is None
pid=anchor.pid if anchor else os.getpid()
(mux / 'ready.json').write_text(json.dumps(dict(serial='PECM30TEST000001',pid=pid,
    starttime=Path(f'/proc/{pid}/stat').read_text().rpartition(')')[2].split()[19],base=0,ports=ports,
    physical='/dev/ttyCCCI0',pdp_activated=False,ims_anchor='cold-before-probe-v1')))
answers={
    'AT+CFUN?': '+CFUN: 1','AT+CPIN?': '+CPIN: READY','AT+GCAP': '+GCAP: +CGSM','AT+CGMI':'Virtual',
    'AT+CGMM':'Isolated','AT+CGMR':'0.1','AT+CSCS?':'+CSCS: "IRA"','AT+CSCS=?':'+CSCS: ("IRA","GSM")',
    'AT+CLCK="SC",2':'+CLCK: 0','AT+CLCK=?':'+CLCK: ("SC")',
    'AT+EMDVER?':'+EMDVER: "IMS over 3gpp","3"\r\n+EMDVER: "MD_MultiHoming","1"\r\n+EMDVER: "MD_RSRA","1"',
    'AT+EMULTIIMS?':'+EMULTIIMS: 2','AT+CIREP?':'+CIREP: 1,1','AT+CIREG?':'+CIREG: 0,0,0',
    'AT+ECFGGET="report_eimsreginfo_urc"':'+ECFGGET:"report_eimsreginfo_urc","1"',
    'AT+CREG?':'+CREG: 2,1,"0001","00000002",7','AT+CGREG?':'+CGREG: 2,1,"0001","00000002",7',
    'AT+CEREG?':'+CEREG: 2,1,"0001","00000002",7','AT+COPS?':'+COPS: 0,2,"46000",7',
    'AT+CSQ':'+CSQ: 22,99', 'AT+CGATT?':'+CGATT: 1',
}
simple={'AT','AT+CMEE=1','ATE0','ATZ','ATV1','ATQ0 V1 E0','ATX4','AT+CLCC=?','AT+CLCC','AT+CFUN=1',
        'AT+CSCS="IRA"','AT+CSCS="GSM"','AT+CREG=2','AT+CGREG=2','AT+CEREG=2','AT+COPS=3,2'}
simple.update(('AT+EIMSPDN="onoff",1','AT+EIMSPDN="onoff",0','AT+EIMSRCS=0,0','AT+EMDRSRA=1','AT+EIFCONFIG=3',
               'AT+EIF=100,"ifst","up",2','AT+EIF=100,"ifst","down",0','AT+CREG=0','AT+CGREG=0','AT+CEREG=0'))
if Path('/run/regrant').is_file():
    storage='("SM", "ME", "SM_P", "ME_P", "MT")'
    answers.update({
        'AT+CNMI=?':'+CNMI: (0-3), (0-3), (0,2,3), (0,1), (0,1)',
        'AT+CPMS=?':'+CPMS: '+', '.join([storage]*3),
        'AT+CPMS?':'+CPMS: "SM", 0, 50, "SM", 0, 50, "SM", 0, 50',
        'AT+CPMS="SM"':'+CPMS: 0, 50, 0, 50, 0, 50',
        'AT+CPMS="ME"':'+CPMS: 0, 50, 0, 50, 0, 50',
        'AT+CMGF=?':'+CMGF: (0,1)',
        'AT+CSMS=1':'+CSMS: 1, 1, 1',
    })
    simple.update(('AT+CMGF=0','AT+CMGL=4','AT+CNMI=1,2,2,1,1'))
channels={}
reporting=0
configured=False
probe=sys.argv[2]=='vops-probe'
late=probe or settle or sys.argv[2] in ('volte-vonr-sms','vops-lost','vops-recovered')
profile='AT+EIMSCFG='+('3' if late or readback else '1')+',0,0,0,1,1'
if late or readback:
    answers['AT+CEREG?']='+CEREG: 2,1,"0001","00000002",11'
    answers['AT+COPS?']='+COPS: 0,2,"46000",11'


def notify(name,line):
    channels[name].sendall(('\r\n'+line+'\r\n').encode('ascii'))


def signal_support(enabled, revision):
    notify('gsmtty2', '+CIREPI: 1,0' if enabled else '+CIREPI: 0,1')
    manager='org.freedesktop.ModemManager1'
    deadline=time.monotonic()+1.5
    while time.monotonic()<deadline:
        output=subprocess.check_output(['busctl','--address=unix:path=/run/isolated','--auto-start=no','--json=short',
              'call',manager,'/org/freedesktop/ModemManager1/Modem/0',manager+'.Modem.Pecm30.Ims','GetStatus'], timeout=1)
        status=json.loads(output)['data'][0]
        if status['vops-indication-revision']['data']==revision:
            assert status['vops-supported']['data'] is enabled and not status['voice-available']['data']
            assert status['configuration-control']['data']['command-pending']['data']
            return
        time.sleep(0.01)
    raise AssertionError('VoPS notification missing on gsmtty2')


def register_late():
    time.sleep(0.65)
    assert configured
    notify('gsmtty5','+EIREG: 1,0,0,0,0,5,0,2')
    if sys.argv[2] in ('vops-lost','vops-recovered'):
        notify('gsmtty5','+CIREPI: 0,1')
    time.sleep(0.05)
    notify('gsmtty5','+CIREGU: 1,5')
    print('virtual: NR registration indication after ipadd',flush=True)


def withdraw():
    time.sleep(0.8)
    notify('gsmtty2','+CGEV: NW DETACH')
    time.sleep(0.25)
    notify('gsmtty44','+EIF: 100, ifdown, 0')


def events(up):
    time.sleep(0.10)
    if up:
        notify('gsmtty2','+EDRETRY: "ims"')
        time.sleep(0.04)
        notify('gsmtty44','+EIF: 100, ifup, 2, FE:80:00:00:00:00:00:00:00:00:00:00:00:00:00:01, 0')
    else:
        notify('gsmtty44','+EIF: 100, ifdown, 0')
        time.sleep(0.22)
        notify('gsmtty2','+EIMCFLAG: 0')


def emulate(name,listener):
    global reporting,configured,enabled,confirmed
    old_withdrawal = name == 'gsmtty5' and late and Path('/run/vops-order').is_file()
    while True:
        channel, _ = listener.accept()
        with channel:
            channels[name]=channel
            data=b''
            while packet:=channel.recv(512):
                data+=packet
                while b'\r' in data:
                    raw,data=data.split(b'\r',1)
                    line=raw.strip().decode('ascii')
                    if not line:
                        continue
                    print('virtual',name,line,flush=True)
                    if old_withdrawal and line == 'AT+EMULTIIMS?':
                        old_withdrawal = False
                        channel.sendall(b'\r\n+CIREPI: 0,1\r\n')
                    if line.startswith(('AT+EAPNLOCK=','AT+EAPNSET=','AT+EIF=100,"ipadd",')):
                        if readback and line.startswith('AT+EIF=100,"ipadd",'):
                            assert confirmed is None and len(queries)==2 and '/64' in line
                            confirmed=time.monotonic()-enabled
                            assert confirmed>=55
                        response='OK'
                    elif line in ('AT+CIREG=0','AT+CIREG=2'):
                        reporting=int(line[-1])
                        response='OK'
                    elif line=='AT+CIREG?':
                        registered=configured and not late and not detach
                        if probe and configured:
                            queries.append(time.monotonic())
                            assert len(queries)<=2 and reporting==2 and name=='gsmtty5'
                            if len(queries)==1:
                                signal_support(False, 2)
                                signal_support(True, 3)
                            registered=True
                            print('virtual: configured readback',len(queries),flush=True)
                        if readback and configured:
                            queries.append(time.monotonic()-enabled)
                            assert len(queries)<=3 and reporting==2 and name=='gsmtty5'
                            registered=confirmed is not None and (not settle or queries[-1]>=confirmed+3)
                            if settle and confirmed is not None:
                                assert registered and len(queries)==3 and queries[-1]-confirmed>=5
                                print('readback: settled after prefix',round(queries[-1]-confirmed,3),flush=True)
                            if registered:
                                assert len(queries)==3 and confirmed<=queries[2]<82
                                print('readback: final query after ipadd',queries,confirmed,flush=True)
                        response=f'+CIREG: {reporting},'+('1,5' if registered else '0,0')+'\r\n\r\nOK'
                    elif line=='AT+EIF=100,"ifst","down",0' and detach:
                        response='+CME ERROR: 5636'
                    elif Path('/run/regrant').exists() and line in ('AT+EIMSPDN="confirm",12,0','AT+EIMSPDIS=18,2,0'):
                        assert name=='gsmtty58' and configured
                        phase='pdn' if line.startswith('AT+EIMSPDN=') else 'pcscf'
                        Path(phase+'-pending').touch(exist_ok=False)
                        deadline=time.monotonic()+4
                        while not Path(phase+'-release').exists():
                            assert time.monotonic()<deadline
                            time.sleep(0.01)
                        response='OK'
                    elif line in (profile,'AT+EIMSCFG=0,0,0,0,0,0'):
                        configured=line==profile
                        if readback and configured:
                            assert enabled is None
                            enabled=time.monotonic()
                        threading.Thread(target=events,args=(configured,),daemon=True).start()
                        response='OK'
                    elif line=='AT+EPVSGET="sms_over_ip"':
                        response='OK\r\n\r\n+EPVSGET: "sms_over_ip","1"'
                    elif line in answers:
                        response=answers[line]+'\r\n\r\nOK'
                    elif line in simple:
                        response='OK'
                    else:
                        response='ERROR'
                    channel.sendall(('\r\n'+response+'\r\n').encode('ascii'))
                    if line.startswith('AT+EIF=100,"ipadd",') and late and not probe and not settle:
                        threading.Thread(target=register_late,daemon=True).start()
                    if line=='AT+EIF=100,"ifst","up",2' and detach:
                        threading.Thread(target=withdraw,daemon=True).start()


def emulate_radio(name,descriptor):
    data=b''
    while packet:=os.read(descriptor,512):
        data+=packet
        while b'\r' in data:
            raw,data=data.split(b'\r',1)
            command=raw.strip().decode('ascii')
            if not command:
                continue
            print('virtual',name,command,flush=True)
            response=answers[command]+'\r\n\r\nOK' if command in answers else 'OK' if command in simple else 'ERROR'
            wire=('\r\n'+response+'\r\n').encode('ascii')
            assert os.write(descriptor,wire)==len(wire)


for port in ports:
    if port in terminals:
        threading.Thread(target=emulate_radio,args=(port,terminals[port]),daemon=True).start()
        continue
    listener=socket.socket(socket.AF_UNIX)
    listener.bind('/run/'+port)
    listener.listen(5)
    threading.Thread(target=emulate,args=(port,listener),daemon=True).start()
Path('ready').touch()
regrant=Path('/run/regrant').exists()
voice_events=[('loss', '+CIREPI: 0,1\r\n\r\n+CIREGU: 1,5'), ('return', '+CIREPI: 1,0'),
              ('fresh', '+CIREGU: 1,5')] if Path('/run/vops-gate').is_file() else []
if sys.argv[2]=='vops-recovered':
    voice_events[:0]=[('recheck-support', '+CIREPI: 1,0'), ('recheck-capabilities', '+CIREGU: 1,5')]
while not Path('finished').exists():
    if voice_events and Path('vops-'+voice_events[0][0]).exists():
        assert configured and reporting==2
        notify('gsmtty5',voice_events.pop(0)[1])
    if regrant and Path('request-regrant').exists():
        assert configured and reporting==2
        regrant=False
        retained='1,1' if late else '0,0'
        notify('gsmtty5',f'+CIREGU: {retained}\r\n\r\n+EIMSPDN: "notify",12,1,"ims",2,0,0\r\n\r\n'
               '+EIMSPDIS: 18,0,2,"ccmni0"\r\n\r\n+CIREGU: 1,5')
    threading.Event().wait(0.1)
if anchor:
    anchor.terminate()
    anchor.wait(timeout=2)
