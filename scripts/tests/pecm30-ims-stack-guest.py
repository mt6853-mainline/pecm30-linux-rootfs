import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
from elftools.elf.elffile import ELFFile


home=Path(__file__).resolve().parent
root=home.parents[1]
source=root/'out/pecm30-rootfs/staging'
delta=root/'out/pecm30-ims-withdraw-20261213/stage-v1/delta-v1'
entries={}
incall=len(sys.argv)==3 and sys.argv[2]=='--incall'
recheck=len(sys.argv)==3 and sys.argv[2]=='--recheck'
settle=len(sys.argv)==3 and sys.argv[2]=='--settle'
radio=settle or (len(sys.argv)==3 and sys.argv[2]=='--nr-ready')
fastcall=radio or (len(sys.argv)==3 and sys.argv[2]=='--fastcall')
probe=fastcall or (len(sys.argv)==3 and sys.argv[2]=='--vops-probe')
gate=probe or recheck or (len(sys.argv)==3 and sys.argv[2]=='--vops-gate')
regrant=gate or (len(sys.argv)==3 and sys.argv[2]=='--regrant')
if incall or regrant:
    sys.argv[2]='--vops-order'
admission=len(sys.argv)==3 and sys.argv[2] in ('--admission', '--smsqueue', '--alive', '--match', '--vops-order')
speech=len(sys.argv)==2 or admission
if speech:
    work=Path(sys.argv[1]).resolve(strict=True)
    revision=sys.argv[2][2:] if admission else 'readback'
    stamp='20261214' if revision=='vops-order' else '20261213'
    destination='incall' if incall else 'regrant' if regrant else revision
    if gate:
        destination='fastcall' if fastcall else 'vops-probe' if probe else 'recheck' if recheck else 'vops-gate'
    if settle:
        destination='settle'
    readback=work.parent==root/f'out/pecm30-ims-{destination}-{stamp}'
    assert not admission or readback
    handoff=readback or work.parent==root/'out/pecm30-ims-speech-handoff-20261213'
    assert (handoff or work.parent==root/'out/pecm30-ims-speech-stack-20261213') and work.name.startswith('replay.')
    delta=work.parent/'stage-v1/delta-v1'
    if recheck:
        delta=root/'out/pecm30-ims-vops-gate-20261214/stage-v1/delta-v1'
    if incall:
        delta=root/'out/pecm30-ims-vops-order-20261214/stage-v1/delta-v1'
    inherited=delta
    if revision in ('alive','match','vops-order'):
        inherited=root/'out/pecm30-ims-smsqueue-20261213/stage-v1/delta-v1'
        manifest=json.loads((delta/'delta.json').read_bytes())
        predecessor=manifest['predecessor']
        if settle:
            ancestor=root/'out/pecm30-ims-fastcall-20261214/stage-v1/delta-v1/delta.json'
            assert hashlib.sha256(ancestor.read_bytes()).hexdigest()==predecessor
            predecessor=json.loads(ancestor.read_bytes())['predecessor']
        if fastcall:
            ancestor=root/'out/pecm30-ims-vops-probe-20261214/stage-v1/delta-v1/delta.json'
            assert hashlib.sha256(ancestor.read_bytes()).hexdigest()==predecessor
            predecessor=json.loads(ancestor.read_bytes())['predecessor']
        if probe:
            ancestor=root/'out/pecm30-ims-vops-gate-20261214/stage-v1/delta-v1/delta.json'
            assert hashlib.sha256(ancestor.read_bytes()).hexdigest()==predecessor
            predecessor=json.loads(ancestor.read_bytes())['predecessor']
        if regrant:
            for label in ('interlock','cutoff','ifdown','mmservice'):
                ancestor=root/f'out/pecm30-ims-{label}-20261214/stage-v1/delta-v1/delta.json'
                assert hashlib.sha256(ancestor.read_bytes()).hexdigest()==predecessor
                predecessor=json.loads(ancestor.read_bytes())['predecessor']
        if revision=='vops-order':
            match=root/'out/pecm30-ims-match-20261213/stage-v1/delta-v1'
            assert hashlib.sha256((match/'delta.json').read_bytes()).hexdigest()==predecessor
            predecessor=json.loads((match/'delta.json').read_bytes())['predecessor']
        if revision in ('match','vops-order'):
            parent=root/'out/pecm30-ims-alive-20261213/stage-v1/delta-v1'
            assert hashlib.sha256((parent/'delta.json').read_bytes()).hexdigest()==predecessor
            predecessor=json.loads((parent/'delta.json').read_bytes())['predecessor']
        assert hashlib.sha256((inherited/'delta.json').read_bytes()).hexdigest()==predecessor
        for name in ('speech','loader'):
            target=manifest['parent_targets'][name]
            reference=json.loads((delta/'evidence/live.json').read_bytes())[target]
            assert hashlib.sha256((inherited/'candidate'/name).read_bytes()).hexdigest()==reference['sha256']
else:
    assert len(sys.argv)==1


def replay_module():
    directory=work/'module'
    directory.mkdir()
    loader=root/('out/pecm30-ims-speech-owner-20261213/loader.mwfcjig2' if handoff else 'out/pecm30-ims-tty-20261213/loader')
    assert (loader/'pecm30-md-loader.ko').read_bytes()==(inherited/'candidate/loader').read_bytes()
    for pattern in ('pecm30-speech-*.inc','pecm30-speech-*.h'):
        for path in loader.glob(pattern):
            shutil.copyfile(path,directory/path.name)
    original=(loader/'pecm30-md-loader.c').read_text()
    constants=('RINGBUF_HDR_MAGIC','RINGBUF_TAIL_MAGIC','MD_SMEM_CCISM_MCU_OFF','CCIF_RCHNUM','CCIF_HS1')
    definitions=''.join(re.search(r'^#define '+name+r'\s+[^\n]+\n',original,re.M)[0] for name in constants)
    packet=(root/'artifacts/pecm30-ims-speech-protocol-20261211/md-alive-capture.bin').read_bytes()
    assert len(packet)==58 and hashlib.sha256(packet).hexdigest()=='a6162523cb67e3b796dab7b91cc18edd6c0c90dc5cb7d17f3799266a072726c4'
    (directory/'replay-data.inc').write_text(definitions+'static const u8 replay_alive[] = {'+','.join(map(str,packet))+'};\n')
    terminal=(loader/'pecm30-ims-terminal.inc').read_text()
    exported=terminal[terminal.index('static bool ims_speech_quiet'):terminal.index('static int ims_stop_idle')]
    if handoff:
        if readback:
            include('/run/readback',delta/'delta.json','0600')
        exported+=(loader/'pecm30-ims-speech-owner.inc').read_text()
        include('/run/handoff',loader/'pecm30-ims-speech-owner.inc','0600')
    (directory/'replay-terminal.inc').write_text(exported)
    shutil.copyfile(home/'pecm30-ims-speech-guest.c',directory/'speech_replay.c')
    (directory/'Makefile').write_text('obj-m := speech_replay.o\n')
    subprocess.run(['bwrap','--unshare-net','--ro-bind','/','/','--dev','/dev','--proc','/proc',
                    '--bind',directory,directory,'--setenv','TMPDIR',directory,
                    'make','-s','-C',root/'linux/out/second','ARCH=arm64','CROSS_COMPILE=aarch64-linux-gnu-',
                    f'M={directory}',f'MO={directory}','modules'],stdout=sys.stderr,check=True)
    include('/run/speech_replay.ko',directory/'speech_replay.ko','0600')


def cold_payload():
    installed=json.loads((delta/'candidate/bundle').read_bytes())['installed_files']
    payload=root/'out/pecm30-speech-cold-20261212/release-v11/payload/candidate/install'
    pool='/usr/lib/pecm30-speech/parameters/'
    helper='/usr/local/libexec/pecm30-speech-bus-helper'
    parameters=[name for name in installed if name.startswith(pool)]
    assert len(parameters)==29
    for name in [*parameters,helper,'/etc/pecm30-speech.ini']:
        path=payload/name[1:] if name.startswith('/usr/') else inherited/'candidate/speech'
        assert hashlib.sha256(path.read_bytes()).hexdigest()==installed[name]
        if name==helper:
            executable(name,path)
        else:
            include(name,path,'0600')
    entries[pool[:-1]]=f'dir {pool[:-1]} 0700 0 0'
    assert hashlib.sha256((source/'usr/bin/setpriv').read_bytes()).hexdigest()=='395f9244208ba1ca9941dafcf8881673095f2c3e7e5b177e559bd76048fac500'
    executable('/usr/bin/setpriv',source/'usr/bin/setpriv')


def directory(name):
    if name!='/' and name not in entries:
        directory(str(Path(name).parent))
        entries[name]=f'dir {name} 0755 0 0'


def include(name,path,mode='0644'):
    directory(str(Path(name).parent))
    path=path.resolve(strict=True)
    entries[name]=f'file {name} {path} {mode} 0 0'


def executable(name,path):
    if name in entries:
        return
    include(name,path,'0755')
    with path.open('rb') as stream:
        dynamic=ELFFile(stream).get_section_by_name('.dynamic')
        for tag in dynamic.iter_tags('DT_NEEDED'):
            for folder in ('usr/lib','usr/lib/systemd','usr/lib/ModemManager'):
                target=folder+'/'+tag.needed
                if (source/target).is_file():
                    executable('/'+target,source/target)
                    break
            else:
                raise ValueError(tag.needed)


for name in ('/dev','/sys','/proc','/run','/etc','/tmp','/root'):
    directory(name)
entries['/dev/console']='nod /dev/console 0600 0 0 c 5 1'
directory('/dev/net')
for name,major,minor in [('null',1,3),('zero',1,5),('random',1,8),('urandom',1,9),('net/tun',10,200)]:
    entries[name]=f'nod /dev/{name} 0600 0 0 c {major} {minor}'
entries['/bin']='slink /bin usr/bin 0777 0 0'
entries['/lib']='slink /lib usr/lib 0777 0 0'
if regrant:
    candidate=root/'out/pecm30-ims-cutoff-20261214/ModemManager.guest'
    assert hashlib.sha256(candidate.read_bytes()).hexdigest()=='c7dbf0cce1a9102b225ee35d14fc58381a926930838fb4db5c9dde18ec782595'
    executable('/usr/bin/ModemManager',candidate)
    include('/run/regrant',delta/'delta.json')
    if gate:
        include('/run/vops-gate',delta/'delta.json')
    if probe:
        include('/run/vops-probe',delta/'delta.json')
    if fastcall:
        include('/run/fastcall',delta/'delta.json')
    if settle:
        include('/run/settle',delta/'delta.json')
        include('/run/timeline.py',root/'scripts/pecm30-ims-timeline.py')
elif incall:
    candidate=work.parent/'ModemManager.guest'
    assert hashlib.sha256(candidate.read_bytes()).hexdigest()=='50e01709e6d43695bb0ba3da5c922fa2ea8821da5835e880a5ebb7637cfe3638'
    executable('/usr/bin/ModemManager',candidate)
    include('/run/incall',root/'scripts/pecm30-mm-incall.patch')
for binary in ('sh','bash','mount','ln','mkdir','mv','tar','timeout','unshare','cat','stat','seq','grep','sha256sum','cut',
               'sleep','touch','chmod','dbus-uuidgen','dbus-daemon','busctl','ModemManager','python3','ip','sysctl'):
    executable('/usr/bin/'+binary,source/'usr/bin'/binary)
executable('/usr/lib/ld-linux-aarch64.so.1',source/'usr/lib/ld-linux-aarch64.so.1')
for path in (source/'usr/lib/python3.14').rglob('*'):
    if 'site-packages' in path.parts or not path.is_file():
        continue
    name='/'+str(path.relative_to(source))
    if path.suffix=='.py':
        include(name,path)
    elif path.suffix=='.so' and 'lib-dynload' in path.parts and not path.name.startswith('_tkinter'):
        executable(name,path)
for path in (source/'usr/lib/gconv').glob('*'):
    if path.is_file():
        include('/usr/lib/gconv/'+path.name,path)
executable('/run/candidate/plugin',delta/'candidate/plugin')
for name in ('test-pecm30-ims-private','test-pecm30-ims-netagent','test-pecm30-ims-slaac'):
    include('/run/scripts/'+name+'.py',root/'scripts'/(name+'.py'))
for path in (delta/'isolated').glob('*.py'):
    include('/run/scripts/'+path.name,path)
include('/run/virtual.py',home/'pecm30-ims-stack-virtual.py')
if speech:
    replay_module()
    cold_payload()
    if admission:
        if revision in ('match','vops-order'):
            if revision == 'vops-order':
                include('/run/vops-order',delta/'delta.json')
            include('/run/match',(match if revision=='vops-order' else delta)/'delta.json')
            include('/run/alive',parent/'delta.json')
            if recheck:
                include('/run/recheck',delta/'delta.json')
            entry=(work.parent if recheck else delta.parent)/'pecm30-ims-admission.py'
            if radio and not settle:
                entry=root/'out/pecm30-ims-nr-ready-20261214/pecm30-ims-admission.py'
                assert hashlib.sha256(entry.read_bytes()).hexdigest()=='0c9461a81e87e8c07f813fe2353bdff9efbfc65a2dd3592362427e0430001347'
            if radio:
                include('/run/nr-ready',delta/'delta.json')
            include('/run/admission.py',entry)
        elif revision == 'alive':
            include('/run/alive',delta/'delta.json')
            previous=root/'artifacts/pecm30-ims-recheck-20261214/previous/pecm30-ims-admission.py'
            assert hashlib.sha256(previous.read_bytes()).hexdigest()=='5e9830869ac997f11fbef88a306045fa16c18e6575f48a66da020c003cd7f194'
            include('/run/admission.py',previous)
        elif revision == 'smsqueue':
            include('/run/smsqueue',delta/'delta.json')
            previous=root/'artifacts/pecm30-ims-finalcheck-20261213/previous/pecm30-ims-admission.py'
            assert hashlib.sha256(previous.read_bytes()).hexdigest()=='b2a3438e7fa367ea07e4804966f54b6c8de00c6e4e27c86a5034c4356de51b30'
            include('/run/admission.py',previous)
        else:
            previous=root/'artifacts/pecm30-ims-smsqueue-20261213/previous/pecm30-ims-admission.py'
            assert hashlib.sha256(previous.read_bytes()).hexdigest()=='00dfbb3297cb165f51dbd9ef81c6603f5a9ac18ecbab3d5b01d2e9509f693b22'
            include('/run/admission.py',previous)
        include('/run/verify-admission.py',home/'pecm30-ims-admission-guest.py')
    include('/run/check.py',delta.parent/'pecm30-ims-speech-check.py')
    include('/run/speech.py',home/'pecm30-ims-stack-speech.py')
else:
    include('/run/check.py',root/'scripts/pecm30-ims-normal-check.py')
include('/run/runner',home/'pecm30-ims-stack-runner')
include('/init',home/'pecm30-ims-stack-init','0755')
print(*entries.values(),sep='\n')
