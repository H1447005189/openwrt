#!/usr/bin/env python3
"""Read-only snapshot of live SFU bridge / PPE / PON state."""
import serial, time, re, json, sys

s = serial.Serial('COM3', 115200, timeout=0.01)
s.dtr = False; s.rts = False
P = re.compile(rb'root@[^\r\n]*[#\$]')

def cmd(c, to=18.0):
    s.write((c + '\r').encode('ascii'))
    b = b''; t0 = time.time()
    while time.time() - t0 < to:
        x = s.read(65536)
        if x:
            b += x
            if P.search(b[-300:]) and b.count(b'root@') >= 2:
                break
        time.sleep(0.002)
    return b.decode('utf-8', 'replace').replace('\r', '\n')

CMDS = [
 'echo ===A===; cat /proc/uptime; uname -r; ip -br link show type bridge; ip -br link show pon0; ip -br link show lan1; ip -br link show eth1',
 'echo ===B===; bridge link show; echo ---MDB---; bridge mdb show; echo ---FDB---; bridge fdb show | grep -E "pon0|offload" | head -n 20',
 'echo ===C===; nft list flowtables 2>&1; echo ---PPE---; cat /sys/kernel/debug/ppe/bind 2>/dev/null | head -n 40',
 'echo ===D===; ponctl status --json | grep -o "onu_state[^,]*\|service_ready[^,]*\|rx_power_dbm[^,]*\|tx_power_dbm[^,]*\|serial_configured[^,]*\|onu_id[^,]*\|upstream_tx_armed[^,]*"; echo ---; pondctl status --line line0 | head -c 900; echo; echo -n "deact="; dmesg | grep -c Deactivate_ONU-ID',
 'echo ===E===; grep -n "flow_offloading\|igmp_snooping\|pon0\|br-lan" /etc/config/network /etc/config/firewall /etc/config/dhcp; echo ---PONCFG---; grep -n "loid\|multicast_gem_rx\|serial_number" /etc/config/pon',
 'echo ===F===; cat /sys/kernel/debug/airoha-xpon-pon0/frontend',
]
out = {}
for c in CMDS:
    tag = c.split(';')[0].replace('echo ===', '').replace('===', '')
    out[tag] = cmd(c, 18.0)
    print('======', tag, '======')
    print(out[tag])
s.close()
with open('tools/check_sfu_live_1235.json', 'w', encoding='utf-8') as f:
    json.dump(out, f, ensure_ascii=False, indent=1)
