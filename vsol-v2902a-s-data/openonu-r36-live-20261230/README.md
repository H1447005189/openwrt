# VSOL V2902A-S – OpenONU r36 full working dataset (2026-12-30)

Hardware: VSOL V2902A-S XG, Airoha AN7583ST + EN7572 BoB, 512 MiB DDR,
128 MiB W25N01KV SPI-NAND, ZTE OLT O5.

Firmware: `OpenONU/OpenONU` `v20261230-r36` (`dbf7b9b`, Linux 7.4 Final, native PON).
All tests were **RAM-only** (stock U-Boot volatile `setenv` + TFTP `kernel_raw_Image.bin`
at `0x84a00000` / `fdt-1` at `0x8f800000` + `booti`); no NAND writes, no `saveenv`,
no sysupgrade; power-cycling restores stock V1.4 O5.

## Contents
- `MANIFEST.json` – sha256 + size of every file, redaction policy.
- `README.md` – this file.
- `SETUP-AND-FINDINGS.md` – reproducible end-to-end bring-up commands, UCI/SFU template,
  PPE L2B / IPTV multicast offload, FDT/QDMA overlap arithmetic, A/B isolation matrix,
  stability crash lines and RAM footprint analysis.
- Raw serial logs, measurement scripts and JSON evidence from 11:15–17:16 (+08),
  plus the consolidated Chinese investigation report `VSOL-V2902A-S-TX暗态排查完整报告.md`.

## Redaction
Operator LOID, PPPoE credentials and personal API tokens are replaced with
`REDACTED_*` markers. Optical power, GEM/T-CONT IDs, VLANs, register values,
timestamps, crash lines and throughput counters are unmodified.

## Related
- Earlier 2026-12-27 hardware/BoB/calibration dataset: `../hardware-verification-20261227/`
- Upstream OpenONU issue: https://github.com/OpenONU/OpenONU/issues/32
- Airoha DTS PR: https://github.com/Sirherobrine23/openwrt/pull/7
