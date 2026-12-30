#!/usr/bin/env python3
"""Round 2 RAM-only: single TFTP boot of r36, SFU template (one pon0 reload), read-only HGU-residue audit.

No NAND write, no saveenv, no flash, no warm reboot beyond the single controlled
reboot -f needed to enter the stock U-Boot prompt. All UCI writes are tmpfs-only.
"""
import json, re, time, serial, datetime

SERVER, KERN, FDT = '192.168.1.101', '0x84a00000', '0x8f800000'
RAW = open('tools/round2_boot_sfu_audit_1545_serial.log', 'wb')
ANSI = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]')
SH = re.compile(rb'root@[^\r\n]*[#$]')
UB = re.compile(rb'(V2902A-S>|AN7583>)', re.I)
D = {'ts': datetime.datetime.now().isoformat()}
s = serial.Serial('COM3', 115200, timeout=0.01)
s.dtr = False; s.rts = False


def log(t):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), t), flush=True)


def clean(b):
    return ANSI.sub(b'', b).decode('utf-8', 'replace').replace('\r', '\n')


def rd(t=0.05):
    b = b''; t0 = time.time()
    while time.time() - t0 < t:
        x = s.read(65536)
        if x: b += x; RAW.write(x); RAW.flush()
    return b


def wait(cond, to, quiet=0.05, hammer=0.0):
    b = b''; t0 = time.time(); last = time.time()
    while time.time() - t0 < to:
        if hammer and time.time() - last > hammer:
            s.write(b'\r'); last = time.time()
        x = s.read(65536)
        if x:
            b += x; RAW.write(x); RAW.flush()
        if cond(b):
            e = time.time() + quiet
            while time.time() < e:
                y = s.read(65536)
                if y: b += y; RAW.write(y); RAW.flush()
            return b, True
        time.sleep(0.002)
    return b, False


def ucmd(c, to=25.0, stops=None, hammer=0.0):
    rd(0.06); s.write((c + '\r').encode('ascii'))
    cond = (lambda b: any(k in b.lower() for k in stops)) if stops else (lambda b: UB.search(b[-300:]))
    out, ok = wait(cond, to, hammer=hammer)
    return ok, clean(out)


def scmd(c, to=15.0):
    assert len(c) < 190, len(c)
    rd(0.05); s.write((c + '\r').encode('ascii'))
    t0 = time.time()
    out, ok = wait(lambda b: time.time() - t0 > 0.08 and SH.search(b[-80:]), to)
    return clean(out)


# --- Phase A: stock shell -> single reboot -f -> U-Boot -> TFTP r36 RAM ---
b = rd(0.3)
if b'login:' in b:
    s.write(b'admin\r'); wait(lambda x: b'Password:' in x, 8.0)
    s.write(b'password.\r'); wait(lambda x: SH.search(x[-300:]), 12.0)
    rd(0.2)
elif not SH.search(b[-200:]):
    s.write(b'\r'); wait(lambda x: SH.search(x[-300:]), 3.0)
log('stock shell ready; single reboot -f -> U-Boot')
s.write(b'reboot -f\r')
b, hit = wait(lambda x: b'UserName:' in x or UB.search(x), 90.0, 0.1, hammer=0.35)
if not hit:
    log('ERROR: U-Boot not reached'); D['error'] = 'uboot_not_reached'
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), indent=1); raise SystemExit(2)
if b'UserName:' in b:
    rd(0.3); s.write(b'admin\r'); wait(lambda x: b'Password:' in x, 8.0)
    rd(0.2); s.write(b'stdONU101\r')
    _, ok = wait(lambda x: UB.search(x[-300:]), 20.0)
    if not ok:
        log('ERROR: U-Boot login failed'); D['error'] = 'uboot_login'
        json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), indent=1); raise SystemExit(3)
log('U-Boot prompt ready')

for c in ['setenv ipaddr 192.168.1.1', 'setenv serverip 192.168.1.101',
          'setenv bootargs console=ttyS0,115200 fstools_overlay_name=__ramonly__']:
    ucmd(c, 10.0)
_, o = ucmd('tftpboot %s %s:kernel_raw_Image.bin' % (KERN, SERVER), 300.0,
            stops=(b'tftp complete', b'tftp error', b'retry count exceeded'), hammer=0.0)
D['tftp_kernel'] = o
if 'tftp complete' not in o.lower():
    log('ERROR kernel TFTP failed'); D['error'] = 'tftp_kernel'
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), indent=1); raise SystemExit(4)
log('kernel TFTP complete')
_, o = ucmd('tftpboot %s %s:fdt-1' % (FDT, SERVER), 90.0,
            stops=(b'tftp complete', b'tftp error'))
D['tftp_fdt'] = o
if 'tftp complete' not in o.lower():
    log('ERROR fdt TFTP failed'); D['error'] = 'tftp_fdt'
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), indent=1); raise SystemExit(5)
log('fdt TFTP complete; booti')
s.write(('booti %s - %s\r' % (KERN, FDT)).encode('ascii'))
wait(lambda x: b'Please press Enter' in x, 240.0)
s.write(b'\r'); time.sleep(0.3); s.write(b'\r')
_, ok = wait(lambda x: SH.search(x[-300:]), 120.0)
if not ok:
    log('ERROR r36 shell missing'); D['error'] = 'boot_prompt'
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), indent=1); raise SystemExit(6)
log('r36 RAM shell ready')
scmd('dmesg -n 1', 8.0)
D['version'] = scmd('uname -a; cat /etc/openwrt_release', 12.0)

# --- Phase C: author SFU template + SN (short commands only, one pon0 reload) ---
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
    ('offload_hw', "uci set firewall.@defaults[0].flow_offloading_hw='1'; uci commit firewall"),
    ('dhcp_ignore', "uci set dhcp.lan.ignore='1'; uci commit dhcp"),
    ('reload_pon', '/etc/init.d/pon reload'),
    ('reload_net', '/etc/init.d/network reload'),
    ('reload_fw', '/etc/init.d/firewall reload'),
    ('reload_dns', '/etc/init.d/dnsmasq reload'),
    ('reload_pond', '/etc/init.d/airoha-pond reload; cat /proc/uptime'),
]
for k, c in APPLY:
    t0_check = [time.time()]
    D['apply'][k] = scmd(c, 25.0)
    log('apply %s done' % k)
json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), ensure_ascii=False, indent=1)

# --- Phase D: passive O5 / service_ready confirmation ---
D['samples'] = []
for i in range(8):
    time.sleep(30)
    t0_check = [time.time()]
    o = {}
    for k, c in [
        ('uptime', 'cat /proc/uptime'),
        ('pon_status', 'ponctl status --json'),
        ('pond', 'pondctl status --line line0 | head -c 600'),
        ('gate', 'cat /sys/bus/platform/devices/1fb64000.ethernet/multicast_gem_rx /sys/bus/platform/devices/1fb64000.ethernet/multicast_gem_active'),
        ('counts', 'echo -n deact=; dmesg | grep -c Deactivate_ONU-ID; echo -n o5=; dmesg | grep -c "entered O5"'),
        ('frontend', 'cat /sys/kernel/debug/airoha-xpon-pon0/frontend'),
        ('bridge', 'bridge -d link show dev pon0'),
        ('nft', 'nft list flowtables'),
        ('ppe', 'cat /sys/kernel/debug/ppe/bind | head -n 20'),
    ]:
        o[k] = scmd(c, 15.0)
    D['samples'].append(o)
    ready = '"service_ready":true' in o['pon_status']
    log('sample %d service_ready=%s O5=%s gate=%s' % (
        i, ready, '"onu_state":"O5"' in o['pon_status'], o['gate'].strip().replace('\n', '/')))
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), ensure_ascii=False, indent=1)
    if ready and i >= 1:
        break

# --- Phase E: read-only audit of residual HGU services in SFU bridge state ---
D['audit'] = {}
AUDIT = [
    ('rc_enabled', 'ls -1 /etc/rc.d/'),
    ('init_scripts', 'ls -1 /etc/init.d/'),
    ('processes', 'ps -w | head -n 60'),
    ('listen_ports', 'netstat -lntup 2>/dev/null | head -n 50'),
    ('forwarding', 'cat /proc/sys/net/ipv4/ip_forward; cat /proc/sys/net/ipv6/conf/all/forwarding'),
    ('ubus_list', 'ubus list | head -n 80'),
    ('config_files', 'ls -1 /etc/config/'),
    ('network_cfg', 'cat /etc/config/network'),
    ('firewall_cfg', 'cat /etc/config/firewall | head -n 90'),
    ('dhcp_cfg', 'cat /etc/config/dhcp'),
    ('iptv_cfg', 'cat /etc/config/iptv'),
    ('pon_cfg', 'cat /etc/config/pon'),
    ('nft_chains', 'nft list chains'),
    ('nft_ruleset_head', 'nft list ruleset | head -n 90'),
    ('luci_menus', 'ls -1 /usr/share/luci/menu.d/'),
    ('luci_views', 'find /www/luci-static/resources/view -maxdepth 2 -type f | head -n 90'),
    ('luci_apps', 'ls -1 /usr/lib/lua/luci/controller/ 2>/dev/null; ls -1 /usr/share/luci/menu.d/ 2>/dev/null'),
    ('usr_libexec', 'ls -1 /usr/libexec/ 2>/dev/null'),
    ('sysctl_offload', 'cat /proc/sys/net/bridge/bridge-nf-call-iptables 2>/dev/null; cat /proc/sys/net/netfilter/nf_conntrack_max 2>/dev/null'),
    ('df_mounts', 'df -h / /etc/config/pon /mnt/mtdblock3 2>/dev/null'),
]
for k, c in AUDIT:
    t0_check = [time.time()]
    D['audit'][k] = scmd(c, 20.0)
    log('audit %s done' % k)
    json.dump(D, open('tools/round2_boot_sfu_audit_1545.json', 'w'), ensure_ascii=False, indent=1)
log('DONE')
s.close(); RAW.close()
