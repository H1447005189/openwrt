# VSOL V2902A-S (AN7583ST) 实机底层数据与 OpenONU initramfs 验证

两台自有设备（XG `MONU/XB92`、XGS `ZTEG/XA92`）2026-12-25..27 只读采集与仅内存启动验证。所有第三方启动均不写 NAND、不 `saveenv`、不做 sysupgrade，断电即回原厂。公开供 Airoha / EN7572 / xPON 开发者复现与适配。

## 核心结论
- EN7572 512 B 出厂 BOB 校准位于 `art@6c80000` 内偏移 **`0x260000`**（非参考板 `0x60000`，非 `0x260010`）。
- XG 上启动 OpenONU `v20261225-r25` initramfs（SNAPSHOT r0-cea63ed / Linux 7.4）实证 `airoha-en7572 0-0050: BOB loaded from NVMEM: A0=empty A2=valid`、`MD32 initialized`、`mode=xgpon`、`XG-PON RX started`，未走 `firmware-name` 回退。
- 两台 512 B BOB 有 59 B 不同（`0x160-0x1f7`），必须每机从 NVMEM 读取：
  - XG  sha256 `3ff8b702e7297d5a6071782a98c7e6b9bbd557355b697199f02f5a0ffe02af35`
  - XGS sha256 `07e53324135804c6805b4702ae4ba629db4f2029fe1e569fb3e8b398d40c04c3`
- 原厂 `bootm` 强制 RSA 验签；标准 `booti` 可仅内存绕过；TTL 点位、命令与限制见 `reports/` 与 `bootlogs/README-boot.md`。

## 目录
- `reports/` — 完整验证报告、反馈稿、速查卡
- `bootlogs/` — 原厂 U-Boot / EN7572 加载证据 / OpenONU initramfs 完整 bootlog / booti 实录
- `luci/` — LuCI/ubus 只读全量 JSON（25 调用、33 文件、8 目录）
- `readonly/` — 原厂系统只读采集
- `calibration/` — XG/XGS 512B BOB、`bob.conf`(1024B)、`A60993.elf.{pm,dm}` 的 hex 与 sha256
