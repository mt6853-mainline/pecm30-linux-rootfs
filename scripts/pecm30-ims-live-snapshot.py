#!/usr/bin/python3
"""Read-only live snapshot of the PECM30 IMS session, modem properties, loader and private DMA."""

import json, subprocess
def unwrap(v):
    if isinstance(v, dict) and set(v) == {'type','data'}: return unwrap(v['data'])
    if isinstance(v, dict): return {k: unwrap(i) for k,i in v.items()}
    if isinstance(v, list): return [unwrap(i) for i in v]
    return v
def bus(*a):
    r = subprocess.run(['sudo','-n','busctl','--system','--json=short',*a], capture_output=True, text=True)
    return json.loads(r.stdout)
st = unwrap(bus('call','org.freedesktop.ModemManager1','/org/freedesktop/ModemManager1/Modem/0',
     'org.freedesktop.ModemManager1.Modem.Pecm30.Ims','GetStatus')['data'][0])
props = {}
for suffix, name in (('', 'AccessTechnologies'), ('', 'State'), ('.Modem3gpp', 'RegistrationState'),
                     ('.Modem3gpp', 'PacketServiceState'), ('', 'Bearers'), ('.Voice', 'Calls')):
    props[suffix + ':' + name] = unwrap(bus('get-property','org.freedesktop.ModemManager1',
        '/org/freedesktop/ModemManager1/Modem/0','org.freedesktop.ModemManager1.Modem'+suffix, name)['data'])
def param(module, name):
    try: return open(f'/sys/module/{module}/parameters/{name}').read().strip()
    except OSError: return None
loader = {k: param('pecm30_md_loader', k) for k in
          ('md_exceptions','svc_irq_fault','svc_irq_active','fs_write_inplace','ims_stop_stage','ims_stop_error',
           'rpc_lhif_requests','ims_speech_state','speech_client','speech_released','ims_speech_owner')}
dma = {k: param('pecm30_dpmaif', k) for k in ('ims_binding','ims_hold','run','faulted','netif','tx_bytes','tx_packets','last_error','ims_policy','ims_only')}
out = dict(status=st, properties=props, loader=loader, dma=dma)
print(json.dumps(out, indent=1, sort_keys=True, default=str))
