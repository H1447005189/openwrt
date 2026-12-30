#!/usr/bin/env python3
"""Passive soak monitor v4: fixes v3 reboot/login detection blind spot.

v3 only checked REBOOT_SIG/LOGIN_SIG in a 0.08 s pre-drain; a reboot occurring
during the 18-command sampling loop fell into command buffers and was missed, so
the monitor kept writing to the login prompt. v4 checks every read chunk inside
cmd() and aborts the current round immediately on any reboot/login signature,
then pauses all serial writes for 300 s and dumps the raw capture to .events.

Read-only, RAM-only compatible; does NOT open COM3 until explicitly launched.
"""
import serial, time, re, json, datetime, sys

PORT = 'COM3'
INTERVAL = 25.0
DURATION = 3 * 3600
OUT = 'tools/soak_b.jsonl'
LOG = 'tools/soak_b.log'
ANSI = re.compile(rb'\x1b\[[0-9;?]*[ -/]*[@-~]')
P = re.compile(rb'root@[^\r\n]*[#$]')
REBOOT_SIG = (b'reboot: Restarting system',
              b'Restarting system', b'Autobooting in', b'Hit any key to stop autoboot',
              b'NOTICE:  BL2:', b'U-Boot TPL')
# Real procd crash lines are emitted via crash_kmsg() to /dev/kmsg with a kernel
# timestamp prefix. A bare literal match false-positives on our own command echo
# 'dmesg | grep -ci "Rebooting as procd has crashed"'.
CRASH_RE = re.compile(rb'\[\s*\d+\.\d+\]\s*Rebooting as procd has crashed')
LOGIN_SIG = (b'UserName:', b'OpenWrt login:', b'Please press Enter to activate this console')


def sig_hits(b):
    hits = [k.decode('ascii', 'replace') for k in REBOOT_SIG + LOGIN_SIG if k in b]
    if CRASH_RE.search(b):
        hits.append('KERNEL_Rebooting_as_procd_has_crashed')
    return hits

CMDS = [
 ('uptime', 'cat /proc/uptime'),
 ('state', 'ponctl status --json | grep -o "onu_state[^,]*"'),
 ('ready', 'ponctl status --json | grep -o "service_ready[^,]*"'),
 ('rx', 'ponctl status --json | grep -o "rx_power_dbm[^,]*"'),
 ('tx', 'ponctl status --json | grep -o "tx_power_dbm[^,]*"'),
 ('armed', 'ponctl status --json | grep -o "upstream_tx_armed[^,]*"'),
 ('deact', 'dmesg | grep -c Deactivate_ONU-ID'),
 ('o5', 'dmesg | grep -c "entered O5"'),
 ('oops', 'dmesg | grep -ci "oops\\|panic"'),
 ('procd', 'dmesg | grep -ci "Rebooting as procd has crashed"'),
 ('pon0', 'ip -s link show pon0 | tail -n 4'),
 ('eth1', 'ip -s link show eth1 | tail -n 4'),
 ('lan1', 'ip -s link show lan1 | tail -n 4'),
 ('fdb', 'bridge fdb show | grep -c offload'),
 ('mdb', 'bridge mdb show | grep -c offload'),
 ('ppe', 'cat /sys/kernel/debug/ppe/bind | head -n 40'),
 ('rate', 'cat /sys/kernel/debug/ppe/bind_rate'),
]


def clean(b):
    return ANSI.sub(b'', b).decode('utf-8', 'replace').replace('\r', '\n')


def log(msg):
    line = '[%s] %s' % (datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def stats(lines):
    nums = []
    for ln in lines:
        m = re.match(r'^(\d+)\s+(\d+)\s+(\d+)\s+(\d+)', ln)
        if m:
            nums.append([int(x) for x in m.groups()])
    if len(nums) >= 2:
        return nums[0] + nums[1]
    return None


def main():
    s = serial.Serial(PORT, 115200, timeout=0.01)
    s.dtr = False
    s.rts = False
    log('start passive soak v4 (full-field reboot detection) interval=%.0fs duration=%ds' % (INTERVAL, DURATION))
    passive = bytearray()
    t0 = time.time()
    n = 0
    pause_until = 0.0
    reboot_events = 0

    def record_event(trigger, raw):
        nonlocal pause_until, reboot_events
        reboot_events += 1
        # Never write to COM3 again after a reboot/login signature: stop all
        # serial writes permanently and keep passive listening only.
        pause_until = time.time() + 1e9
        log('EVENT %s -> STOP all serial writes permanently (passive listen only)' % trigger)
        txt = clean(bytes(raw))[-16000:]
        with open(LOG + '.events', 'a', encoding='utf-8') as f:
            f.write('TRIGGER=%s\n' % trigger + txt + '\n=== EVENT END ===\n')
        with open(LOG + '.crash', 'a', encoding='utf-8') as f:
            f.write('TRIGGER=%s\n' % trigger + txt + '\n=== CRASH END ===\n')

    def drain(t=0.06):
        b = b''
        t1 = time.time()
        while time.time() - t1 < t:
            x = s.read(65536)
            if x:
                b += x
        return b

    def cmd(c, to=6.0):
        s.write((c + '\r').encode('ascii'))
        b = bytearray()
        t1 = time.time()
        while time.time() - t1 < to:
            x = s.read(65536)
            if x:
                b += x
                passive.extend(x)
                if sig_hits(b):
                    return None, clean(bytes(b))
            if time.time() - t1 > 0.08 and P.search(bytes(b[-80:])):
                break
            time.sleep(0.002)
        txt = clean(bytes(b))
        lines = [ln.strip() for ln in txt.splitlines() if ln.strip() and not ln.strip().startswith('root@')]
        return [ln for ln in lines if c[:25] not in ln and not ln.startswith('echo ')], txt

    def sleep_passive(sec):
        """Continuously listen to COM3 during the inter-sample gap; return signature hits."""
        end = time.time() + sec
        hits = []
        while time.time() < end:
            x = s.read(65536)
            if x:
                passive.extend(x)
                for k in sig_hits(x):
                    if k not in hits:
                        hits.append(k)
            else:
                time.sleep(0.01)
        return hits

    passive.extend(drain(0.3))
    while time.time() - t0 < DURATION:
        rec = {'ts': datetime.datetime.now().isoformat(), 'elapsed': round(time.time() - t0, 1)}
        pre = drain(0.08)
        passive.extend(pre)
        hit = sig_hits(pre)
        if hit:
            record_event(hit, passive[-16000:])
        if time.time() < pause_until:
            rec['paused'] = True
            rec['passive_tail'] = clean(pre)[-800:]
            with open(OUT, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            sleep_passive(INTERVAL)
            continue
        aborted = False
        for key, c in CMDS:
            val, raw = cmd(c)
            if val is None:
                hit = sig_hits(raw.encode('utf-8', 'replace'))
                record_event(hit or ['SIGNAL_IN_CMD'], passive[-16000:])
                aborted = True
                break
            rec[key] = val
        if aborted:
            rec['aborted'] = True
            with open(OUT, 'a', encoding='utf-8') as f:
                f.write(json.dumps(rec, ensure_ascii=False) + '\n')
            sleep_passive(INTERVAL)
            continue
        rec['pon0_stats'] = stats(rec['pon0'])
        rec['eth1_stats'] = stats(rec['eth1'])
        rec['lan1_stats'] = stats(rec['lan1'])
        with open(OUT, 'a', encoding='utf-8') as f:
            f.write(json.dumps(rec, ensure_ascii=False) + '\n')
        n += 1
        g = lambda k, pat: (re.search(pat, ' '.join(rec.get(k, []))).group(1)
                            if re.search(pat, ' '.join(rec.get(k, []))) else None)
        if n % 6 == 1:
            log('sample#%d up=%s state=%s rx=%s deact=%s procd=%s oops=%s fdb=%s mdb=%s ppe=%d' %
                (n, rec['uptime'][0] if rec['uptime'] else '?',
                 g('state', r'"(O\d)"'), g('rx', r'rx_power_dbm":([-\d.]+)'),
                 g('deact', r'^(\d+)$'), g('procd', r'^(\d+)$'), g('oops', r'^(\d+)$'),
                 g('fdb', r'^(\d+)$'), g('mdb', r'^(\d+)$'), len(rec['ppe'])))
        gap_hit = sleep_passive(INTERVAL)
        if gap_hit:
            record_event(gap_hit, passive[-16000:])
    log('stop after %d samples, %d reboot events' % (n, reboot_events))
    s.close()


if __name__ == '__main__':
    main()
