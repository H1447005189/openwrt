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
