#!/usr/bin/env python3
"""RAM-only: program PON SN on r36, single airoha-pond reload, verify SFU/L2B/IPTV."""
import json, re, time, serial

RAW = open('tools/verify_sfu_with_sn_r36_1210_serial.log', 'wb')
P = re.compile(rb'root@[^\r\n]*[#$]')
s = serial.Serial('COM3', 115200, timeout=0.01)
s.dtr = False; s.rts = False
D = {'ts': time.strftime('%Y-%m-%d %H:%M:%S')}


def rd(t=0.05):
    b = b''; t0 = time.time()
    while time.time() - t0 < t:
        x = s.read(65536)
        if x: b += x
        time.sleep(0.001)
    return b


def cmd(c, to=15.0):
    assert len(c) < 190, len(c)
    rd(0.05)
    s.write((c + '\r').encode('ascii'))
    b = b''; t0 = time.time()
    while time.time() - t0 < to:
        x = s.read(65536)
        if x:
            b += x; RAW.write(x); RAW.flush()
            if P.search(b[-300:]) and b.count(b'root@') >= 2:
                break
        time.sleep(0.002)
    return b.decode('utf-8', 'replace').replace('\r', '\n')


def obs():
    out = {}
    for k, c in [
        ('uptime', 'cat /proc/uptime'),
        ('bridge', 'bridge -d link show dev pon0'),
        ('fdb', 'bridge -d fdb show | grep -E "offload|pon0" | head -n 12'),
        ('mdb', 'bridge -d mdb show'),
        ('nft', 'nft list flowtables'),
        ('ppe_bind', 'cat /sys/kernel/debug/ppe/bind | head -n 20'),
        ('gate', 'cat /sys/bus/platform/devices/1fb64000.ethernet/multicast_gem_rx /sys/bus/platform/devices/1fb64000.ethernet/multicast_gem_active'),
        ('pon_status', 'ponctl status --json'),
        ('pond_status', 'pondctl status --line line0'),
        ('counts', 'echo -n deact=; dmesg | grep -c Deactivate_ONU-ID; echo -n o5=; dmesg | grep -c "entered O5"'),
    ]:
        out[k] = cmd(c, 15.0)
    return out


s.write(b'\r'); time.sleep(0.2); rd(0.2)
D['uci_sn'] = cmd("uci set pon.line0.serial_number='GPON003C2660'; uci commit pon", 15.0)
D['identity'] = cmd('ponctl identity set --serial 47504f4e003c2660 --registration-id default', 20.0)
D['identity_check'] = cmd("ponctl status --json | grep -o 'serial[^,]*\\|registration[^,]*'", 15.0)
D['reload'] = cmd('/etc/init.d/airoha-pond reload; cat /proc/uptime', 25.0)
print('SN + reload done', flush=True)
D['samples'] = []
for i in range(8):
    time.sleep(30)
    o = obs()
    D['samples'].append(o)
    ready = '"service_ready":true' in o['pon_status']
    print('sample', i, 'service_ready=', ready, 'o5=', '"onu_state":"O5"' in o['pon_status'],
          'gate=', o['gate'].strip().replace('\n', '/'), flush=True)
    if ready and i >= 1:
        break
json.dump(D, open('tools/verify_sfu_with_sn_r36_1210.json', 'w'), ensure_ascii=False, indent=1)
s.close(); RAW.close()
print('DONE')
