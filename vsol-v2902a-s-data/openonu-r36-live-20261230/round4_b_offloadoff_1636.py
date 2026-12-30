#!/usr/bin/env python3
"""Round 3 full: SSH reboot -f + synchronized COM3 autoboot interrupt -> U-Boot -> TFTP r36 -> SFU.

No NAND write, no saveenv, no flash. All UCI writes are tmpfs-only.
Exits after O5 + service_ready + PPE L2B bind so soak_v4.py can take COM3.
"""
import json, re, time, serial, datetime, paramiko

SERVER, KERN, FDT = '192.168.1.101', '0x84a00000', '0x8f800000'
RAW = open('tools/round4_b_offloadoff_1636_serial.log', 'wb')
ANSI = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]')
SH = re.compile(rb'root@[^\r\n]*[#$]')
UB = re.compile(rb'(V2902A-S>|AN7583>)', re.I)
D = {'ts': datetime.datetime.now().isoformat()}
s = serial.Serial('COM3', 115200, timeout=0.01)
s.dtr = False
s.rts = False


def log(t):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), t), flush=True)


def clean(b):
    return ANSI.sub(b'', b).decode('utf-8', 'replace').replace('\r', '\n')


def rd(t=0.05):
    b = b''
    t0 = time.time()
    while time.time() - t0 < t:
        x = s.read(65536)
        if x:
            b += x
            RAW.write(x)
            RAW.flush()
    return b


def wait(cond, to, quiet=0.05, hammer=0.0):
    b = b''
    t0 = time.time()
    last = time.time()
    while time.time() - t0 < to:
        if hammer and time.time() - last > hammer:
            s.write(b'\r')
            last = time.time()
        x = s.read(65536)
        if x:
            b += x
            RAW.write(x)
            RAW.flush()
        if cond(b):
            e = time.time() + quiet
            while time.time() < e:
                y = s.read(65536)
                if y:
                    b += y
                    RAW.write(y)
                    RAW.flush()
            return b, True
        time.sleep(0.002)
    return b, False


def slow_write(txt, d=0.03):
    for ch in txt:
        s.write(ch.encode('ascii'))
        time.sleep(d)
    s.write(b'\r')


def ucmd(c, to=25.0, stops=None):
    rd(0.06)
    s.write((c + '\r').encode('ascii'))
    cond = (lambda b: any(k in b.lower() for k in stops)) if stops else (lambda b: UB.search(b[-300:]))
    out, ok = wait(cond, to)
    return ok, clean(out)


def scmd(c, to=15.0):
    assert len(c) < 190, len(c)
    rd(0.05)
    s.write((c + '\r').encode('ascii'))
    t0 = time.time()
    out, ok = wait(lambda b: time.time() - t0 > 0.08 and SH.search(b[-80:]), to)
    return clean(out)


# --- Phase A: SSH login -> synchronized reboot -f + COM3 autoboot interrupt ---
c = paramiko.SSHClient()
c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
c.connect('192.168.1.1', 22, username='admin', password='password.', timeout=10,
          allow_agent=False, look_for_keys=False)
ch = c.invoke_shell()
time.sleep(0.7)
ch.recv(65536)
ch.send('cat /proc/uptime\n')
time.sleep(0.7)
D['stock_uptime'] = ch.recv(65536).decode('utf-8', 'replace')
rd(0.2)
log('SSH shell ready; sending reboot -f with synchronized COM3 hammer')
ch.send('reboot -f\n')
b, hit = wait(lambda x: b'UserName:' in x or UB.search(x), 120.0, 0.05, hammer=0.25)
try:
    ch.close()
    c.close()
except Exception:
    pass
if not hit:
    log('ERROR: U-Boot not reached')
    D['error'] = 'uboot_not_reached'
    json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
    raise SystemExit(2)
if b'UserName:' in b:
    rd(0.3)
    slow_write('admin')
    wait(lambda x: b'Password:' in x, 10.0)
    rd(0.2)
    slow_write('stdONU101')
    _, ok = wait(lambda x: UB.search(x[-300:]), 25.0)
    if not ok:
        log('ERROR: U-Boot login failed')
        D['error'] = 'uboot_login'
        json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
        raise SystemExit(3)
log('U-Boot prompt ready')

for c in ['setenv ipaddr 192.168.1.1', 'setenv serverip 192.168.1.101',
          'setenv bootargs console=ttyS0,115200 fstools_overlay_name=__ramonly__']:
    ucmd(c, 10.0)
_, o = ucmd('tftpboot %s %s:kernel_raw_Image.bin' % (KERN, SERVER), 300.0,
            stops=(b'tftp complete', b'tftp error', b'retry count exceeded'))
D['tftp_kernel'] = o
if 'tftp complete' not in o.lower():
    log('ERROR kernel TFTP failed')
    D['error'] = 'tftp_kernel'
    json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
    raise SystemExit(4)
log('kernel TFTP complete')
_, o = ucmd('tftpboot %s %s:fdt-1' % (FDT, SERVER), 90.0,
            stops=(b'tftp complete', b'tftp error'))
D['tftp_fdt'] = o
if 'tftp complete' not in o.lower():
    log('ERROR fdt TFTP failed')
    D['error'] = 'tftp_fdt'
    json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
    raise SystemExit(5)
log('fdt TFTP complete; booti')
s.write(('booti %s - %s\r' % (KERN, FDT)).encode('ascii'))
wait(lambda x: b'Please press Enter' in x, 240.0)
s.write(b'\r')
time.sleep(0.3)
s.write(b'\r')
_, ok = wait(lambda x: SH.search(x[-300:]), 120.0)
if not ok:
    log('ERROR r36 shell missing')
    D['error'] = 'boot_prompt'
    json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
    raise SystemExit(6)
log('r36 RAM shell ready')
scmd('dmesg -n 1', 8.0)
D['version'] = scmd('uname -a; cat /etc/openwrt_release', 12.0)

# --- Phase B: author SFU template + SN (short commands only, one pon0 reload) ---
D['apply'] = {}
APPLY = [
    ('sn_uci', "uci set pon.line0.serial_number='GPON003C2660'; uci commit pon"),
    ('sn_id', 'ponctl identity set --serial 47504f4e003c2660 --registration-id default'),
    ('mcast', "uci set pon.line0.multicast_gem_rx='on'; uci commit pon"),
    ('loid', "uci set pon.line0_omci.loid='REDACTED_OPERATOR_LOID'; uci commit pon"),
    ('loid_pw', "uci set pon.line0_omci.loid_password='123456789'; uci commit pon"),
    ('del_wan', 'uci delete network.wan; uci delete network.wan6; uci commit network'),
    ('br_port', "uci add_list network.@device[0].ports='pon0'; uci commit network"),
    ('igmp', "uci set network.@device[0].igmp_snooping='1'; uci commit network"),
    ('offload', "uci set firewall.@defaults[0].flow_offloading='1'; uci commit firewall"),
    ('offload_hw', "uci set firewall.@defaults[0].flow_offloading_hw='0'; uci commit firewall"),
    ('dhcp_ignore', "uci set dhcp.lan.ignore='1'; uci commit dhcp"),
    ('reload_pon', '/etc/init.d/pon reload'),
    ('reload_net', '/etc/init.d/network reload'),
    ('reload_fw', '/etc/init.d/firewall reload'),
    ('reload_dns', '/etc/init.d/dnsmasq reload'),
    ('reload_pond', '/etc/init.d/airoha-pond reload; cat /proc/uptime'),
]
for k, cmd in APPLY:
    D['apply'][k] = scmd(cmd, 25.0)
    log('apply %s done' % k)
json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)

# --- Phase C: passive O5 / service_ready / PPE L2B confirmation ---
D['samples'] = []
for i in range(8):
    time.sleep(20)
    o = {}
    for k, cmd in [
        ('uptime', 'cat /proc/uptime'),
        ('pon_status', 'ponctl status --json'),
        ('counts', 'echo -n deact=; dmesg | grep -c Deactivate_ONU-ID; echo -n o5=; dmesg | grep -c "entered O5"'),
        ('ppe', 'cat /sys/kernel/debug/ppe/bind | head -n 20'),
        ('fdb', 'bridge fdb show | grep -c offload'),
        ('hw_off', 'uci get firewall.@defaults[0].flow_offloading_hw'),
        ('mdb', 'bridge mdb show | grep -c offload'),
    ]:
        o[k] = scmd(cmd, 15.0)
    D['samples'].append(o)
    ready = '"service_ready":true' in o['pon_status']
    o5 = '"onu_state":"O5"' in o['pon_status']
    l2b = 'BND     L2B' in o['ppe']
    m = re.search(r'deact=(\d+)', o['counts'])
    log('sample %d O5=%s service_ready=%s l2b=%s deact=%s' % (i, o5, ready, l2b, m.group(1) if m else '?'))
    json.dump(D, open('tools/round4_b_offloadoff_1636.json', 'w'), ensure_ascii=False, indent=1)
    if ready and i >= 1:
        break
log('ROUND3 READY; releasing COM3')
s.close()
RAW.close()
