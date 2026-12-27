# UART / U-Boot / RAM-only boot

- UART (CPU side, white outline above `AF1748`): 4 SMD pads, `1 = board TX`, `2 = board RX`, `3 = GND`, `4 = square pad with triangle = 3V3, do NOT connect`; GND also on SFP+ metal cage. 115200 8N1, CH342 VCC floating.
- Stock U-Boot `2023.04-g72347dea9 (Oct 19 2026)`, login `admin` / `stdONU101`, prompt `V2902A-S>`.
- `printenv`: `ipaddr=192.168.1.1`, `loadaddr=0x81800000`, `bootcmd=ldkernel;bargsenv;bootm 0x81800000#conf-1`.
- Stock `bootm` enforces RSA signature check (`Bad FIT kernel image format! (err=-99)`), then auto-syncs `tclinux_slave` -> `tclinux` (stock-to-stock recovery). Standard `booti` bypasses it; split `initramfs-uImage.itb` into raw ARM64 `kernel_raw_Image.bin` (84,074,504 B, LZMA-decompressed `kernel-1`) + `fdt-1` (27,781 B), then RAM-only:
```
tftpboot 0x81800000 192.168.1.101:kernel_raw_Image.bin
tftpboot 0x87000000 192.168.1.101:fdt-1
setenv bootargs console=ttyS0,115200
booti 0x81800000 - 0x87000000
```
`booti` does not decompress LZMA `kernel-1`; `0x80000000` is a rejected reserved region. Raw Image at `0x81800000` spans `airoha-npu` reserved `0x84000000-0x84a00000`, hence `npu_loaded=false` / `-EBUSY` in this test (harness artifact, not a code defect).
