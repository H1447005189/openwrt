# VSOL V2902A-S (XG) 实机验证完整报告 — OpenONU 修正版 initramfs

测试时间：2026-12-27 12:30–13:30 GMT+8｜全程仅内存加载，未写 NAND、未 `saveenv`，断电即回原厂。

## 1. TTL 与 U-Boot 实测信息（可复现）

- CPU 面（拆散热片那面）`AF1748` 上方白框内 4 个**贴片焊盘**（非通孔）：
  - `1 号圆焊盘` = 板子 UART **TX**（CH342 RX 接这里）
  - `2 号圆焊盘` = 板子 UART **RX**（CH342 TX 接这里）
  - `3 号圆焊盘` = **GND**（也可直接焊 SFP+ 金属笼 / RJ45 外壳）
  - `4 号三角方焊盘` = **3V3，绝不接**；CH342 VCC 悬空、档位 3.3V，115200 8N1，COM3=串口0
- 原厂 U-Boot 打断后需登录：`admin` / `stdONU101`，提示符 `V2902A-S>`
- `printenv`：`ipaddr=192.168.1.1`、`serverip=192.168.1.126`、`loadaddr=0x81800000`、`bootcmd=ldkernel;bargsenv;bootm 0x81800000#conf-1`、`product_name=XB92`、`vendor_name=MONU`、`ethaddr=b4:64:15:3c:26:60`、`W25N01KV` 128MiB SPI-NAND、512MiB DDR
- **原厂 `bootm` 强制 RSA 验签**，未签名 FIT 报 `Bad FIT kernel image format! (err=-99)` + `Signature checking prevents use of unit addresses (@) in nodes`，随后自动 `mtd read tclinux_slave` → `mtd write into tclinux`（原厂↔原厂自恢复，非第三方写入）。
- **绕过方式（纯内存）**：`help` 中有标准 `booti`，不经过厂商验签 `bootm`。从 `initramfs-uImage.itb` 拆出 `kernel-1`（LZMA，21,938,596 B）解压成裸 ARM64 `Image`（84,074,504 B）和 `fdt-1`（27,781 B），执行：
  1. `tftpboot 0x81800000 192.168.1.101:kernel_raw_Image.bin`
  2. `tftpboot 0x87000000 192.168.1.101:fdt-1`
  3. `setenv bootargs console=ttyS0,115200`（仅 RAM）
  4. `booti 0x81800000 - 0x87000000`

## 2. 内核启动核心证据（已存 `tools/openonu_initramfs_bootlog_xg.txt`）

```
Linux version 7.4 (OpenONU SNAPSHOT r0-cea63ed, target airoha/an7583)
Machine model: VSOL V2902A-S
0x000006c80000-0x000007000000 : "art"
airoha-en7572 0-0050: BOB A0 profile is erased; every mode runs from the calibrated A2 profile
airoha-en7572 0-0050: BOB loaded from NVMEM: A0=empty A2=valid
airoha-en7572 0-0050: MD32 initialized, chip=0x1388 rev=0x04e2 fw=0x2a los=0x00
airoha-xpon 1fb64000.ethernet: PON resources bound to pon0; mode=xgpon, MAC irq=43, PHY irq=44
airoha-xpon 1fb64000.ethernet: XG-PON RX started, irq=43, ONU-ID=1023 (invalid)
br-lan: port 1(lan1) entered forwarding state
```
**结论**：`art@6c80000` 内 `calibration@260000` NVMEM 路径实机生效；驱动未走 `firmware-name` 回退；`/sys/bus/nvmem/devices/mtd5/cells/calibration@260000,0` 存在且为 512 B、`atime` 显示刚被驱动读取。

原厂 U-Boot 侧同时实证：`IC detect: 757x` → `EN7572 RESET` → `Load /etc/lddla/bob.conf to flash_bob[]` → `MD32 PM/DM/BOB load data done!`（`tools/en7572_boot_evidence.txt`）。

两机 512 B BOB 校准备份 SHA256：
- XG：`3ff8b702e7297d5a6071782a98c7e6b9bbd557355b697199f02f5a0ffe02af35`
- XGS：`07e53324135804c6805b4702ae4ba629db4f2029fe1e569fb3e8b398d40c04c3`

## 3. LuCI / ubus 只读采集结果（原始 JSON 在 `tools/xg_luci_data/`）

- `system.board`：`VSOL V2902A-S` / `vsol,v2902a-s` / `OpenONU SNAPSHOT r0-cea63ed` / `kernel 7.4` / `rootfs_type=initramfs`
- `luci.getFeatures`：`offloading=true`、`firewall4=true`、`fullcone=true`、`wifi=false`、`opkg=false`、`apk=true`
- `network.device.status`：
  - `pon0`：up、carrier=false（未接光纤）、MAC `ce:a1:15:90:45:41`、mtu 1500
  - `eth0`（SFP+ 上联）：`10000F` 10Gbps 链路、hw-tc-offload=true、mtu 1504
  - `lan1`（GBE PHY）：`1000F`、`devtype=dsa`、`conduit=eth0`、hw-tc-offload=true
  - `br-lan`：bridge members `["eth1","lan1"]`、1000F、stp=true
  - `/sys/class/net`：`eth0 eth1 lan1 br-lan pon0 omci0 oam0 lo`
- `uci.get network`：`lan1.macaddr=b4:64:15:3c:26:60`（与 XG 原厂一致）；`br-lan` ports `lan1 eth1`
- `uci.get firewall`：`flow_offloading=1`、`flow_offloading_hw=1`、lan ACCEPT / wan REJECT
- `uci.get system`：LED `sfp` → `green:sfp` netdev `eth1` link tx rx
- `uci.get iptv`：`enabled=0`、`uplink=pon0`；`airoha-pon-debug.capture.enabled=0`；`dropbear` 开启 22
- `luci.airoha_npu.getStatus`：`npu_version=an7583_npu_rv32.bin (83K, 0d8bc1d2)`、`npu_loaded=false`、`memory_regions: npu-binary 0x84000000-0x84a00000`、qdma0 `0x87000000-0x89000000`、qdma1 `0x89000000-0x8a000000`（本次 `npu_loaded=false` 系裸内核加载地址占用 `0x84000000` 保留区导致 `-EBUSY`，非代码缺陷）
- `luci.openonu.telemetry`：`default_wan=pon0`、CPU 500–1200 MHz `schedutil`、内存 442272 KB（可用 ~254 MB）、温度 cpu-die 53℃ / cpu 54℃ / gbe 55℃、conntrack 67/65536
- `service.list` / `rc.list`：`airoha-pond` (line0) running、`dropbear` running、`dnsmasq` disabled、其余基本服务正常
- `/proc/mtd`：`bootloader 0x80000`、`tclinux 0x2000000`、`tclinux_slave 0x2000000`、`rootfs_data 0x2800000`、`factory 0x100000`、`art 0x380000`
- 目录：`/etc/config` 19 项、`/etc/modules.d` 55 项、`/sys/bus/nvmem/devices` 7 项（含 `mtd5` 的 `calibration@260000,0`）

## 4. 已知测试限制（非缺陷）

1. initramfs 自动挂载原厂 `rootfs_data` JFFS2 出现 `compression type 0x06` / CLEANMARKER 报错；未主动写入 flash。
2. root 在镜像 `/etc/shadow` 为空密码，LuCI 拒绝空密码；本次在浏览器中设置临时密码进入后台（仅内存生效）。
3. `airoha-npu` 因 `booti` 加载地址占用其 10 MiB 保留区而 `-EBUSY`；正式从 FIT `bootm` 加载即可避免。
4. 未接运营商光纤，`ONU-ID=1023` / `optical signal absent` 属正常；未做注册/写号测试。

## 5. 原始数据文件索引

- `tools/uboot_bootlog_xg.txt`、`tools/uboot_session.log`、`tools/uboot_cmd.log`、`tools/en7572_boot_evidence.txt`
- `tools/openonu_initramfs_bootlog_xg.txt`、`tools/openonu_initramfs_evidence_xg.txt`
- `tools/uboot_booti_try.log`、`tools/uboot_booti_try.py`、`tools/fit_extract.py`
- `tools/xg_luci_data/ubus.json`、`files.json`、`dirs.json`
- `vsol-v2902a-fw/V2902A-S-实机验证反馈.md`（精简版）
