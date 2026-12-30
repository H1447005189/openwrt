#!/usr/bin/env python3
"""One-shot, read-only resource snapshot over COM3 (for aligned stock vs OpenONU comparison).

Usage: python -u tools/resource_probe.py <tag>
Run only when COM3 is free (no soak monitor active). Sends only read-only commands.
"""
import serial, time, re, json, sys, datetime

TAG = sys.argv[1] if len(sys.argv) > 1 else 'probe'
ANSI = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]')
SH = re.compile(rb'root@[^\r\n]*[#$]')
s = serial.Serial('COM3', 115200, timeout=0.01)
s.dtr = False
s.rts = False
OUT = {'tag': TAG, 'ts': datetime.datetime.now().isoformat(), 'commands': {}}


def rd(t=0.05):
    b = b''
    t0 = time.time()
    while time.time() < t0 + t:
        x = s.read(65536)
        if x:
            b += x
    return b


def clean(b):
    return ANSI.sub(b'', b).decode('utf-8', 'replace').replace('\r', '\n')


def cmd(c, to=12.0):
    rd(0.05)
    s.write((c + '\r').encode('ascii'))
    t0 = time.time()
    b = b''
    while time.time() - t0 < to:
        x = s.read(65536)
        if x:
            b += x
        if time.time() - t0 > 0.08 and SH.search(b[-80:]):
            break
        time.sleep(0.002)
    return clean(b)


b = rd(0.5)
if not SH.search(b[-300:]):
    s.write(b'\r')
    t0 = time.time()
    while time.time() - t0 < 5.0:
        x = s.read(65536)
        if x:
            b += x
        if SH.search(b[-200:]):
            break
    if not SH.search(b[-300:]):
        print('ERROR: no shell prompt; refusing to write commands')
        s.close()
        raise SystemExit(2)

CMDS = [
    ('uptime', 'cat /proc/uptime'),
    ('loadavg', 'cat /proc/loadavg'),
    ('meminfo', 'cat /proc/meminfo'),
    ('free', 'free -m'),
    ('df', 'df -h'),
    ('ps', 'ps w'),
    ('top', 'top -b -n1 | head -n 22'),
    ('modules', 'cat /proc/modules | wc -l'),
]
for k, c in CMDS:
    OUT['commands'][k] = cmd(c, 15.0)
    print('collected', k, flush=True)

json.dump(OUT, open('tools/resource_%s.json' % TAG, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
s.close()
print('SAVED tools/resource_%s.json' % TAG)
