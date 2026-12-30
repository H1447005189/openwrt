#!/usr/bin/env python3
"""Finish read-only U-Boot mtd0 CRC/sha1 precheck, TFTP DTB, then booti r36 RAM-only.
Kernel 84140040 B already loaded at 0x84a00000 by prior TFTP. No NAND write/saveenv/reboot.
"""
import json, re, time, serial

SERVER, KERN, FDT = '192.168.1.101', '0x84a00000', '0x8f800000'
BACKUP_CRC = '63aa6322'
BACKUP_SHA1 = '6dbc9cb61bc8307e20ca01582f5bc2e039483ef4'
RAW = open('tools/uboot_finish_precheck_and_boot_r36_1144_serial.log', 'wb')
ANSI = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]')
SH = re.compile(rb'root@[^\r\n]*[#$]')
UB = re.compile(rb'(V2902A-S>|AN7583>)', re.I)
D = {'ts': time.strftime('%Y-%m-%d %H:%M:%S')}
s = serial.Serial('COM3', 115200, timeout=0.03)
s.dtr = False; s.rts = False


def log(t):
    print('[%s] %s' % (time.strftime('%H:%M:%S'), t), flush=True)


def clean(b):
    return ANSI.sub(b'', b).decode('utf-8', 'replace').replace('\r', '\n')


def rd(t=0.08):
    b = b''; t0 = time.time()
    while time.time() - t0 < t:
        x = s.read(65536)
        if x: b += x; RAW.write(x); RAW.flush()
    return b


def wait(cond, to, quiet=0.12, hammer=0.0):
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
        time.sleep(0.003)
    return b, False


def ucmd(c, to=20.0, stops=None):
    rd(0.06); s.write((c + '\r').encode('ascii'))
    cond = (lambda b: any(k in b.lower() for k in stops)) if stops else (lambda b: UB.search(b[-300:]))
    out, ok = wait(cond, to, hammer=1.0)
    return ok, clean(out)


def scmd(c, to=15.0):
    rd(0.06); s.write((c + '\r').encode('ascii'))
    out, ok = wait(lambda b: SH.search(b[-300:]), to)
    return ok, clean(out)


b, ok = wait(lambda x: UB.search(x[-300:]), 120.0, 0.5, hammer=1.0)
if not ok:
    log('ERROR: U-Boot prompt not present: ' + repr(clean(b)[-300:]))
    raise SystemExit(2)
log('U-Boot prompt present (kernel already in RAM at 0x84a00000)')

for name, c, to in [
    ('help', 'help', 12.0),
    ('mtd_read_mtd0', 'mtd read bootloader 0x8f000000 0x0 0x80000', 30.0),
    ('crc32_mtd0', 'crc32 0x8f000000 0x80000', 30.0),
    ('sha1_mtd0', 'sha1sum 0x8f000000 0x80000', 30.0),
]:
    ok, out = ucmd(c, to)
    D[name] = out
    log('%s: %s' % (name, out.strip().replace('\n', ' | ')[:260]))
D['backup_mtd0_crc32'] = BACKUP_CRC
D['backup_mtd0_sha1'] = BACKUP_SHA1
D['mtd0_crc_match'] = BACKUP_CRC in D.get('crc32_mtd0', '').lower()
D['mtd0_sha1_match'] = BACKUP_SHA1 in D.get('sha1_mtd0', '').lower()
log('mtd0 crc32 match = %s, sha1 match = %s' % (D['mtd0_crc_match'], D['mtd0_sha1_match']))

_, o = ucmd('tftpboot %s %s:fdt-1' % (FDT, SERVER), 90.0,
            stops=(b'tftp complete', b'tftp error'))
D['tftp_fdt'] = o
if 'tftp complete' not in o.lower():
    log('ERROR fdt tftp failed'); D['error'] = 'tftp_fdt'
    json.dump(D, open('tools/uboot_finish_precheck_and_boot_r36_1144.json', 'w'), indent=1); raise SystemExit(3)
log('fdt TFTP complete')
ucmd('setenv bootargs console=ttyS0,115200 fstools_overlay_name=__ramonly__', 8.0)
s.write(('booti %s - %s\r' % (KERN, FDT)).encode('ascii'))
ok = wait(lambda x: SH.search(x[-300:]), 240.0, 0.2)[1]
if not ok:
    ok = wait(lambda x: SH.search(x[-300:]), 60.0, 0.2)[1]
if not ok:
    log('ERROR r36 shell prompt missing'); D['error'] = 'boot_prompt'
    json.dump(D, open('tools/uboot_finish_precheck_and_boot_r36_1144.json', 'w'), indent=1); raise SystemExit(4)
log('r36 RAM shell ready')
scmd('dmesg -n 1', 8.0)
for name, c in [
    ('version', 'uname -a; grep -m1 "Linux version" /proc/version; cat /etc/openwrt_release'),
    ('uptime', 'cat /proc/uptime'),
    ('firewall', 'grep -n "flow_offload" /etc/config/firewall'),
    ('pon', 'grep -n "loid\\|multicast_gem_rx" /etc/config/pon'),
    ('nft', 'nft list flowtables 2>&1'),
    ('ppe_debug', 'ls /sys/kernel/debug/airoha_ppe/ 2>&1; head -n 30 /sys/kernel/debug/airoha_ppe/bind 2>&1'),
    ('pon_status', 'ponctl status --json | grep -o "service_ready[^,]*\\|onu_state[^,]*\\|rx_power_dbm[^,]*"'),
]:
    _, t = scmd(c, 15.0)
    D[name] = t
    log('%s: %s' % (name, t.strip().replace('\n', ' | ')[:240]))
json.dump(D, open('tools/uboot_finish_precheck_and_boot_r36_1144.json', 'w'), indent=1)
s.close(); RAW.close()
log('DONE')
