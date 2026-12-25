# VSOL V2902A-S XG / XGS 第三方适配速查卡

> 数据来源：两台真机 V1.4.00-261019 只读采集（零写入、零重启）+ 离线原厂固件解包 + GitHub 主线/作者分支核对。
> 更新时间：2026-12-25

## 1. 机型与硬件

| 项目 | 值 |
|---|---|
| 型号 | VSOL V2902A-S（XG / XGS 两款） |
| SoC | Airoha AN7583ST，2× Cortex-A53，512 MiB RAM |
| 存储 | 128 MiB SPI-NAND，erasesize `0x20000` |
| 网口 | 1× 1GbE + 1× SFP+（10G） |
| DTB compatible | `airoha,an7583` |
| 原厂内核 | Linux `5.4.55`（2026-10-19 02:33 构建，同一次构建） |
| 串口 | `ttyS0,115200n8`；TTL `3V3-GND-RXD-TXD`（三角形焊盘为 3V3，多数 VSOL 光猫 TTL 被焊锡覆盖） |
| 原厂 U-Boot | 账号 `admin` / `stdONU101`，`run boot_tclinux` / `run boot_tclinux_slave`；可直接 TFTP 启动 `initramfs-uImage.itb`，**不写 flash** |

## 2. XG vs XGS 关键结论：**同一套固件、同一套 BoB**

用户确认每次升级两款都刷同一个包 `V2902A-S_all_boot_VSOL-V1.4.00-261019.tar`。实测完全吻合：

| 项目 | XG | XGS |
|---|---|---|
| `/proc/lddla/debug` | `pon_mode: XGPON` | `pon_mode: XGSPON` |
| `/proc/cmdline` | `vendor_name=MONU product_name=XB92` `ethaddr=b4:64:15:3c:26:60` | `vendor_name=ZTEG product_name=XA92` `ethaddr=80:f1:a8:7f:32:6a` |
| 模块集 | `econet_bob.ko`、`en7571.ko`、`en7572.ko`、`phy_10g.ko`、`xpon*.ko`（**无 `en7573.ko`**） | 完全相同 |
| BoB 文件 | `/etc/lddla/A60993.elf.pm`、`.dm`、`/etc/lddla/bob.conf`、`/etc/7570_bob.conf` | 同一套 |
| I2C | `1fbf8000.i2c` (`i2c0`)、`1fbf8100.i2c1` (`i2c1`)，无标准 client 节点 | 完全相同 |
| MTD 布局 | 10 分区逐字节一致 | 完全相同 |

**结论：只需一套 `en7572-*` 文件 + 一个 initramfs 镜像即可覆盖两款，PON 模式按 DTS/标签区分。**

## 3. 分区表（`/proc/mtd`，128 MiB SPI-NAND）

| MTD | 大小 | 名称 | 说明 |
|---|---|---|---|
| mtd0 | `0x00080000` | bootloader | 原厂 U-Boot |
| mtd1 | `0x00a00000` | kernel | 主系统内核 |
| mtd2 | `0x01600000` | filesystem | 主系统 rootfs |
| mtd3 | `0x00a00000` | kernel_slave | 备系统内核 |
| mtd4 | `0x01600000` | filesystem_slave | 备系统 rootfs |
| mtd5 | `0x00800000` | rootfs_data | 配置/overlay |
| mtd6 | `0x01000000` | framework | 主 framework |
| mtd7 | `0x01000000` | framework_slave | 备 framework |
| mtd8 | `0x00100000` | factory | MAC/出厂信息 |
| mtd9 | `0x00380000` | art | 绝对偏移 `0x06c80000`，3.5 MiB；含 BoB 校准 |

主线 PR #27866 的 `an7583-vsol-common.dtsi` 分区定义与真机一致。

## 4. BoB 校准（关键突破，无需 UART 定位偏移）

| 文件 | 大小 | SHA256 前缀 | 作用 |
|---|---|---|---|
| `/etc/lddla/A60993.elf.pm` | 14788 B | `9a2fe07eeb0e7520` | MD32 program memory（≤16 KiB，4B 对齐 ✓） |
| `/etc/lddla/A60993.elf.dm` | 56 B | `5a43e5e2858fbfdd` | MD32 data memory（≤4 KiB，4B 对齐 ✓） |
| `/etc/lddla/bob.conf` | 1024 B | `1ccd1175df10b798` | **前 512 B 即 EN7572 A0/A2 每台设备校准表**，后 512 B 全 `0xff` |
| `/etc/7570_bob.conf` | 256 B | `e16e4404d1ec76a9` | `en7571.ko`（1G BoB）占位，非校准 |

依据 `Sirherobrine23/airoha_kernel@8649e407`：
- `en7572_main.c`：`EN7572_BOB_SIZE = 512`，`AIROHA_LDDLA_BOB_FORMAT_A0A2`，`len` 必须恰好 512 B；`en7572_validate_bob()` 检查 `bob[0x180:0x200]` 不能全 `0xff` 也不能全 `0`。真机 `bob.conf` 前 512 B 的 `0x180-0x1ff` 含 38 个 `0xff`、21 个 `0x00`、69 个其他字节 → **完全通过校验**。
- `airoha_lddla_core.c`：`lddla_bob_load()` 优先读 DTS `nvmem-cells = <&..._bob>`（`calibration`），缺失时读 `firmware-name` 指定的 `/lib/firmware/airoha/*.bin`。
- 参考板 `en7580-quantum_c6500xk_v1.dts`：`art` 分区 `nvmem-layout` 中 `en7573_bob: calibration@60000 { reg = <0x060000 0x200>; }`，`&i2c0 lddla@50` + `&xpon { optical-frontends = <&en7573>; }`。V2902A-S 对应 `calibration@60000` + `airoha,en7572` + `optical-frontends = <&en7572>`。
- 原厂链路：`en7572.ko` 加载 `/etc/lddla/A60993.elf.pm`/`.dm`/`bob.conf`；`ecnt_sys get bob 7572` → `/etc/lddla/bob.conf`；`libblapi_system.so` 写 `reservearea` 用 `/userfs/bin/mtd -f writeflash /tmp/gpon_bob.conf 1280 %d reservearea`。

**已备好本地一套文件（`/lib/firmware/airoha/` 命名）**：`tftp-v2902a-s/airoha/` 与 `v2902a-s-en7572-firmware-bundle.zip`：
`en7572-pm.bin` (14788B)、`en7572-dm.bin` (56B)、`en7572-bob.bin` (512B)、`vsol-v2902a-s-bob.bin` (512B)。

## 5. 主线与 xPON 分支进度

| 仓库 / 议题 | 状态 |
|---|---|
| `openwrt/openwrt#27866`（主线板级支持，by oio oio） | 单 commit `559a8487`，1 commit / 12 文件，`mergeable=true`，3 项 FormalityCheck 全绿；`openwrt-ai` 审查意见已全部修复；**仅板级基础，未含 xPON 驱动** |
| `Sirherobrine23/openwrt@471e6901`（xPON 分支，内核 6.18） | `config-6.18` 已开 `CONFIG_AIROHA_XPON=y`、`CONFIG_BOB_AIROHA_LDDLA=y`、`CONFIG_BOB_AIROHA_EN7572=y`、`CONFIG_BOB_CALIB=y`；`an7583.dtsi` 含 `i2c0@1fbf8000`、`i2c1@1fbf8100`、`xpon_phy`、`xpon`、`gdm3`；**但无 V2902A-S 板级 DTS** |
| `H1447005189/openwrt:vsol-v2902a-s-xpon` | 基于 `471e6901` 的 V2902A-S xPON 板级 DTS + `image/an7583.mk` + 512B 校准固件，供作者评审 |
| 永久采集数据 | `https://github.com/H1447005189/openwrt/tree/vsol-v2902a-s-readonly-data/vsol-v2902a-s-data` |

## 6. 首测操作清单（待作者给 initramfs 镜像后执行）

1. 下载作者/自编译的 `...initramfs-uImage.itb`，放到 TFTP 根目录（同时备好 `airoha/` 下 4 个 BoB 文件）。
2. 电脑有线接 V2902A-S 的 1GbE 口，设静态 IP（如 `192.168.1.100`），电脑开 TFTP 服务。
3. 断电，按原厂 U-Boot（`admin/stdONU101`）TFTP 加载 `initramfs-uImage.itb` 并启动；**不刷写 flash、不改原厂分区**，断电即回原系统。
4. 起机后检查：`dmesg | grep -iE 'en7572|lddla|bob|xpon'`、`cat /sys/kernel/debug/...`、`ip link`（确认 `pon0`）。
5. 若作者坚持要 UART bootlog：按 `ttyS0,115200n8` + `3V3-GND-RXD-TXD` 接 CH342（**VCC 悬空**），开机抓 `reading ... BOB/7570` 类日志。

## 7. 设备安全边界（务必保持）

- 两台光猫全程 **未重启、未写 flash、未改原厂配置**；SSH 通过「安全 → 防火墙」调低 +「安全 → ACL」开 LAN SSH 开启，测试告一段落后按原路关回。
- 所有采集只执行 `cat`/`ls`/`find`/`ps`/`logread`/`date`/`uptime`/`base64`。
