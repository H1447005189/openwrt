# VSOL V2902A-S 不死 U-Boot / 安全回退 Runbook（离线草案，未实机执行）

> **状态：DRAFT，零设备写入。** 基于 `UNLOCK-UBOOT-SOP.md`、`stock-mtd0-env-78.txt`、`backup_xg_full_20261228/` 全盘备份与 `OpenONU/OpenONU#34` (`8208397207`) 离线整理。等待作者给出备槽安装、bootflag 切换、`boot_tftp_forever` 与 reset 键增强的确认后方可进入实机阶段。文中不含任何原厂 MAC/LOID/密码凭据。

## 1. 资产与校验基线

| 资产 | 大小 | SHA256 / CRC | 用途 |
|---|---:|---|---|
| `backup_xg_full_20261228/full_nand_112MiB.bin` | 117,440,512 B | SHA256 `6cd74491b5df2c9e69b9a55339e167061907e0ec52283a5bb2bf9ea7974d918b` | 全盘 112 MiB 逐字节回退基准 |
| `backup_xg_full_20261228/mtd0_bootloader.bin` | 524,288 B | SHA256 `430ffdb3e8591661f46ece6dd037ba2fd4f19b690d284e3c95d5be9e4b4bfae6`；env 区 `0x7c000` CRC32 LE `0x91083592`（覆盖 `0x7c004..0x80000`） | 原厂 BL2 + 78 项板级 env |
| `uboot-research/openonu-snapshot-r0-6464833-airoha-an7583-vsol_v2902a-s-tcboot.bin` | 524,288 B | SHA256 `0d4f9f7b97f050fe5a8d0514b72f6a164db034dd17e132263e4eec16310ea22b` | 开源 ATF BL2（**不含原厂 env**） |
| `uboot-research/openonu-r32-tclinux.bin` | 25,952,256 B (`0x18c0000`) | — | 含 `fip` + `fit` 的 UBI 镜像（阶段 A 备槽候选） |

实机只读预演已完成：`U-Boot` 下 `mtd read bootloader 0x8f000000 0x0 0x80000` + `crc32` = **`63aa6322`**，与 `mtd0_bootloader.bin` 比对一致（见 §66 与 `tools/uboot_finish_precheck_and_boot_r36_1144.py/.json`），证明 U-Boot 侧 `nand read` 口径和备份一致。

## 2. 两套 `/proc/mtd` 视图（防止写错分区）

同一 128 MiB SPI-NAND（W25N01KV，擦除块 128 KiB），原厂 5.4 与 OpenONU 7.4 分区编号不同：

| 物理偏移 | 大小 | 原厂 V1.4 | OpenONU 7.4 / U-Boot DTB | 备份文件 |
|---|---:|---|---|---|
| `0x000000` | 512 KiB | `mtd0 bootloader` | `mtd0 bootloader` | `mtd0_bootloader.bin` |
| `0x080000` | 10 MiB | `mtd1 kernel` | `mtd1 tclinux`(32 MiB 合并) | `mtd1_kernel.bin` |
| `0x1680000` | 22 MiB | `mtd2 filesystem` | ↑ | `mtd2_filesystem.bin` |
| `0x2080000` | 10 MiB | `mtd3 kernel_slave` | `mtd2 tclinux_slave`(32 MiB 合并) | `mtd3_kernel_slave.bin` |
| `0x2c80000` | 22 MiB | `mtd4 filesystem_slave` | ↑ | `mtd4_filesystem_slave.bin` |
| `0x4080000` | 40 MiB | `mtd5 rootfs_data`(8M)+`mtd6/7 framework`(16M×2) | `mtd3 rootfs_data` | `mtd5/6/7_*.bin` |
| `0x9080000` | 1 MiB | `mtd8 factory` | `mtd4 factory` | `mtd8_factory.bin` |
| `0x9180000` | 3.5 MiB | `mtd9 art` | `mtd5 art` | `mtd9_art.bin` |

**原则**：所有 A/B 写入统一在 U-Boot 下按**物理偏移**进行，绕开两套视图差异；原厂 `bootcmd=ldkernel;bargsenv;bootm 0x81800000#conf-1`、`tclinux_info=0x36d713,...` 与主/备槽选择相关，须先读 `sys bootflag` / `tclinux_info` 确认当前活动槽。

## 3. 原厂 78 项 env 的关键依赖（不可直接丢弃）

`mtd0` 最后 16 KiB env 区包含 78 项板级参数，**开源 `tcboot.bin` 不含这些变量**：
- 启动链：`bootcmd`、`bootdelay=5`、`bootfile=tclinux.bin`、`uboot_filename=tcboot.bin`、`loadaddr=0x81800000`、`root=/dev/mtdblock6 ro`、`rootfs_partition_name=filesystem_slave`；
- SerDes/RF：`serdes_pon=000`、`serdes_ethernet=310`、`serdes_usb1=002`、`serdes_wifi1/2=005`、`rfb_*`（15 组）+ `rfb_cfg`/`rfb_no`/`rfb_id1/2`、`country_code=ff`、`onu_type=61`；
- DRAM/板级：`sdram_conf=0x00108893`、`qdma_init=802188`、`dram_limit=512M`、`board_args=ffffffff:0000000c`、`board_name=en7583_evb`、`bd_name=V2902A-S`、`product_name=XB92`、`vendor_name=MONU`；
- GPIO/升级：`dsl_gpio=12`、`internet_gpio=13`、`ether_gpio=0c`、`power_gpio=1515`、`rst_gpio=35`、`multi_upgrade_gpio=...`、`upged=0`。

**约束**：阶段 A/B 保留原厂 BL2 与 env 不动；仅阶段 C（最后）才允许考虑替换 `bootloader`，且必须先把 78 项板级参数映射到开源 U-Boot 默认 env 或 DTB，并保留 `0x7c000..0x80000` env 区。注意 `0x7c000` 不是 128 KiB 擦除块边界，**只修 env 须按整块 `0x60000..0x80000` 回写**，并核实该块前半部分在开源 BL2 中是否承载代码；不确定时整块 512 KiB 回写。

## 4. 分阶段执行门禁（顺序不可颠倒）

### 阶段 0：写前只读门禁（每次写操作前必须重做）
1. `help` / `help nand` / `?` 核对 U-Boot 实际命令语法（含 `nand read/erase/write` 是否带 `.part`、offset 口径），不凭假设写命令。
2. `mtd read bootloader 0x8f000000 0x0 0x80000` + `crc32` 与 `mtd0_bootloader.bin` 逐字节/CRC 比对；备槽前 512 KiB 读出与 `mtd3_kernel_slave.bin` 比对。
3. 读取当前 `bootflag` / `tclinux_info`，确认活动槽与备槽；确认 SPI-NAND WP 状态与 TTL 串口、TFTP 192.168.1.101 可用。
4. 确认 `backup_xg_full_20261228/full_nand_112MiB.bin` 完整保留。

### 阶段 A：仅写备槽（推荐首步，Boot ROM 与原厂 BL2 全程不动）
- 目标：`0x2080000`，长度 `0x2000000`（32 MiB）；镜像 `openonu-r36-tclinux.bin`（或经作者确认的 A/B UBI，大小须 `< 0x2000000`）。
- 只读核验 `nand read` 口径 → `tftpboot` 下载 → `nand erase 0x2080000 0x2000000` → `nand write` → 回读比对 → 通过 `sys bootflag swap` 或 U-Boot 侧槽位选择切备槽启动。
- 验收：开源 BL31+U-Boot 起得来、TFTP 可用、能加载 FIT；失败则断电切回主槽。
- **待作者确认**：具体 bootflag/槽位切换命令与 OpenONU 双槽 `fip` 布局。

### 阶段 B：A/B 双槽互备
- 阶段 A 通过后，将同一经验证的 UBI 写入主槽 `0x80000`（32 MiB），仍保留原厂 BL2 与 env。
- 验收：`sysupgrade` 与 A/B 回退可用、两槽均可引导。

### 阶段 C：替换 `bootloader`（最后、风险最高）
- 仅在作者给出开源 `tcboot.bin` 的板级 env 方案与 `boot_tftp_forever` / reset 键救援增强后执行。
- 回写原厂 `mtd0_bootloader.bin` 模板：TFTP 下载 → 校验长度 `0x80000` → `nand erase 0x0 0x80000` → `nand write 0x81800000 0x0 0x80000` → 回读比对 → 断电重启。
- **禁止**：未通过阶段 0 门禁前执行任何 `nand write` / `saveenv` / `sysupgrade`。

## 5. 红线与当前状态

- PON 注册已闭环（r36 O5 + service_ready + SFU/PPPoE 真流），但**不死 U-Boot 未就位**，因此仍严格 RAM-only：只 TFTP 引导 RAM 内核/DTB，绝不写 NAND、不 `saveenv`、不刷机、不多次热 reboot；断电回官方 V1.4 O5。
- 本文件为离线草案，**未在任何目标机上执行**；`OpenONU/OpenONU#34` 已发布 `8207880264`、`8209621350`，等待作者回复。
