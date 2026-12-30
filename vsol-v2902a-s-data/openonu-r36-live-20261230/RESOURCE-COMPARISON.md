# Measured RAM footprint: OpenONU r36 SFU vs stock V1.4 (same-caliber, 2026-12-30 19:40–19:44 +08)

Both snapshots were taken read-only over COM3 at 115200 with the same commands
(`free -m`, `cat /proc/meminfo`, `top -b -n1`, `ps w`, `df -h`, `cat /proc/modules | wc -l`).

| Metric | Stock V1.4 (default HGU, O5) | OpenONU r36 SFU (B-round, 3.06 h uptime) | Delta |
|---|---:|---:|---:|
| MemTotal | 411,228 kB (401.6 MiB) | 481,108 kB (469.8 MiB) | +68,880 kB (+68.2 MiB) |
| `top` used | 87,096 kB (85.1 MiB) | 164,224 kB (160.4 MiB) | **+77,128 kB (+75.3 MiB)** |
| MemFree | 324,380 kB | 316,884 kB | -7,496 kB |
| MemAvailable | 315,632 kB (308.2 MiB) | 294,676 kB (287.8 MiB) | **-20,956 kB (-20.5 MiB)** |
| Shmem | 336 kB | 66,024 kB (64.5 MiB) | **+65,688 kB** |
| Cached | 22,148 kB | 66,024 kB | +43,876 kB |
| Slab | 37,344 kB | 37,364 kB | +20 kB |
| Committed_AS | 9,516 kB | 78,688 kB | +69,172 kB |
| SwapTotal | 0 | 239,612 kB (0 used) | +239,612 kB |
| User processes/threads (`ps w`) | 55 | 151 | +96 |
| Kernel modules | 105 | 92 | -13 |
| `/etc/init.d` scripts | 43 | 40 | -3 |
| Root filesystem | `/rom` squashfs 9.3M (100%) + overlay 8M | `tmpfs /` 234.9M, 64.2M used (27%) | initramfs resident |

**Conclusion:** stock V1.4 uses significantly less RAM in absolute terms
(85.1 MiB vs 160.4 MiB used, 308.2 vs 287.8 MiB available) even though r36 has
68.2 MiB more MemTotal because its DTB reserves less memory (42.2 MiB vs ~110 MiB).
The dominant gap is the **64.5 MiB Shmem / 64.2 MiB `tmpfs /`** from the
60.15 MiB uncompressed cpio initramfs resident in RAM, plus **96 extra user
processes/threads** (SFU template did not disable dnsmasq/avahi/ntpd/ttyd/ujail,
etc.). Slab is essentially identical (37.3 MiB on both), so kernel footprint is
comparable. Stock SFU mode (`99_factory_mode` disables 24 services vs HGU 6)
would be even lighter. Removing the 29.45 MiB Samba chain and moving to a thin
initramfs + squashfs on UBI is required to push OpenONU below stock RAM usage,
and also brings the raw Image under the 38.0 MiB QDMA avoidance threshold.
