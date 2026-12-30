# VSOL V2902A-S XG/XGS read-only stock dumps

Stock firmware V1.4.00-261019, read-only via SSH (`user` shell: cat/ls/find/ps/logread/base64).
No reboot, no config change, no flash write on either device.

## Files
- `xg-readonly-all.txt`, `xgs-readonly-all.txt`: full read-only collection (MTD, cmdline, DTB, I2C, modules, /proc/lddla, /proc/xgpon, dmesg, processes).
- `xg-readonly-bob.txt`: base64 of the 4 live XG BoB files.
- `live-7570_bob.conf`, `live-bob.conf`: plain text copies from the live XG unit.
- `A60993.elf.dm.b64`, `A60993.elf.pm.b64`: base64-encoded binaries (decode with `base64 -d`).

## SHA256 of decoded BoB files (live XG unit)
- `7570_bob.conf`: 256 bytes, sha256 `e16e4404d1ec76a932c245b5f041f59b818fd190cd041717a85a0f54017fa4e7`
- `A60993.elf.dm`: 56 bytes, sha256 `5a43e5e2858fbfdd585eb94399c528d4b5d7fdcdc8fc35e9d22cd6821d59278f`
- `A60993.elf.pm`: 14788 bytes, sha256 `9a2fe07eeb0e7520908393b17b599dec1f5d0cd14d2150861637ec599aa676ca`
- `bob.conf`: 1024 bytes, sha256 `1ccd1175df10b798d16363038ff328ff4e6842c934464e976fa2176428b7470d`

Related: openwrt/openwrt#27866, Sirherobrine23/openwrt@471e6901, Sirherobrine23/airoha_kernel@8649e407.

## 2026-12-25 update: xPON calibration & board patch

- **`en7572-bob.bin`** (512 B): the **first 512 B** of `live-bob.conf` (1024 B; trailing 512 B are all `0xff`). Verified against `Sirherobrine23/airoha_kernel@8649e407`: `EN7572_BOB_SIZE = 512`, `AIROHA_LDDLA_BOB_FORMAT_A0A2`, `lddla_bob_import()` requires exactly 512 B, and `en7572_validate_bob()` checks `bob[0x180:0x200]` (38 `0xff`, 21 `0x00`, 69 other bytes -> PASS). sha256 `3ff8b702e7297d5a6071782a98c7e6b9bbd557355b697199f02f5a0ffe02af35` (recomputed on push).
- **XG and XGS share one stock firmware image and one BoB config** (owner confirmed; both load `en7572.ko`, no `en7573.ko`, identical `A60993.elf.pm`/`.dm` and `/etc/lddla/bob.conf`, only `pon_mode` XGPON vs XGSPON and cmdline labels differ).
- **xPON board-level DTS/image patch**: `H1447005189/openwrt:vsol-v2902a-s-xpon` -> `https://github.com/Sirherobrine23/openwrt/pull/7` (based on `Sirherobrine23/openwrt@airoha` / `471e6901`). Includes `art@6c80000` `calibration@60000`, `&i2c0 lddla@50` (`airoha,en7572`), `&xpon optical-frontends = <&en7572>`, `vsol_v2902a-s` initramfs-uImage.itb target.
- `V2902A-S-adaptation-cheatsheet.md`: one-page hardware/partition/calibration/UART/bring-up summary.

## 2026-12-30 update: OpenONU r36 full RAM-only working dataset

- **`openonu-r36-live-20261230/`** — complete desensitized underlying data that brought VSOL V2902A-S XG to O5 + SFU + PPPoE real traffic on OpenONU `v20261230-r36`: raw serial logs, measurement scripts, JSON evidence, FDT/QDMA overlap arithmetic, A/B stability isolation, RAM footprint and consolidated report. `SETUP-AND-FINDINGS.md` is the reproducible quick-start; `MANIFEST.json` lists sha256 of every file. Operator LOID, PPPoE credentials and tokens are redacted.
