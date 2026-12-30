#!/usr/bin/env python3
"""RAM-only verification of OpenONU author 8208244274 UCI LOID provisioning flow.

Exact author flow: uci set pon.line0_omci.loid / loid_password; uci commit pon;
/etc/init.d/airoha-pond reload. No NAND/saveenv/flash/reboot; all writes only to
RAM-only initramfs /etc/config/pon. Passive monitoring after the reload-triggered
single line bounce.
"""
import serial, time, re, json

PORT = 'COM3'
RAW = open('tools/verify_uci_loid_flow_1115_serial.log', 'wb')
s = serial.Serial(PORT, 115200, timeout=0.01)
s.dtr = False
s.rts = False
P = re.compile(rb'root@[^\r\n]*[#$]')


def rd(t=0.05):
    b = b''; t0 = time.time()
    while time.time() - t0 < t:
        x = s.read(65536)
        if x:
            b += x
        time.sleep(0.001)
    return b


def cmd(c, to=20.0):
    rd(0.05)
    s.write((c + '\r').encode('ascii'))
    b = b''; t0 = time.time()
    while time.time() - t0 < to:
        x = s.read(65536)
        if x:
            b += x
            RAW.write(x); RAW.flush()
            if P.search(b[-200:]) and b.count(b'root@') >= 2:
                break
        time.sleep(0.002)
    return b.decode('utf-8', 'replace').replace('\r', '\n')


s.write(b'\r'); time.sleep(0.2); rd(0.2)
res = {}
res['online'] = cmd('echo ===ONLINE===; date; cat /proc/uptime; uname -a; cat /etc/openwrt_release | head -n 4', 15.0)
res['rambound'] = cmd(
    'echo ===RAMBOUND===; mount | grep -E "on / | /etc| /overlay|jffs2|mtdblock|tmpfs" ; '
    'echo ---MTD---; cat /proc/mtd; echo ---UCI_PENDING---; ls -la /tmp/.uci/pon 2>/dev/null || echo none', 20.0)
res['init_script'] = cmd(
    'echo ===INIT===; grep -n "procd_add_reload_trigger\|bounce_line_device\|reload_service" /etc/init.d/airoha-pond', 15.0)
res['pre'] = cmd(
    'echo ===PRE===; uci show pon.line0_omci; grep -n "loid" /etc/config/pon; '
    'pondctl status --line line0; ponctl status --json; '
    'cat /sys/kernel/debug/airoha-xpon-pon0/frontend; '
    'echo -n "deact="; dmesg | grep -c "Deactivate_ONU-ID"; '
    'ip -s link show pon0 | head -n 4', 25.0)
res['apply'] = cmd(
    'echo ===APPLY===; uci set pon.line0_omci.loid=\'REDACTED_OPERATOR_LOID\'; '
    'uci set pon.line0_omci.loid_password=\'123456789\'; uci commit pon; '
    'uci show pon.line0_omci; grep -n "loid" /etc/config/pon; '
    'echo ---UCI_PENDING_AFTER_COMMIT---; ls -la /tmp/.uci/pon 2>/dev/null || echo none; '
    'echo ---RELOAD---; /etc/init.d/airoha-pond reload; cat /proc/uptime', 25.0)

samples = []
ready_streak = 0
for i in range(11):
    time.sleep(30)
    st = cmd(
        'echo ===T%d===; cat /proc/uptime; pondctl status --line line0; '
        'ponctl status --json; echo -n "deact="; dmesg | grep -c "Deactivate_ONU-ID"; '
        'echo -n "o5="; dmesg | grep -c "entered O5"; '
        'cat /sys/bus/platform/devices/1fb64000.ethernet/data_path; '
        'grep -E "rx_power_dbm|tx_power_dbm|tx_gate_enabled" /sys/kernel/debug/airoha-xpon-pon0/frontend; '
        'ip -s link show pon0 | head -n 4; dmesg | tail -n 6' % i, 25.0)
    samples.append(st)
    print('sample', i, 'service_ready=', '"service_ready":true' in st, flush=True)
    if '"service_ready":true' in st:
        ready_streak += 1
        if ready_streak >= 2:
            break
    else:
        ready_streak = 0
res['samples'] = samples
res['events'] = cmd('pondctl events --line line0 | tail -n 30', 20.0)
json.dump(res, open('tools/verify_uci_loid_flow_1115.json', 'w'), ensure_ascii=False, indent=1)
s.close(); RAW.close()
print('DONE')
