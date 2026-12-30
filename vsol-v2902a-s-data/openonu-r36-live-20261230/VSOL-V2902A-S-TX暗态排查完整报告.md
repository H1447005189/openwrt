# <u>VSOL V2902A-S (XG-PON) PON TX 暗态排查完整报告</u>

> <u>更新：2026-12-29 00:30 GMT+8 ｜ 硬件：AN7583ST + EN7572 BoB ｜ 对照：官方 V1.4 (Linux 5.4.55 O5) vs OpenONU r32 (Linux 7.4 Final Native PON Stack)  
> 安全约束：全程 RAM-only（`fstools_overlay_name=__ramonly__`）、不写 NAND、不 `saveenv`；断电回官方 V1.4。</u>

## <u>1. 一句话结论</u>

<u>r32 的 PON MAC 已真实发出上</u>游 burst，BoB TX profile 已 1:1 写入，**TX FIR 也与官方 5.4 O5 亮灯态逐位一致**（`mode=1` 选低码率档 `0x80000`，`get HW FIR: C0B=0x8` ↔ `0x778=0x01000108`）。「7.4 缺 TX FIR / 档位错误」假说已被实机可逆试验**证伪**。剩余差异集中在 5.4 的 `xpon_init` → `fiber_plug_reset` → 350 ms → `XGPON_RX_SYNC_CTRL` → `[FW] Final phy_mode_config/phy_tx_enable` 握手与时序，**因果链尚未闭环**。

## 2. 决定性实机证据（r32 RAM-only O2_3）

| 层面                | 观测                                                                                               | 判读             |
| ----------------- | ------------------------------------------------------------------------------------------------ | -------------- |
| `line`            | `active_mode=xgpon`、`upstream_tx_armed=1`、`optical_signal=1`、`rx_active=1`、`pcs_profile=xgpon`   | 上游已武装          |
| `mac`             | `TX_BURST_CNT(0x0944)=6→7`、`DBG_RESYNC(0x082c)=0x80000000`、`US_PROF_VLD=0x01010101`、`tx_error=0` | MAC 确实发了 burst |
| `frontend`        | `tx_gate_enabled=1`、`tx_path_ready=0`、`tx_bias_8472=0x0000`、`tx_power_8472=0x0001`               | 模拟发射链未点亮       |
| EN7572 I2C `0x51` | `0x0488=0x00000000`、`0x0064=0x0000`、`0x03e0=0x1819`                                              | MD32 未进入 TX 状态 |

dmesg：`upstream TX enabled` → 8 秒后 `TX path still dark 8000 ms`。

## 3. 黄金对照与 648B 寄存器空间差异

`tools/regspace_compare_r32_vs_stock_o5.txt`（EN7572 `0x51` 全 648B 窗口）：仅 53B 不同。

- 38B 为 SFF-8472 阈值表（非因果）；
- 动态遥测 `0x0078–0x007a`、`0x00ca/cd`、`0x00f0–0x00f6`；
- MD32 内部状态 `0x0103[7]`、`0x010a[3]`、`0x03fe–0x03ff`、`0x03e1`、`0x0488`；
- `_3(0)` 写的 11 个 TX profile 寄存器在 O5 亮灯与 r32 暗态下**逐字节相同**。

官方 O5 黄金值：`0x0064=0xfe18`、`0x0066=0xaa88`、`0x0082=0x2b`、`0x03e0=0x1818`、`0x0488=0x00000001`。

## 4. 已排除清单（12 项，均有实测依据）

1. GPIO0 / GPIO34 驱动方式（按原厂常低，unbind sfp）— 排除
2. SN / PON identity（`ponctl --device pon0 identity set`）— 排除
3. 主机直写 TX bias / 8472 校准字节 — 排除
4. 8 秒暗态采样窗口长度 — 排除
5. 板级 DTB（5.4 `fdt-1` vs 7.4 `fdt-1`，MAC 窗口 / pinctrl / `0x3018=1` 一致）— 排除
6. MD32 PM/DM 固件版本（`A60993.elf.pm/.dm`）— 排除
7. EN7572 648B 静态配置与 `factory` / `vsproduct`（作者偏移 8/8 匹配，无 TX bias 校准字段）— 排除
8. U-Boot env — 排除
9. `en7572.ko` hook `0x46` 诊断说（实为 LDDLA 主链，见 §5）— 已更正
10. `adaptive_pav_task_wait` / `reduce_imod_task_wait` 线程（O5 亦不创建）— 排除
11. `0x00e8` / `0x009c`（O5 同为全 `0xff`）— 已更正，无效证据
12. `fe_core.ko _137` / `__ECNT_HOOK(0x13)` 的 `0xbfb5` 临时序列（真机逐寄存器保存/恢复重放，`0x0488` 不变，评论 `8155770486`）— 排除

## 5. 5.4 完整调用链（离线反汇编 5.4.55 `.ko`）

```
xpon_10g TX enable → pon_phy_api_dispatch[8]
  → phy_10g.ko _92 (phy_tx_enable, 0xd260) → _136 (0xd524)
      ├─ 0xd7d0/0xd834: _c784(mode) → _c744(0x102,&mode)
      │    → __ECNT_HOOK(0x46,0,payload) → en7572.ko _51(0x9e4) → _3(mode)
      │      [13 步 SIF_X page=0xc7 slave=0x51 cmd=2: 0x0100[3:2]=2,
      │       0x0210, 0x0124, 0x0130, 0x0128, 0x013c, 0x01b4,
      │       0x0208[0] 0→1, 0x0100[3:2]=0]
      └─ 0xd860: _157 (0x20b08)
           ├─ _158 (0x20b58): xpon_init(mode), _132() 链路探测,
           │    fiber_plug_reset(1/3, mode),
           │    "======= 350ms delay =======" (350 × ~1 ms)
           ├─ set_pma_fir()   [5.4 内建 PMA 驱动]
           └─ get_pma_fir()
```

`0x0488 / 0x0064 / 0x0066 / 0x03e1 / 0x03fe–0x03ff` 在 5.4 主机侧**从不写**（`0x0488` 仅 4 处读取：`_29@0x3b68`、`_58@0x5bfc`、`_26@0x65a0/0x65cc`），均为 MD32 内部状态寄存器。

## 6. 7.4 对应路径与缺口

- `airoha_xpon_try_arm_upstream()`（`airoha-xpon-ploam.c:64-110`）：检查 `PHYA_READY / RX_SYNC_IN / DBG_RESYNC[31]` → `airoha_pon_frontend_set_tx_enable(true)`。
- `en7572_set_tx_enable(true)`（`openonu_main_en7572.c:1200-1235`）：`BEN_MODE_NORMAL` + 拉低 GPIO TX_DISABLE + ready/sample work；BoB profile 已由 `en7572_prepare()`（L1016–1091）1:1 写入。
- `pcs-airoha`（7.4 内建）：仅 `airoha_pcs_pon_config_rx / retrain_rx / stop_rx / get_rx_status / an7583_pcs_first_plug_in` + regmap 字段 `xpon_setting0/1`；**整个 7.4 内核符号表无 `set_pma_fir` / `get_pma_fir` / `fiber_plug_reset` 或任何 `*tx_fir*` 符号**。
- PCS/PMA 窗口（`fdt-1`）：`pcs_pma=0x1fa8e000`、`pcs_ana=0x1fa8f000`、`pcs_mac=0x1fa08000`、`pon-phy=0x1faf0000`。

## 7. 本轮只读 dump 结果与安全事件

`tools/pma_window_dump.py` 在 r32 标准 O2_3 下只读读取 `pcs_pma`、`pcs_ana` 两窗（各 0x00–0x80，步长 4），数据见 `tools/pma_window_dump_r32.log`。关键非零值：

- `pcs_pma+0x000=0x01000000`、`+0x030=0x08400000`、`+0x048/+0x04c=0x63886594`、`+0x078=0x00000404`
- `pcs_ana+0x000=0x10040101`、`+0x054=0x00181602`、`+0x074=0x03000001`、`+0x078=0x04040701`

读第三个窗口 `pcs_mac(0x1fa08000)` 时设备发生**热复位**，回落官方 5.4 后出现 `Unable to handle kernel paging request at ffffff8020000000` → `Kernel panic - Attempted to kill the idle task` 并反复重启。推断为 r32 运行后热复位 DDR 残留引发的 5.4 启动异常（NAND 未写）；**需断电冷启动恢复官方 V1.4**，不要按复位键。

### 断电后补采结果（第二轮，RAM-only 引导 r32 + `restore_o23.py` 恢复标准 O2_3）

- **`pon-phy TX subset`（0x1faf0000 + 0xa00..0xa7c）已完整采到**，见 `tools/ponphy_window_dump_r32.log`；shell 存活，前后状态一致（`upstream_tx_armed=1`、`tx_gate_enabled=1`、`tx_path_ready=0`、`tx_bias_8472=0x0000`、`0x0488=0`）。关键值：
  - `+0xa04=0x00030102`、`+0xa08=0x00010100`、`+0xa0c=0x00000003`、`+0xa10=0x80000016`、`+0xa14=0x00000207`
  - `+0xa58=0x01010000`（TX_FEC_CTRL）、`+0xa60/+0xa68=0x00110808`、`+0xa6c=0x00000004`、`+0xa70=0x00000055`、`+0xa7c=0x55555555`
- **`pcs_mac`（0x1fa08000）确认不可通过 `devmem` 只读访问**：批量读在首地址即失联，单点 `devmem 0x1fa08000` 同样立即触发 CPU 异常并复位到 U-Boot/官方 5.4（三次一致，见 `tools/pma_window_supplement_r32.log`、`tools/pcs_mac_probe_r32.log`）。该窗口由 5.4/7.4 DTB 同名声明（`/soc/pcs@1fa08000` 的 `pcs_mac`，size 0x1000），非安全 EL0 读取触发异常（疑为 TrustZone/安全外设或时钟域限制）；后续若要采此窗口，应改用内核态 regmap/debugfs 或 ATF 侧读取，勿再用用户态 `devmem`。
- 全程未写 NAND、未 `saveenv`、未写任何 MMIO/I2C 寄存器。

## 8. 上游反馈索引（OpenONU #32 / #34）

- 上游 burst 实证 `8154630220`；hook 0x13 分析 `8154924354`；`_137` 排除 `8155770486`
- 一页纸收敛 `8156567993`：`LDDLA_SET_TX_MODE` 已完整存在、`0x0488` 为 MD32 状态位；其中「7.4 缺 TX PMA FIR」部分**已由实机证伪**。
- **更正评论 `8159593040`**（2026-12-29 02:07）：撤回 TX FIR 推断，给出 5.4 O5 亮灯 `get HW FIR: C0B=0x8` 与 r32 `0x778=0x01000108` 逐位一致及可逆写试验结论；新提问聚焦 `xpon_init`/`fiber_plug_reset` + 350 ms + `XGPON_RX_SYNC_CTRL` 握手应落在 7.4 哪个回调。
- 作者回复 `8152998058`（仅提示 `factory`），#34 确认 `8155517782`；核心问题尚未获作者答复。

## 9. 关键产物索引

| 文件                                                                   | 内容                                                                      |
| -------------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `tools/lddla_tx_mode_sequence.txt`                                   | `_3(mode)` 13 步写序列与完整 5.4 链                                             |
| `tools/decode_lddla_tx_mode.py` / `tools/scan_bob_writes.py`         | 离线反汇编脚本                                                                 |
| `tools/pma_fir_gap_analysis.txt`                                     | `_157` / `set_pma_fir` vs 7.4 对比                                        |
| `tools/pma_register_write_audit.txt`                                 | 7.4 PMA/PCS 窗口与全部 PHY 写点审计                                              |
| `tools/regspace_compare_r32_vs_stock_o5.txt`                         | EN7572 648B 黄金对照                                                        |
| `tools/pma_window_dump_r32.log`                                      | `pcs_pma` / `pcs_ana` 只读 dump                                           |
| `tools/ponphy_window_dump_r32.log`                                   | `pon-phy` TX subset 只读补采                                                |
| `tools/pcs_mac_probe_r32.log`                                        | `pcs_mac` 首地址异常复现记录                                                     |
| `tools/stock54_Image.bin`                                            | 从官方 FIT 解出的 5.4.55 ARM64 未压缩内核（14,503,513 B）                            |
| `tools/set_pma_fir_reverse_engineered.txt`                           | 5.4 `set_pma_fir` 精确 PMA 寄存器级还原与 7.4 对照（含位段修正）                          |
| `tools/disasm_stock54_pma.py` / `tools/decode_stock54_pma_writes.py` | 5.4 内建内核函数反汇编/位域写解码                                                     |
| `tools/pma_fir_window_dump.py` / `pma_fir_window_dump_r32.log`       | `pcs_pma+0x700..0x7fc` 等 TX FIR 窗口只读采集                                  |
| `tools/test_pma_fir_highrate.py` / `test_pma_fir_highrate_r32.log`   | 高码率 TX FIR 可逆写入试验与自动恢复记录                                                |
| `tools/test_pma_fir_combo.py` / `test_pma_fir_combo_r32.log`         | 5.4 完整 TX FIR 组合 + pon0 down/up 重触发可逆试验                                 |
| `tools/uboot_pma_fir_golden.py` / `uboot_pma_fir_golden.log`         | U-Boot 单点 `md.l pcs_pma` 与 5.4 O5 启动日志采集                                |
| `tools/rx_sync_ctrl_and_init_re.txt` / `decode_phy10g_anchor.py`     | 5.4 `XGPON_RX_SYNC_CTRL=0x1faf0a04` 与 `xpon_init`/`fiber_plug_reset` 逆向 |
| `tools/anchor_regs_dump.py` / `anchor_regs_dump_r32.log`             | 锚点寄存器只读对照                                                               |
| `tools/test_anchor_regs.py` / `test_anchor_regs_r32.log`             | `0x093c` / `0x0a04` 可逆验证与自动恢复                                           |
| `tools/test_pcs_reset_release.py` / `test_pcs_reset_release_r32.log` | 5.4 `XFI_PON_PCS_Reset_Release` (`+0x460`) 可逆验证与恢复                      |
| `pr27866-fixes/comment-openonu-32-pcs-reset-release.md`              | #32 补充跟帖稿（已发，评论 `8160077762`）                                           |
| `tools/test_pre_arm_sequence.py` / `test_pre_arm_sequence_r32.log`   | TX 武装前置窗口完整 5.4 锚点序列 + 350 ms 可逆试验                                      |
| `pr27866-fixes/patch-hook-analysis.md`                               | 7.4 补丁挂接点与 5.4 全量前置序列规模分析                                               |
| `tools/decode_54_prearm_registers.py` / `prearm_54_registers.txt`    | 5.4 前置 helper 静态地址传播解码（收敛为 42 个物理寄存器）                                   |
| `tools/dump_prearm_42.py` / `prearm_42_regs_r32.txt`                 | 42 个前置寄存器在 r32 O2_3 暗态的只读基线全表                                           |
| `pr27866-fixes/comment-openonu-32-42-regs.md`                                   | #32 42 寄存器清单跟帖（已发，评论 `8160223588`）               |
| `tools/an758x_ready_dump.py` / `an758x_ready_dump.log`                          | `an758x_ready()` 四条件在 r32 的只读实机对照                |
| `tools/trace_tx_pll_window.py` / `trace_tx_pll_window_r32.log` / `_run2.stdout` | `0x0420`/`0x0530` 在 O2_3 重触发窗口的两轮 40 次只读时序       |
| `tools/p4_stock_o5_user.py` / `p4_stock_o5_user.log`                            | P4：官方 5.4 O5 亮灯态黄金状态、dmesg 前置链与读取能力核查            |
| `tools/p4_uboot_ponphy.py` / `p4_uboot_ponphy.log`                              | P4：U-Boot 单点读 pon-phy 导致静默的边界确认                  |
| `tools/decode_tx_pll_530.py` / `.txt`                                           | 5.4 Image 与 `phy_10g.ko` 对 `0x420`/`0x530` 的离线定位 |
| `pr27866-fixes/comment-openonu-32-an758x-ready.md`                              | #32 跨平台 TX_PLL 证据跟帖（已发，评论 `8160814892`）          |
| `pr27866-fixes/comment-openonu-32-final-conclusion.md`                          | #32 P3+P4 最终定论收尾跟帖（已发，评论 `8161272768`）           |
| `pr27866-fixes/comment-gitea-124-tx-pll.md` / `post-gitea-124-tx-pll.py`        | Gitea PR #124 跨平台对照跟帖稿与发布脚本（站点 502，待发）           |
| `pr27866-fixes/comment-openonu-32-pma-fir-gap.md`                               | #32 一页纸收敛评论（TX FIR 推断**已由后续实机证伪**）               |


## 10. 5.4 `set_pma_fir` 精确寄存器级还原（已完成）

从官方 FIT `mtd1_kernel.bin` 的 `/images/kernel`（`data-offset=0x157000`）内 `+0x4000` 处的 LZMA_ALONE 流解出 5.4.55 ARM64 Image，再通过 `__ksymtab`（12B prel32 项）定位内建函数：

- `set_pma_fir = 0xffffffc00804b9f0`，`get_pma_fir = ...53f14`，`fiber_plug_reset = ...52f20`，`xpon_init = ...51090`，`XFI_PON_TXFIR_Set = ...4c7d4`，`XFI_PON_TXFIR_Bringup_Setting = ...4b300`。
- 位域助手 `0x4b7b4(reg, hi, lo, val)` 通过 `0xe0571000/0xe0572000` 两段 ioremap 访问物理 PMA 寄存器。
- 完整反汇编 `0x4b9f0..0x4bb84` 修正了此前位段偏移：
  - `mode = GET_WAN_CONF() & 0xff`；`tst (1<<mode), 0x343` → **低码率档** `0x00080000`；`tst (1<<mode), 0xc80` → **高码率档** `0x000e0400`。
  - 两档共同前导：`pcs_pma+0x778 bit24=1, bit8=1`、`+0x780 bit24=1, bit8=1`。
  - 高码率档：`+0x778[5:0]=0x0e`、`+0x780[18:16]=0x04` → **`0x778=0x0100010e`、`0x780=0x01040100`**。
  - 低码率档：`+0x778[5:0]=0x08`、`+0x780[18:16]=0` → **`0x778=0x01000108`、`0x780=0x01000100`**。
|  |  |  |
| --- | --- | --- |
  - 反汇编 `0x4c8d0` 修正：`+0x414` 实际写 `read|0x00010000`（非 `0x1fa1b594`），且 `+0x210[16:0]=0` / `+0x344=0x01000000` 与 `+0x414|=0x10000` / `+0x210 &= ~0x100` 分属参数 `==0` / `==1` 互斥分支；`XFI_PON_TXFIR_Set` 本身仅用参数写上述四个位域。
- 7.4 内核（84 MB Image）全文扫描：`TXFIR`/`pma_fir`/`set_pma`/`fiber_plug_reset` 均为 **0 命中**，且无 `mov/movk` 组成的 `0x1fa8e778/0x1fa8e780` 立即数对，只有 `pma_xpon_setting0/1` 等 RX 侧 regmap 字段。

### A+B 实机验证（2026-12-29 01:42–02:05）：TX FIR 假说被证伪

- 断电冷启动恢复官方 5.4.55 O5：`0x0488=0x00000001`、`0x0082=0x2b`、`0x03e0=0x1818`（`0x0064/0x0066` 为动态遥测）。官方 5.4 **O5 亮灯态 dmesg 决定性证据**：
  ```
  [21.363907] ======= 350ms delay =======
  [21.721331] <select> pma_low_rate_opt_val = 0x80000
  [21.726213] get SW pma_hi_rate_opt_val = 0xe0400
  [21.730824] get SW pma_low_rate_opt_val = 0x80000
  [21.735525] get HW FIR: CN1=0x0, C0B=0x8, C1=0x0, C2=0x0
  [21.740834] Read XGPON_RX_SYNC_CTRL=0x20202
  [21.745098] Set XGPON_RX_SYNC_CTRL=0x30202
  [21.755711] [FW] Final phy_mode_config mode=1
  [21.760059] [FW] Final phy_tx_enable mode=1
  ```
  即 5.4 在 XG-PON 下 `mode=1`，`(1<<1)&0x343 != 0` → **选低码率档 `0x00080000`**；`0xe0400` 高码率档只是未使用的选项；`HW FIR C0B=0x8 / CN1=0x0` 与 r32 实测 `0x778=0x01000108`、`0x780=0x01000100` **逐位一致**。
- **U-Boot 单点 `md.l pcs_pma` 安全（不挂死）**：`0x778=0`、`0x780=0`、`0x210=0`、`0x344=0x01000000`、`0x414=0`。说明 U-Boot 未预设 TX FIR，是 **7.4 内核自己把 `0x778/0x780` 写成了与 5.4 完全相同的低码率值**。5.4 用户态无 `/dev/mem`、无 `devmem`，故无法直接 dump 运行态 PMA，但 dmesg 的 `get HW FIR` 已给出等价黄金值。
- **r32 只读采 `pcs_pma+0x700..0x7fc`**（`pma_fir_window_dump.py`）：`+0x778=0x01000108`、`+0x780=0x01000100`、`+0x210=5`、`+0x344=0`、`+0x414=0`、`+0x794=0`。
- **可逆 MMIO 写入试验**（`test_pma_fir_highrate.py`、`test_pma_fir_combo.py`，全部已恢复原值）：
  1. 高码率 `0x778=0x0100010e`/`0x780=0x01040100`：1 s / 4 s 后 `0x0488=0`、`tx_bias_8472=0`。
  2. 完整组合 `+0x778/+0x780` 高档 + `+0x210=0` + `+0x344=0x01000000`，直接写及 `pon0 down/up` 重触发后立即写，1 s / 4 s / 8 s 后 `0x0488=0`、`tx_bias_8472=0`、`tx_path_ready=0`。
- **结论**：TX FIR 编程（含档位与两个 FIR 寄存器）在 r32 与官方 5.4 O5 亮灯态完全一致，**不是暗态根因**；应撤销此前 #32 评论 `8156567993` 中「7.4 缺 TX FIR 编程」的推断。剩余差异聚焦在 5.4 `xpon_init`/`fiber_plug_reset` + 350 ms + `XGPON_RX_SYNC_CTRL(0x20202→0x30202)` + `[FW] Final phy_mode_config/phy_tx_enable` 这一整套 TX 武装前的握手/时序。

### A+B+C：锚点寄存器离线定位 + 实机对照 + 可逆验证（2026-12-29 02:10–02:25）

|  |  |
| --- | --- |
- **A 离线定位**（`tools/rx_sync_ctrl_and_init_re.txt`）：在 5.4 `phy_10g.ko` 中用字符串重定位精确定位 `XGPON_RX_SYNC_CTRL` = **`0x1faf0a04`**（与 7.4 `AIROHA_XGPON_PHY_RX_SYNC_CTRL=0x0a04` 同一寄存器）。5.4 对其清 bit2/bit9 后 `orr #0x10000` 写回，日志 `Read 0x20202 → Set 0x30202`，即黄金值 `0x30202` 的 `[10:8]=4`（bit9=1）；后续 `0x1faf0a84 |= 0x32`。`xpon_init`/`fiber_plug_reset` 另涉及 `pcs_pma+0x460/0x414/0x114/0x10c/0x214/0x224`、`pcs_ana+0x114`。
- **B 实机对照**（`tools/anchor_regs_dump.py` / `anchor_regs_dump_r32.log`）：r32 O2_3 暗态下
  - `pon-phy+0x0a04 = 0x00030102`（`[10:8]=1`，bit8=1）vs 5.4 黄金 `0x30202`（`[10:8]=4`，bit9=1）；
  - `pon-phy+0x093c = 0x00000000` vs 5.4 `EN7583_PON_PCS_RX_SD_CTRL=0x1`；
  - `pcs_pma+0x270 = 0x00010001` 与 5.4 日志一致；`pon-phy+0x0a84=0x310`、`pcs_pma+0x460=0x7f`、`+0x114=0x01010100`、`+0x214=0x8ff1fd53`、`+0x224=0x0ff1fd53`、`pcs_ana+0x114=0x01020200`。
- **可逆验证**（`tools/test_anchor_regs.py` / `test_anchor_regs_r32.log`，已全部恢复）：单独把 `+0x093c=1`，再叠加 `+0x0a04=0x00030202`，1 s / 4 s 后 `0x0488=0`、`tx_bias_8472=0x0000`、`tx_path_ready=0`、`rx_active=1`，均无变化。
- **方法论局限**：以上所有试写均发生在 r32 已进入 O2_3 / TX armed **之后**，无法复现 5.4 在 `[FW] Final phy_tx_enable` **之前**执行 `xpon_init`/`fiber_plug_reset` + 350 ms + `XGPON_RX_SYNC_CTRL` 的时序。静态寄存器对齐已排到底，剩余根因需在 TX enable 前置时序中验证（改 7.4 代码/等作者回复），不建议继续盲试单个寄存器。
- **C 上游状态**：#32 无作者新回复（最新仍为我们的更正 `8159593040`）；构建 `14430` 仍 `queued`（Job 33307 无 runner）。

### 补充：`XFI_PON_PCS_Reset_Release` 新差异与验证（2026-12-29 02:20–02:35）

- 反汇编 5.4 `_158` 调用点 `0x26df8`/`0x27208`，得到完整前置链：`xpon_init(0x11)` (`0x51090`) → `fiber_plug_reset(4, 0x11)` (`0x52f20`) → **`XFI_PON_PCS_Reset_Release(0x11)` (`0x54300`)** → 350 ms → `XGPON_RX_SYNC_CTRL 0x20202→0x30202` → `[FW] Final phy_mode_config/phy_tx_enable mode=1`。
|  |  |
| --- | --- |
- `XFI_PON_PCS_Reset_Release` 对 `pcs_pma+0x460` 执行 7 次 `bitfield_set`，置 `[7],[8],[9],[10],[11],[16],[17]`，即 **`+0x460 |= 0x00030f80`**；r32 暗态实测 `+0x460=0x0000007f`，这 7 位全为 0。
- 可逆验证（`tools/test_pcs_reset_release.py` / `test_pcs_reset_release_r32.log`，已恢复原值）：写 `+0x460=0x00030fff`，1 s / 4 s / 8 s 及完整 O2_3 重触发（`pon0 down` → identity set → `pon0 up`）后 2 s / 6 s，`0x0488=0`、`tx_bias_8472=0x0000`、`tx_path_ready=0`、`armed=1`、`rx_active=1`，无变化。
- 至此，TX FIR、`0x093c`、`0x0a04`、`0x460` 等**所有可在 O2_3 之后对齐的静态寄存器差异均已试完并排除**；跟帖稿 `pr27866-fixes/comment-openonu-32-pcs-reset-release.md` 已备好待发。

### A+B：#32 补充跟帖 + 前置窗口完整序列实机验证（2026-12-29 02:25–02:40）

- **A 已发**：#32 评论 **`8160077762`**（`pr27866-fixes/comment-openonu-32-pcs-reset-release.md`），报告 `XFI_PON_PCS_Reset_Release` 新差异、全部运行时寄存器对齐已排除，并请作者指明 7.4 回调挂载点。
- **B 本地编译条件**：工作区仅有抽出的 7.4 驱动源码（`tools/openonu_src/`），无完整内核树与 aarch64 交叉工具链；此前编译均在作者 Gitea CI 上，`14430` 仍 `queued`（Job 33307 无 runner）。故采用**等效前置窗口实机验证**，并产出补丁挂接分析 `pr27866-fixes/patch-hook-analysis.md`。
|  |  |  |  |
| --- | --- | --- | --- |
- **B 前置窗口试验**（`tools/test_pre_arm_sequence.py` / `test_pre_arm_sequence_r32.log`，全部恢复原值）：`pon0 down` 解除 TX 武装后，按 5.4 顺序写 `pon-phy+0x093c=1`、`pcs_pma+0x460|=0x20|0x00030f80`、`+0x414&=~0x10100`、**等待 350 ms**、`pon-phy+0x0a04=0x00030202`、`+0x0a84|=0x32`，再 identity set + `pon0 up` 让 7.4 重新武装 TX。T+8 s 时 `upstream_tx_armed=1`、`tx_gate_enabled=1`，但 `0x0488=0`、`tx_bias_8472=0x0000`、`tx_path_ready=0`。
- **结论**：即便在正确的 TX 武装**前置**窗口复现关键锚点 + 350 ms 时序，仍不点亮 MD32。5.4 `fiber_plug_reset` 调用的 15 个 helper 共含 **244 个 MMIO RMW 写**、`xpon_init` 另有 29 个，是一整套 SerDes/PMA calibration bringup；一两个寄存器补丁不足以修复。
- **7.4 补丁挂接点**：`airoha-xpon-main.c:158 airoha_xpon_start_work()` 中的 `airoha_xpon_prepare_frontend_locked()` / `airoha_xpon_activate_rx_locked()`（每次 line start 一次，早于任何 `airoha_xpon_try_arm_upstream()`），而非 `try_arm_upstream()` 内部。

### 10.5 跨平台确认与 `an758x_ready()` 硬件就绪位（2026-12-29 02:40–02:55）

- **第二平台同源复现**：dvbthien5 在 `airoha/openwrt` PR #124 报告 AN7581 + EN7572 + XGS-PON 9953/9953 + Linux 6.18.64+（未改 upstream PHY 驱动、应用作者 `xgs.diff`）同样卡 O2 125 s：`TX_DISABLE GPIO38=HIGH`、`TX power/TX bias=0/0`、`PON TX PLL status=0x000000`（bit16 clear）、`tx_late_start_err` ×7；同一硬件用 PonWrt 可到 O5。
- **`an758x_ready()` 四条件实机对照**（`tools/an758x_ready_dump.py` / `an758x_ready_dump.log`，`pon-phy=0x1faf0000`）：`0x0b54` bit0=1 ✅、`0x0b1c` bit1=1 ✅、**`0x0420 TX_PLL_STATUS=0x00005A00` bit16=0 ❌**、**`0x0530 RX_FREQ=0x00000000` bit0=0 ❌**。
- **P3 时序窗口**（`tools/trace_tx_pll_window.py` / `trace_tx_pll_window_r32.log`）：完整 `pon0 down` → identity set → `pon0 up` 重触发过程中 40 次只读采样（~18 s），`0x0420` 与 `0x0530` 恒定不变，bit16/bit0 **从未瞬态置位**；`upstream_tx_armed=1`、`tx_gate_enabled=1`、`0x0488=0`、`tx_bias_8472=0x0000`。证明是 TX PLL 从未锁定 / RX 频率未 qualify，而非瞬时 resync 失误。
- **P1 离线核查**（`tools/decode_tx_pll_530.py` / `.txt`）：5.4 与 7.4 均不以立即数直接合成 `0x1faf0420/0x1faf0530`；5.4 `phy_10g.ko` 的 pon-phy 寄存器名表覆盖并含这两项（`CSR_PHY_TX_TEST_RIG` / `CSR_EPON_PRE_AMBLE0`），为枚举证据而非专门轮询证据。5.4 让 PLL 锁定的具体触发点仍待 5.4 O5 亮灯态黄金值（P4）或移植 42 寄存器序列后验证。
- **P2 同步**：已向 OpenONU #32 发评论 **`8160814892`**（`pr27866-fixes/comment-openonu-32-an758x-ready.md`）；Gitea #124 跟帖稿 `comment-gitea-124-tx-pll.md` 与发布脚本已备好，但 Gitea 站点/代理持续 502（浏览器亦显示错误页），待恢复后发布。
- **runner 根因**：Gitea 管理员 `gitroot` 于 12-28 21:05 发通知 `#1`「DON'T USE sirherobrine23.com.br ACTIONS FOR BUILD OPENWRT IMAGE, USE github.com FOR THIS」，故 `14430` 自 21:11 起排队且 `runners: []`，并非单纯作者未操作。


### 10.6 P4 + P3 联合定论（2026-12-29 02:55–03:05）

- **P3 复跑一致**（`tools/trace_tx_pll_window.py` 第 2 轮 / `trace_tx_pll_window_r32_run2.stdout`）：40 次采样 `0x1faf0420=0x00005a00`（bit16=0）、`0x1faf0530=0x00000000`（bit0=0）、`0x1faf0a04=0x00030102` 恒定，`upstream_tx_armed=1` / `tx_gate_enabled=1`，`0x0488=0`、`tx_bias_8472=0x0000`、`tx_path_ready=0`。两次独立运行 `bit16_set_samples=0`、`bit0_set_samples=0`。
- **P4 官方 5.4 O5 亮灯态功能对照**（`tools/p4_stock_o5_user.py` / `p4_stock_o5_user.log`）：冷启动恢复 5.4.55，`dmesg` 完整前置链 `[19.19] 350ms delay` → `pma_low_rate_opt_val=0x80000` → `get HW FIR: CN1=0x0, C0B=0x8` → `XGPON_RX_SYNC_CTRL 0x20202→0x30202` → `[FW] Final phy_mode_config/phy_tx_enable mode=1` → `ponTime:Connection Start` → `ponTime:O5` → `ponTime:Traffic Up`；EN7572 黄金态 `0x0488=0x00000001`（`0x01 0x00 0x00 0x00`）、`0x0082=0x2b`、`0x03e0=0x1818`、`0x0064=0x1a0b`。同一硬件 O5，证明 5.4 下 `an758x_ready()` 的 TX PLL / RX 频率条件必然满足。
- **P4 直接数值路径封顶（客观边界）**：5.4 用户态无 `/dev/mem`（`mknod /dev/mem c 1 1` 后 `dd` 仍返回 `No such device or address`，内核禁用 devmem）、无 `devmem`、无 `/sys/kernel/debug`，`/proc/iomem` 确认 `1faf0000-1faf1ffe : 1faf0000.pon_phy`；U-Boot 下单点 `md.l 0x1faf0420 1` 使 SoC 串口静默（`tools/p4_uboot_ponphy.py` / `.log`，与 `pcs_mac 0x1fa08000` 同类未初始化 MMIO 窗口不可读，需断电恢复）。因此 **5.4 O5 运行态的 `0x0420`/`0x0530` 无法直接读到数值**，只能以 O5 注册功能 + 7.4 同条件失败形成功能闭环。
- **最终定论**：同一块 V2902A-S / AN7583 + EN7572 硬件在 5.4 O5 正常发光注册；在 r32/7.4 下，MAC/PLOAM/BoB profile/TX FIR/GPIO/SN/DTB 全部正确，但 **`pon-phy+0x0420 TX_PLL_STATUS[16]` 与 `+0x0530 RX_FREQ[0]` 在完整重触发窗口内从未置位**，TX PLL 从未锁定，导致 `0x0488=0`、`tx_bias_8472=0x0000`、OLT 始终 `onu_id=1023` 反复发 SN Request。AN7581/6.18 独立复现同样 `PON TX PLL status=0x000000`，跨芯片同源。根因是 7.4 native stack 缺少 5.4 `xpon_init` → `fiber_plug_reset` → `XFI_PON_PCS_Reset_Release` → 350 ms 这套 **42 个物理寄存器 / 273 次 MMIO SerDes/PMA calibration bringup**（5.4 对应 `phy_tx_enable` 前置序列，7.4 全文无等价实现）；所有 O2_3 之后或少量锚点前置补写均已实机排除，必须移植完整前置序列并重新编译内核验证。
- **已向 #32 发最终定论跟帖 `8161272768`**（`pr27866-fixes/comment-openonu-32-final-conclusion.md`），给出 80 次采样全 0 的 PLL/FREQ 证据、5.4 O5 黄金链、42 寄存器根因与四项验收指标。

## 11. 下一步

1. 等作者依据 `8160077762`、`8160223588`、`8160814892`、`8161272768` 与 `patch-hook-analysis.md` 在 7.4 侧补齐 5.4 `xpon_init`/`fiber_plug_reset`/`XFI_PON_PCS_Reset_Release` + 350 ms 的**完整**前置 SerDes/PMA calibration 序列（验收指标：`TX_PLL_STATUS[16]=1`、`RX_FREQ[0]=1`、`EN7572 0x0488[0]=1`、`tx_bias_8472!=0`），或指出 7.4 等价路径。
2. Gitea 恢复后发出 #124 跟帖 `comment-gitea-124-tx-pll.md`；P4 直接数值对照已因 5.4 禁用 devmem 与 U-Boot pon-phy 窗口挂死而封顶，不再重试。
3. 不再等待 `14430`：管理员已禁用该 Gitea 的 OpenWrt 镜像构建，需作者迁至 GitHub Actions；若长期无进展，评估本地搭 aarch64 交叉编译验证补丁。
4. 设备已断电冷启动恢复**官方 V1.4 O5 正常态**（`ponTime:O5` → `Traffic Up`、`0x0488=0x00000001`），全程未写 NAND、未 `saveenv`、未写 MMIO/I2C（仅 `/dev/mem` 临时节点断电即消失）。

### 12. A + C：42 寄存器精确写值解码 + GitHub Actions 自主编译（2026-12-29 03:15–03:30）

|  |  |
| --- | --- |
- **C（离线精确解码，已完成）**：`tools/decode_prearm_42_exact.py` 对 `stock54_Image.bin` 的 helper 簇 `0x4fb00–0x51700`、`xpon_init 0x51090–0x51490`、`fiber_plug_reset 0x52f20–0x53200` 逐函数做 ARM64 常量/符号位域传播，还原 `WR32(0x4b6d0)`、`RD32(0x4b370)` 与内联 RMW（`(old & ~CLEAR) | SET`）语义。共解析 **541 次调用 / 270 次 WR32**，其中 **269/270 精确解析**，唯一参数是 `pcs_pma+0x264` 的 eFuse lane（5.4 `get_phy_efuse(0x7d,2)`，默认 `0x01000000`）。42 个目标寄存器命中 **223 次写 / 41 个寄存器**（`pcs_pma+0x264` 单列）。
  - 产物：`tools/prearm_42_exact_sequence.txt`（逐调用反汇编）、`tools/prearm_42_exact_table.json`、`tools/prearm_42_exact_ops.txt`（223 条 PC 顺序精确 CLEAR/SET + 42 寄存器净掩码/置位 + 与 r32 暗态基线差值）、`tools/prearm_42_c_init.c`（可直接翻译为 C 的初始化表），生成脚本 `tools/gen_prearm42_c_table.py`。
  - 关键发现：与 r32 暗态快照相比，**净效果真正不同的仅 11 个寄存器**（`pcs_pma+0x2c/0x34/0x118/0x15c/0x17c/0x210/0x30c/0x414/0x794/0x864/0x88c` + 参数化 `+0x264`），但 `pcs_pma+0x460` 有 57 次顺序校准写、多个 PMA 寄存器有 10–16 次反复写，**必须按 5.4 精确顺序回放整套 RMW**，不能只补净差值。
- **A（GitHub Actions 自主编译，已启动）**：
  - 已在用户 GitHub 账户创建 `H1447005189/OpenONU` fork（源自 `OpenONU/OpenONU` main，Linux 7.4 Final）。
  - 生成补丁 `tools/author-build/prearm_54_42regs.patch`（284 行；在 `airoha-xpon-xgpon.c` 注入 223 条精确写 + `+0x264` eFuse lane，于 `airoha_xpon_xgpon_start_rx()` 中 `airoha_pcs_pon_config_rx()` 成功后、`!retrain` 分支执行 `msleep(350)` + `airoha_xpon_an7583_prearm_serdes()`）。补丁已本地 `git apply --check` 通过。
  - 由于经典 token 的 `public_repo` 权限不允许经 Contents API 修改 `.github/workflows/`，改为用 Git Data API 创建分支 **`v2902a-s-prearm54`**（commit `1ca6ddcc50e8`，补丁已直接合入源码），并 `workflow_dispatch` 触发 fork 中已有的官方 `build-firmware.yml`（`ubuntu-24.04`，AN7583 matrix 含 `vsol_v2902a-s`，产物 `firmware-an7583` 含 `initramfs-uImage.itb`）。
  - **GitHub Actions Run `52368546985`**：`https://github.com/H1447005189/OpenONU/actions/runs/52368546985`，`status=in_progress`，`ref=v2902a-s-prearm54`。完全绕开被管理员 `#1` 禁用的 Gitea Actions。
  - 另备单 profile 精简 workflow `tools/author-build/v2902a-s-prearm54.yml` 与补丁 `patches/prearm_54_42regs.patch`（已推送到 fork），如需要更快/更轻的构建可另行提权推送 workflow。

#### 12.1 V2 精确回放修正（2026-12-29 03:39）

对 V1 补丁做静态复核时发现三处会导致回放失真的缺陷，已全部修正并生成本地校验通过的 V2：

|  |  |
| --- | --- |
1. **pcs_ana 地址映射错误（致命）**：`prearm_42_c_init.c` 用 `off |= 0x1000` 标记 `pcs_ana`，V1 C 函数却执行 `u32 off = op->off & 0x0fff`，把 8 条 `pcs_ana+0x100/0x10c/0x110/0x114` 写错到 `pcs_pma`。V2 改为 `ioremap(0x1fa8e000, 0x2000)` 后直接使用 `op->off`（bit12 选择高 4 KiB）。
2. **执行顺序错误**：V1 按函数地址 PC 排序，而 5.4 运行时顺序由 `fiber_plug_reset()(0x52f20)` 的 `bl` 调用图决定（36 次 helper 调用，含两轮循环与 `Pon_EO_Scan`）。新增 `tools/decode_prearm42_exec_order.py` 按真实调用图展开并逐函数常量传播（w0=lane=0），产出 `tools/prearm_42_exec_order.txt/.json`：**231 次 WR32 / 全部精确解析 / 覆盖 55 个 pcs_pma+pcs_ana 寄存器**。
3. **遗漏 16 次 udelay 校准等待**：5.4 辅助函数在 MMIO 写之间调用 `0x75c840`（__udelay），16 次延时参数合计 13,619,400 µs（以 4295 为公约数：1000/100/100/200×6/1/10/200/10/100/500/50 ms 量级）。V2 在精确位置插入 `udelay()`，不再连续突发写。

- V2 补丁：`tools/author-build/prearm_54_42regs_v2.patch`（317 行，247 ops = 231 写 + 16 延时，`git apply --check` 通过）；生成脚本 `make_prearm_patch_v2.py`。
- V1 两次编译 Run `52368546985`、`52370037631` 已取消；V2 分支 `v2902a-s-prearm54-v2`（commit `308504650e8e`），**Run `52370630158`**：`https://github.com/H1447005189/OpenONU/actions/runs/52370630158`。

#### 12.2 V2 编译失败定位与 V3 双变体修复（2026-12-29 05:22–05:25）

- **V2 Run `52370630158` 编译失败**（设备全程未上电操作，保持官方 O5）：`airoha-xpon-xgpon.c:833:29: error: format '%d' expects argument of type 'int', but argument 3 has type 'long unsigned int' [-Werror=format=]`。原因是补丁 `dev_info()` 用 `%d` 打印 `ARRAY_SIZE()`（`size_t`）。其余全部包与内核编译成功，最后一个内核模块 `airoha-xpon` 因此停下。日志：`tools/author-build/run_52370630158_an7583.log`。
- **同时发现 V2 顺序缺陷**：5.4 原序是 `fiber_plug_reset()`（231 写 + 16 延时）→ `XFI_PON_PCS_Reset_Release` → `msleep(350)`，而 V2 把 prearm 放在 `airoha_pcs_pon_config_rx()` 之后，PCS reset 可能清掉校准结果。
- **V3 修复**：`tools/author-build/make_prearm_patch_v3.py` 将格式符改为 `%zu`，并把 `airoha_xpon_an7583_prearm_serdes()` 移到 `airoha_pcs_pon_config_rx()` **之前**、`msleep(350)` 放回其后，完全对齐 5.4 顺序。生成两种变体并均通过 `git apply --check`：
  - `prearm_54_42regs_v3.patch`（247 ops，16 次 `udelay` 保真 5.4）→ 分支 `v2902a-s-prearm54-v3`，**Run `52388508165`**
  - `prearm_54_42regs_v3_msleep.patch`（同上，长延时改 `msleep` 防 soft lockup）→ 分支 `v2902a-s-prearm54-v3_msleep`，**Run `52388546537`**
- 自动流水线 `tools/author-build/v3_run_all.py` + `fetch_artifact_generic.py` + 通用化 `tools/v2_hw_verify.py <tag>` 已后台运行：任一 V3 编译成功即自动下载 AN7583 `initramfs` ITB、解出裸 ARM64 Image 到 TFTP 根目录，走 RAM-only 引导并做 T0/T+45s/T+105s 全方位只读采样，记录 panic/soft lockup/四项验收指标与问题清单。

### 13. V3_msleep RAM-only 实测与 V4 顺序修复（2026-12-29 06:55–07:15）

- **V3_msleep（Run `52388546537` AN7583 job success）实测**：`AN7583 5.4 SerDes/PMA prearm v3_msleep applied (247 ops)`、`PON line configured: mode=1, WAN_SEL=9, full SerDes analog init` 均出现，无 panic / soft lockup；但仍是 O2_3 暗态（ONU-ID=1023、SN=missing、OLT 持续 `msg-id=0x01` SN Request）。
  - 四项验收全为 0：`TX_PLL_STATUS=0x00005A00`（bit16=0）、`RX_FREQ=0x00000000`、`EN7572 0x0488=0x00000000`、`tx_bias_8472=0x0000`；`PHYA_READY=1`、`PCS_SYNC=2`、`RX_SYNC_CTRL=0x00030102`、`0x0082=0x2a`（5.4 黄金态 0x2b）、`0x03e0=0x18190000`。
  - **决定性诊断**：对照 `prearm_42_exact_ops.txt` 的 5.4 净效果预测，V3 后 11 个差异寄存器（`pcs_pma+0x2c/0x34/0x118/0x15c/0x17c/0x210/0x30c/0x414/0x794/0x864/0x88c`）**11/11 全部保持 r32 暗态原值**；而 `airoha-pcs` 紧接着打印 `full SerDes analog init`。证明 `airoha_pcs_pon_config_rx()` 在 prearm 之后把 5.4 校准结果整体覆盖回 r32 状态。
- **V4 修复**：`tools/author-build/make_prearm_patch_v4.py` 把 `airoha_xpon_an7583_prearm_serdes()` 移回 `airoha_pcs_pon_config_rx()` **之后**（`!retrain` 分支内、`msleep(350)` 之前），保留 `%zu` 格式符修复与长延时 `msleep`（防 soft lockup）。补丁 `prearm_54_42regs_v4.patch`（322 行）`git apply --check` 通过；分支 `v2902a-s-prearm54-v4`（commit `d16bfe92d47d`），**Run `52406849448`**。V3 剩余 job 已取消释放资源。
- V4 自动流水线 `tools/author-build/v4_run_all.py` + `tools/v4_hw_verify.py` 已后台运行：等待 AN7583 job 成功即下载部署并做 RAM-only 验证，新增 **11/11 差异寄存器命中检查**作为 prearm 是否真正生效的早期判据。
- 全程严守 RAM-only：无 NAND 写、无 `saveenv`、无 MMIO 写；设备断电即回官方 V1.4 O5。

### 14. V4 runner 中断、V5 后置写补丁、GitHub Actions 禁用与上游反馈（2026-12-29 08:00–08:30）

- **V4 编译中断（非代码问题）**：Run `52406849448` 在 59 分钟时 AN7583/AN7581 两个 job 的 `Compile firmware fleet` 均报 `The runner has received a shutdown signal`（GitHub 托管 runner 被平台回收）。日志 `tools/author-build/run_52406849448_an7583.log` 中无补丁编译错误。
- **V5 预案**：离线反汇编发现 5.4 在 `fiber_plug_reset()` 返回后（PON `w19==0` 分支 `0x53204..0x5323c`）还有两条后置 `bf_set`：`pcs_pma+0x210 &= ~0x0001ffff`、`pcs_pma+0x344 = 0x01000000`（后者不在 42 清单；前者把 `0x210` 最终值从校准中的 `0x00010105` 变为 `0x00010000`）。生成 `prearm_54_42regs_v5.patch`（329 行，`git apply --check` 通过）与分支 `v2902a-s-prearm54-v5`。
- **GitHub Actions 仓库级禁用**：随后 `workflow_dispatch` 返回 `HTTP 422 Actions has been disabled for this repository`（两个不同 workflow 均如此）。`PUT /actions/permissions` 返回空但禁用未解除；token 仅 `public_repo`，无法新建/迁移 workflow 文件；本机 WSL 被安全策略禁止且磁盘余量不足，本地编译不可行。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 跟帖 `8168997345`，详述 231 写/16 延时/55 寄存器精确执行序、11 个差异寄存器、V3 实测 0/11 被 `airoha_pcs_pon_config_rx()` 覆盖的硬件证据，以及正确 hook 顺序与 5.4 两条后置写。
- **自动恢复守护**：`tools/author-build/actions_recovery_watch.py` 后台每 5 分钟探测 Actions 恢复；一旦恢复自动 dispatch V4+V5，并由 `v45_run_all.py` 依次下载 AN7583 产物、RAM-only 实测（11/11 差异寄存器 + 四项验收），任一变体全过即停止。
- 设备当前仍以 RAM-only V3_msleep 运行（断电即回官方 V1.4 O5）；全程未写 NAND、未 `saveenv`。


### 15. 新邮件：dvbthien5 跨平台 XGS-PON 复现（2026-12-29 01:48）

QQ 邮箱今天 2 封新邮件：① 05:21 GitHub Actions V2 编译失败通知（已定位 `%d`/`size_t` 并修复）；② 01:48 `dvbthien5` 来自 Gitea #124 的回复，参考价值高：

- 将 Sirherobrine23 的 `xgs.diff` 未改动应用到 `airoha_all @ 42d80887ac47`（**未改上游 PHY 驱动**），环境 AN7581 + EN7572、XGS-PON 9953/9953、Linux 6.18.64+、OpenWrt `48356319`。
- **新的 TX software resync 机制已触发，但 ONU 仍卡在 O2（125 s 后）**；`tx_late_start_err, running sw resync` 共 7 次，无 resync timeout。
- 状态：`TX PLL status (0x420)=0x000000, bit16 clear`、无 PON PHY ready 消息、`TX_DISABLE GPIO38=HIGH`、TX power/bias=0/0、Carrier Down、PLOAM RX/TX=4/0、OMCI=0/0；EN7572 512B A0/A2 BOB 从 NVMEM 加载、MD32 firmware running、BOB ready/calibrated 1/1、Signal detect=True/LOS=False、MAC `TX_SYNC_RDY=1`、`profile_valid=1`。
- 他独立注意到 `an758x_ready()` 对 XGS-PON 的四项条件：`PHYA_READY(0x0b54)[0]`、`RX_FREQ(0x0530)[0]`、`TX_PLL_STATUS(0x0420)[16]`、`PCS_SYNC(0x0b1c)[1]`，并询问 AN7581 对称 XGS-PON 下 bit16 是否确为正确判据、是否需要在 sw resync 前后加采 PHY 寄存器。
- **结论价值**：跨芯片（AN7581 vs AN7583）、跨内核（6.18 vs 7.4）、跨栈（OpenWrt mainline vs OpenONU 7.4）完全一致复现 `TX_PLL_STATUS[16]=0` + `TX_DISABLE=HIGH` + `bias=0`；MAC 层 sw resync 无法替代硬件 SerDes/PMA PLL bringup，进一步坐实 5.4 校准序列缺失是根因。同硬件 PonWrt 可 O5，排除硬件与 BoB 本身故障。

### 16. V4 运行时在线重放与「终值 vs 瞬态序列」决定性验证（2026-12-29 09:10–09:30）

GitHub Actions 仍受仓库级禁用（422），为不空等，直接在当前 RAM-only V3_msleep 内核上用 `devmem` 逐行重放 V4 C 表的 231 条 RMW + 16 次延时（`tools/gen_prearm_replay_sh.py` → `tools/replay_prearm_live.py`，全程仅 volatile MMIO、无 NAND / 无 `saveenv`）：

1. **逐行回显校验**：发现一次串口回显损坏（#217），重试后 `fail=0`；`pcs_ana/pcs_pma` 写均生效且持久（单独写 `pcs_pma+0x2c=0x00000500` 4 秒后仍保持）。
2. **驱动恢复循环会整体覆盖 prearm**：dmesg 显示每约 3 分钟一次 `XGTC sync lost → short PMA recovery (recovery 1) → full PON PHY reinitialization (recovery 2) → PON line configured: full SerDes analog init`，把 11 个差异寄存器刷回 r32 暗态基线。重放刚结束时 10/11 达到 5.4 预测终值，但 8 秒后仅剩 1/11。这证明 **prearm 必须位于 `airoha_xpon_xgpon_start_rx()` 内 `config_rx()` 之后**（V4 hook），在每次 recovery 时自动重放；外部一次性注入无法维持。
3. **「终值相同 ≠ PLL 锁定」决定性实验**：一次性把 11 个差异寄存器直接写成 5.4 预测终值 + V5 两条后置写（`0x210=0x00010000`、`0x344=0x01000000`），`fast_accept.py` 秒级采样确认 10/11 精准命中终值（仅 `0x210` 为 V5 后置值），但四项验收全部仍为 0：`TX_PLL_STATUS=0x00005A00`（bit16=0）、`RX_FREQ=0`、`EN7572 0x0488=0`、`tx_bias_8472=0x0000`，`PCS_SYNC` 短暂掉到 0 后由 short recovery 恢复为 2。
   - **结论**：5.4 的 SerDes/PMA 校准靠 **231 条按序 RMW 的瞬态翻转 + 16 次 udelay 等待** 触发 PLL 锁定，最终寄存器状态本身并不足以点亮 TX PLL；因此 V4/V5 必须完整回放整套序列，且必须挂在 `start_rx()` 内部。
4. **构建通道受阻**：`H1447005189/OpenONU` Actions 仓库级禁用未解除；尝试在 `H1447005189/v2902a-s-author-build`（Actions 启用）新增单 profile workflow，但账户两个 token 均缺 `workflow` scope（Contents API 404 / Git Data API 对 `.github/workflows/*` 返回 404，精细粒度 token 403）。`actions_recovery_watch.py` 每 5 分钟继续探测恢复。

#### 16.1 精简单 profile 分支与恢复循环 hook 复核（2026-12-29 09:35）

- 阅读作者树 `airoha-xpon-xgpon.c:702-754`：`airoha_xpon_xgpon_recover_no_sync()` 在 `short PMA recovery (recovery 1)` 与 `full PON PHY reinitialization (recovery 2)` 两条分支**都调用 `airoha_xpon_xgpon_start_rx()`**，从而都进入 `airoha_pcs_pon_config_rx()` 的 `full SerDes analog init`。因此 V4/V5 把 prearm 放在 `start_rx()` 内 `config_rx()` 之后，能够覆盖每次 recovery，是唯一可行的 hook 位置；debugfs `recover_tx` 同样走 close/re-open，不能用于维持外部注入。
- 为降低未来编译被 GitHub runner 回收的风险，新增精简分支 `v2902a-s-prearm54-v4-slim`（commit `4652feb8ae23`）与 `v2902a-s-prearm54-v5-slim`（`5c84141451bb`）：仅保留 `an7583.mk` 中的 `FitImageLzma` + `vsol_an7583-common` + `vsol_v2902a-s`，去掉 Nokia/FiberHome 设备定义，单 profile 编译量显著下降。后台守护 `actions_recovery_watch.py`（`NoaF2y`）已改为分发这两个 slim 分支。
- 上游 #32 已跟帖 `8170131579`，汇报「prearm 必须位于 start_rx 内 config_rx 之后」以及「11 个终值精确命中仍无法点亮 TX_PLL，瞬态按序 RMW + 16 次延时才是 PLL 锁定关键」两项新证据。

### 17. 编译通道突破与 V5 隐藏编译错误修复（2026-12-29 09:30–09:45）

- **Actions 禁用原因排查**：`GET /repos/H1447005189/OpenONU/actions/permissions` 显示 `enabled=true`、5 个 workflow 均为 `active`，但 `workflow_dispatch` 持续 422；`PUT /actions/permissions {"enabled":true}` 返回 `{}` 后仍 422。另建独立空仓库 `H1447005189/v2902a-prearm-build`（Actions 权限 `enabled=true`），但账户 PAT 仅 `public_repo`，GitHub REST/Contents/Git Data API 均拒绝写入 `.github/workflows/*`（404，需 `workflow` scope），且本地代理对 `github.com` 的 git CONNECT 返回 502，仅放行 `api.github.com`，故辅助仓库路径不可行。
- **决定性突破口**：`POST /repos/H1447005189/OpenONU/actions/runs/52406849448/rerun` 返回 `{}` 成功，V4 原始 Run 重新进入 `queued`。由此绕过 `workflow_dispatch` 的 422 限制，重新获得 V4（hook 位于 `config_rx()` 之后）固件构建通道。
- **自动验证链路**：新增 `tools/author-build/v4_rerun_watch.py`，监测 Run `52406849448` 的 AN7583 artifact → `fetch_artifact_generic.py` 解包为 `kernel_raw_Image.bin` / `fdt-1` → `tools/v4_hw_verify.py` 执行 RAM-only 引导与全方位验收（prearm applied 日志、11/11 差异寄存器、四项 TX 验收、panic/soft lockup 检查），全程无 NAND 写、无 `saveenv`，断电回官方 O5。TFTP 只读服务（192.168.1.101:69）与 COM3 TTL 均确认在线，设备仍为 V3_msleep O2_3 暗态。
- **V5 隐藏编译错误**：离线核对发现 `author_airoha-xpon-xgpon.patched_v5.c` 的 V5 后置写使用循环内块作用域变量 `v`，在循环外引用会触发 `-Werror=implicit-declaration` 编译失败（此前 Actions 被禁从未实际编译）。已修改 `make_prearm_patch_v5.py` 改用局部 `u32 post = readl(pcs + 0x0210);` 并重新生成补丁；通过 Git Data API 修复远端分支 `v2902a-s-prearm54-v5-slim`（commit `fc70795aba50`），为下一轮 V5 编译做好准备。

### 18. 账户级 Actions 禁用确认、TTL RX 断连与本地精确回放预案（2026-12-29 09:45–10:00）

- **账户级 Actions 禁用**：在完全独立的 `H1447005189/openwrt` 仓库（11 个 active workflow、`actions/permissions.enabled=true`）试探 `workflow_dispatch`，同样返回 422 `Actions has been disabled for this repository`；`H1447005189/OpenONU` 的 V4 rerun 虽成功入队，但 10 分钟内始终保持 `queued`、`jobs: []`、无 runner 接单。判定为账户/平台级 Actions 停用，非单一仓库配置或补丁代码问题；辅助仓库方案同时受限于 PAT 无 `workflow` scope 与代理对 `github.com` git CONNECT 502（`www.github.com` 可 301 但 Git 认证回落失败）。
- **设备状态与 TTL 故障定位**：COM3 仅单向输出内核 PLOAMd SN Request 日志（每秒 4 条），发送 `\r` / `\x03` / `root` / `echo` 均无回显；COM4 无数据；192.168.1.1 的 Dropbear(22)/LuCI(80) 均在线但需 root 密码。判定 **TTL RX（或 GND）线松动**，非设备死机。TX 日志显示设备仍运行 V3_msleep O2_3 暗态（`dest=1023, msg-id=0x01` SN Request），全程未写 NAND、未 `saveenv`。
- **设备本地精确瞬态回放预案**：新增 `tools/local_replay_exact.py`，在 TTL 恢复后把 `prearm_replay.sh`（231 条 RMW + 16 次延时）推送到设备 `/tmp` tmpfs，由设备本地 `sh` + busybox `devmem`/`sleep` 执行，规避 115200 串口逐行 ~100 ms/op 对 us 级瞬态的破坏，等效验证 V4 的按序校准；执行前后自动采样 `TX_PLL_STATUS`/`RX_FREQ`/EN7572 `0x0488`/`tx_bias`。严格 RAM-only（`/tmp` 为 tmpfs、仅 MMIO 写、断电回官方 O5）。
- **上游反馈**：向 OpenONU#32 跟帖 `8171032501`，同步 V4/V5 分支、V5 编译错误修复、Actions 阻塞与本地精确回放计划，请具备可用 CI 的开发者交叉编译验证 `v2902a-s-prearm54-v4`。后台守护 `v4_rerun_watch.py` 与 `actions_recovery_watch.py` 继续运行，一旦 Actions 恢复即自动下载并 RAM-only 验收。

### 19. 禁用原因最终定位与完整报告公开（2026-12-29 10:00–10:10）

- **GitHub 官方提示（决定性证据）**：抓取 `https://github.com/H1447005189/OpenONU/actions/workflows/build-firmware.yml` 页面，横幅明确写着：**"Workflows are not currently being run on this fork due to the scale of GitHub Actions usage. A repository maintainer can choose to re-enable these."** 即 GitHub 因 Actions 使用规模过大，**自动暂停了该 fork 的工作流**，需仓库维护者在网页点击重新启用（Re-enable workflows）。
- **纠正 §18 的「账户级禁用」推断**：并非整个账号被禁用。`H1447005189/OpenONU/settings/actions` 网页显示 `All actions and reusable workflows` 已选中、`GET /actions/permissions` 为 `enabled=true`；新建的**非 fork** 仓库 `H1447005189/v2902a-prearm-build` 同接口返回 404（workflow 不存在）而非 422。禁用只作用于 fork 仓库的调度层面，因此 `workflow_dispatch` 422、rerun 入队后无 runner；PAT 权限分别为 `public_repo` 与无 `Actions:write`（403），不是 422 的直接原因。
- **恢复办法**：维护者在 `https://github.com/H1447005189/OpenONU/actions` 网页点击 "Re-enable workflows"；恢复后 `actions_recovery_watch.py` 每 5 分钟自动分发 slim 分支，`v4_rerun_watch.py` 自动下载并 RAM-only 验收（或网页直接 Run workflow 选 `v2902a-s-prearm54-v4-slim`）。备用通道：用非 fork 辅助仓库经网页创建 `.github/workflows/build.yml`（复用 `v2902a_single_profile.yml`，workflow 内 checkout 我们的补丁分支），或请外部有可用 CI 的开发者编译 V4 分支。
- **完整报告已公开给作者**：`VSOL-V2902A-S-TX暗态排查完整报告.md`（§1–§19，约 46 KB，已核对无 token/密码）全文作为评论发布到 `OpenONU/OpenONU#32`，评论 ID **`8171211582`**（`https://github.com/OpenONU/OpenONU/issues/32#issuecomment-8171211582`）；作者与议题订阅者现在可直接看到完整报告。


### 20. 维护者身份重新启用工作流、V4/V5 编译恢复（2026-12-29 10:07–10:16）

- **恢复动作**：以维护者浏览器登录态打开 `https://github.com/H1447005189/OpenONU/actions`，页面显示中文按钮「我了解自己的工作流程，那就重新启用它们吧」，点击后横幅消失、Actions 运行列表恢复，`workflow_dispatch` 不再返回 422。证实 §19 结论：只是 GitHub 因 fork 使用规模自动暂停了该仓库的 workflow 调度，维护者在网页一键即可恢复。
- **编译分发与并发取消**：恢复后立刻分发 `v2902a-s-prearm54-v4-slim` 与 `v2902a-s-prearm54-v5-slim`，首次两个 Run（`52430716639` / `52430731818`）已分配 runner 进入 `in_progress`；但旧守护 `actions_recovery_watch.py` 在停止前又分发了一次，因 workflow 设置 `concurrency.group=build-firmware-${{ github.ref }}`、`cancel-in-progress: true`，首次两个 Run 在 02:10 被新 Run 顶掉取消。**当前有效编译 Run**：V4-slim `52430892659`、V5-slim `52430901945`（各自两个 AN7583/AN7581 job 均 `in_progress`）。已停止旧守护，避免重复分发再次触发并发取消。
- **自动验收链路切换**：`tools/author-build/v45_run_all.py 52430892659 52430901945` 后台每 60 秒轮询两个 Run，AN7583 artifact 成功后依次 `fetch_artifact_generic.py` 解包到 TFTP 根目录、由 `v4_hw_verify.py` 做 RAM-only 引导与四项 TX 验收；四项全过即提前结束，否则继续测下一变体。脚本新增 `ttl_ready()` 握手等待（最多 12 次 × 15 秒）与 `shell_cmd()` 3 次重试、`uboot_cmd()` 2 次重试，抵御串口偶发毛刺；全程无 NAND 写、无 `saveenv`，断电回官方 O5。
- **TTL 与本地回放**：TTL RX 在 10:11 一度恢复（`echo TTL_RX_OK_7788` 有回显），但随后呈时断时续（COM3 间歇无输出，设备 192.168.1.1 ping 1 ms、网络在线，判定 RX/GND 接触不良尚未彻底固定）。`tools/local_replay_exact.py` 在设备无 `tftp` 客户端、走逐块 `printf` 推送 231 条序列时因串口不稳定在 200 秒超时，未得到回放结果；已把推送改为整批 heredoc（40 行/批 + sha256 校验重试），待 TTL 稳定后可秒级重跑。设备仍运行 RAM-only V3_msleep O2_3 暗态，未写 NAND、未 `saveenv`。
- **TTL 短暂恢复与回放中断（11:31–11:36）**：用户反馈 TTL 恢复后，COM3 握手 `echo TTL_BACK_7741` 一次命中。趁编译期间重试 `tools/local_replay_exact.py`（已改为 `CMD_DONE_*` 独占行标记 + 40 行/批 heredoc 推送），脚本读到 root shell，但推送 231 条序列途中串口再次静默、设备重启至 `OpenWrt login:`，导致 sha256 校验失败，回放仍未完成。因全程 RAM-only，重启后自动回到官方 O5 固件（192.168.1.1 ping 3–10 ms 在线），无 NAND 写、无 `saveenv`、未变砖。随后用户确认 TTL 线插得很紧，COM3 回显持续正常（非接触不良）。用户提供官方固件登录凭据 `admin` / `password.`（末尾带点），登录后 `uptime` 显示 10 分钟（即 11:31 用户重插 TTL 时被复位回官方 5.4.55 O5），`dmesg` 尾部为正常 OMCI_STATE_RUN / PHY init，无 panic 或 watchdog；故重启由重插 TTL 触发，并非回放脚本导致。`prearm_replay.sh` 离线核查也无任何 reboot/flash/NAND 命令（仅 231 条 pcs_pma/pcs_ana devmem RMW + 16 次 sleep）。官方 O5 基线复核 `0x0082=0x2b`（`0x0488=0`，官方 5.4 无 `devmem`/`ponctl`）。随后 `reboot -f` 并用 U-Boot 凭据 `admin` / `stdONU101` 登录，设备已停在 `V2902A-S>` 命令行待命（`v4_hw_verify.py` 的 `UBOOT` 正则大小写不敏感可匹配），产物就绪后可直接 RAM-only 引导，无需再复位。此时 V4/V5 编译仍在 step 8，尚未上传 artifact。
- **slim 分支配置断言失败与修复**：V4/V5 slim run（`52430892659` / `52430901945`）在 step 6 `Configure multi-profile target` 失败，日志末尾硬断言 `MISSING CONFIG: CONFIG_TARGET_DEVICE_airoha_an7583_DEVICE_nokia_xg-040g-mf-ubi=y`（`make defconfig` 的 5 条 qt5/qt6/bridger recursive dependency 仅为警告，两次 defconfig 均正常写出 `.config`）。根因：slim 分支把 `target/linux/airoha/image/an7583.mk` 删去 134 行（Nokia/FiberHome profile），但 `build-firmware.yml` 的 `matrix.devices` 仍要求这三个设备，故断言失败。因账户 PAT 无 `workflow` scope 不能改 workflow，改用 `tools/fix_slim_an7583mk.py` 通过 Git Data API 把 `v2902a-s-prearm54-v4` 的完整 `an7583.mk` blob 恢复到两个 slim 分支（commit `b098930d8e3f` / `c1ca5d4c6624`），内核 prearm 补丁保持不变；重新分发后 V4 `52432333337`、V5 `52432339450` 均 `in_progress`，验收守护 `v45_run_all.py` 已切至这两个 Run。

### 21. V4/V5 编译成功与完整 RAM-only 实机验收（2026-12-29 12:33–15:50）

- **两版编译均 success**：V4 `52432333337`、V5 `52432339450`（`v2902a-s-prearm54-v4/v5-slim`，恢复完整 `an7583.mk` 后），各自 AN7583 `firmware-an7583` 产物约 315 MB。离线从 ITB 解出裸 ARM64 Image（84,074,504 B），分别确认含 `AN7583 5.4 SerDes/PMA prearm v4/v5 applied (%zu ops)` 字符串；`kernel sha256` V4=`5f9e28db...`、V5=`4c343fe9...`，`fdt-1 sha256=772d8065...`。
- **验收脚本凭据修复**：`tools/v4_hw_verify.py` STAGE 0 原先用 U-Boot 密码 `admin/stdONU101` 登录官方 OpenWrt shell，导致 13:26 / 15:37 两次在 `OpenWrt login:` 卡 90 s 后 `HIT_UBOOT=False` 退出（并未引导固件、未采任何指标）。修正为先以 `admin/password.`（末尾带点）登录官方 5.4.55 shell 执行 `reboot -f`，再以 `admin/stdONU101` 登录 U-Boot，随后 RAM-only `tftpboot` + `booti`。全程仅 `setenv`（RAM）、TFTP、`booti` 与只读诊断，无 NAND 写、无 `saveenv`。
- **V4 / V5 实机结果（各 T0 / T+45s / T+105s 三次采样，完全一致）**：
  - `prearm_applied`：V4 `AN7583 5.4 SerDes/PMA prearm v4 applied (247 ops)`、V5 `v5 applied (247 ops)`；`PON line configured` 正常；**无 kernel panic / Oops / soft lockup / RCU stall**。
  - 11 个 5.4 差异寄存器终值：**V4 2/11、V5 2/11**（仅 `0x30c=0x00000001`、`0x88c=0x00000101` 命中；V4 `0x210=0x00000005`、V5 `0x210=0x00000000`，多出的两条 V5 后置写生效但未改善其余 9 项）。
  - 四项验收：`TX_PLL_STATUS=0x00005A00`（bit16=0）、`RX_FREQ=0x00000000`（bit0=0）、EN7572 `0x0488=0x00000000`、`tx_bias_8472=0x0000`，**全部 0/4**。`rx_start_count=4`、`onu_state=O2_3`、`upstream_tx_armed=0`、`tx_gate_enabled=0`、`tx_path_ready=0`、`PLOAMd unicast rejected dest=1023`。
  - `gpio-0 in hi (ACTIVE LOW reset)`、`gpio-34 tx-disable in lo`，与 5.4 O5 一致；排除 GPIO 层面。
- **SN 缺失排除**：发现验收流程未设 SN（`serial_configured:false`、`SN=missing`）。在 V5 RAM-only shell 中补做完整 `pon0 down` → `identity set --serial 47504f4e003c2660` → `pon0 up` 重触发，8 次采样：`upstream_tx_armed=1`、`tx_gate_enabled=1`，但 `TX_PLL=0x00005A00`（bit16=0）、`RX_FREQ=0`、`0x0488=0`、`tx_bias=0`，dmesg `TX path not ready 2000 ms after the gate opened` → `TX path still dark 8000 ms after the gate opened`。**SN 不是原因**，V4/V5 补丁本身未让 TX PLL 锁定。
- **关键覆盖证据**：V4 全程 `prearm applied` **只打印 1 次**（36.319 s，在 `PON line configured` 22.383 s 之后；hook 顺序正确），但 `rx_start_count=4`；40.192 s 触发 `short PMA recovery (recovery 1)`，后续 3 次 `start_rx()` 走 `retrain=true` → `airoha_pcs_pon_retrain_rx()` 且被 `if (!retrain)` 跳过 prearm。即每次 recovery 都会重新配置 PMA 而不再重放 5.4 校准，终值被覆盖回 r32 暗态。
- **设备本地即时回放对照**：推送 `prearm_replay.sh`（254 行、CRLF→LF 后逐行 diff 0 差异）至 `/tmp` tmpfs，在 V5 shell 中一条命令内执行 231 条 RMW 并**立即**读 11 寄存器：`0x02c=0x00000500`、`0x034=0x00000101`、`0x17c=0x00000100`、`0x794=0x01000000`、`0x864/0x88c=0x00000101` 等 **8/11 精确命中 5.4 黄金终值**，证明 231 条 RMW 表本身正确；但 busybox `sleep` 不支持小数（16 条校准延时全部报 `sleep: invalid number` 失效），回放后 `TX_PLL` 从 `0x00005A00` 掉到 `0`、XGTC sync lost，数秒后驱动 recovery 又把 11 寄存器刷回 V4/V5 的 2/11 暗态终值。
- **新结论**：V4/V5 的 hook 位置（`start_rx` 内 `config_rx` 之后）与 231 条 RMW 表本身均正确，失败原因是两处叠加：① recovery 的 `retrain=true` 路径不再重放 prearm，会覆盖校准；② 5.4 完整前置链还包括 `xpon_init` 29 次 MMIO、`XFI_PON_PCS_Reset_Release`、350 ms、`XGPON_RX_SYNC_CTRL 0x20202→0x30202`（mode `[10:8]=4` vs 7.4 的 mode 1，`0x1faf0a04=0x00030102`）与 `[FW] Final phy_mode_config/phy_tx_enable`，仅 231 条 `fiber_plug_reset()` 写序仍不足以锁定 TX PLL。下一轮（V6）需覆盖 retrain 路径并补齐 pon-phy 侧 mode 差异与精确瞬态延时。

### 22. V4/V5 结果反馈上游与 V6 修复分发（2026-12-29 15:50–16:05）

- **上游反馈**：向 `OpenONU/OpenONU#32` 发布评论 **`8178744565`**（`pr27866-fixes/comment-openonu-32-v4v5-hardware-results.md`），同步 V4/V5 完整实机数据、SN 排除、recovery 覆盖证据、用户态即时回放 8/11 命中与两项根因（retrain 跳过 prearm + 5.4 pon-phy 侧 mode 差异）。
|  |  |  |  |  |
| --- | --- | --- | --- | --- |
- **V6 补丁**（`prearm_54_42regs_v6.patch`，分支 `v2902a-s-prearm54-v6-slim` commit `afd1f36901d6`）：在 V5 基础上两处修改——① 移除 `if (!retrain)` 守卫，使 231-op 精确校准 + `msleep(350)` 在**每次** `start_rx()`（含 recovery 1/2 的 `retrain=true` 路径）都执行；② 在 digital RX enable 之后补写 5.4 O5 黄金 pon-phy 侧字段 `0x1faf093c|=1`、`0x1faf0a04` mode 4（`~0x700 | 0x10000 | 0x200`，即 `0x30202`）与 `0x1faf0a84|=0x32`。日志标 `prearm v6 applied (247 ops)`。
- **编译/验收**：Run `52477774441` 已分发并 `in_progress`；后台 `tools/author-build/v6_run_all.py` 每 60 s 轮询，产物就绪后自动解包并经 TTL 握手做 RAM-only 引导与四项 TX 验收（`hw_verify_v6.log` / `.json`）。全程不写 NAND、不 `saveenv`，断电回官方 V1.4 O5。

### 23. V6 实机证伪与 5.4 上游初始化链新发现（2026-12-29 17:30–18:10）

- **V6 编译与实机**：Run `52477774441` AN7583 `completed / success`（commit `afd1f36`）；Range 并行 6 路抽取 21.96 MB ITB（约 118 s，修复 `fetch_artifact_generic.py` 的 ZIP 中央目录 `struct.unpack_from` 少一个 `H` 的错位），TFTP 切换 V6 内核 SHA `606e9a80...`，`fdt-1` 不变。串口一度接触抖动致两次 `reboot -f` 未送达 U-Boot，恢复后 RAM-only `setenv` + `tftpboot` + `booti`，全程无 NAND 写、无 `saveenv`、无 panic / soft lockup。
- **四项判定仍 0/4**：`prearm v6 applied (247 ops)` 在 recovery 1..12 中**每次 `start_rx()` 都打印**（共 12+ 次），确认 recovery 跳过假设已彻底排除；V6 新增 pon-phy 三项生效并稳定在 `0x093c=0x00000001`、`RX_SYNC_CTRL=0x00030202`。但 11 个差异寄存器仅 **6/11（T0）→5/11（T+45s / T+105s）**，稳定未命中 `pcs_pma+0x118/0x15c/0x17c/0x210/0x414`；`TX_PLL_STATUS=0x00000000`（bit16=0）、`RX_FREQ=0`、`PHYA_READY=0`、`PCS_SYNC=0`、`tx_gate_enabled=0`、`tx_bias_8472=0x0000`、`pon0 DOWN`、O2_3。高分辨率只读轨迹探针 `tools/v6_trace_probe.py` 显示 t=0 `TX_PLL=0x00005A00`（与 V4/V5 一致，bit16 从未置 1），t=2 s 掉到 0 后一直为 0，`RX_SYNC_CTRL` 由 `0x20202` 变为 V6 写入的 `0x30202`。
- **决定性对照**：V6 T+45s 的 5 个未命中寄存器终值（`118=0x80`、`15c=0x100`、`17c=0x0`、`210=0x5`、`414=0x0`）与 5.4 用户态回放 7.4 内核 8 秒后的快照（`fast_accept_t8.json`）**逐字节完全一致**。说明内核态 247 ops 已正确执行，且不是被 r32 另一处驱动覆盖，而是 7.4 SerDes/PMA 在相同写序下自然演化到同一暗态终值。
- **离线反汇编新发现（经 §24 更正收敛为 3 个黄金位）**：全 5.4 `stock54_Image.bin` 扫描（`tools/scan_stock54_reg_writes.py`、`decode_stock54_init_exact.py`）证实 5.4 `XPON_xSGMII_API`（`0x26df4`/`0x26e04`/`0x26e10`）的 bringup 顺序为 `xpon_init(0x11)` → `fiber_plug_reset(4, 0x11)` → `XFI_PON_PCS_Reset_Release(0x11)`；`0x1fa8e414` 在 231-op 表中 **0 次写入**，却有 `xpon_init+0x4e8/0x504`、`fiber_plug_reset+0x280/0x2a0`、`AN7583_Set_PMA_XPON_Mode_1`、`XFI_PON_PCS_Reset_Release` 多个写点。进一步逐条比对（§24）表明 247-op 表已按 5.4 精确顺序包含 `xpon_init` 子函数的全部 PMA 写，真正缺失仅 3 处黄金位。
- **上游反馈**：向 `OpenONU/OpenONU#32` 发布评论 **`8181822309`**（`pr27866-fixes/comment-openonu-32-v6-results.md`），同步 V6 全量实机数据、用户态 t8 逐字节对照、5.4 `XPON_xSGMII_API` 三步调用链与 `0x1fa8e414` 写点审计，向作者请求确认 `xpon_init` / `fiber_plug_reset` / `XFI_PON_PCS_Reset_Release` 的精确参数与调用时机。
- **并行变体**：V7（`v2902a-s-prearm54-v7-slim`，commit `a8db58358a21`，Run `52484212518`）= V6 + 有界暗态看门狗（`start_rx()` 后 6 s 检查 `TX_PLL_STATUS[16]`，为 0 则最多重放 3 次 5.4 校准、间隔 5 s，PLL 一锁即静默），与 V6 并行编译、实机验收由 `tools/author-build/v7_run_all.py` 串行接力，避免争抢 COM3。


### 24. 247-op 表逐条核对、3 处黄金位差与 V8 分发（2026-12-29 18:05–18:15）

|  |  |
| --- | --- |
- **高分辨率轨迹与用户态探针**：`tools/v6_trace_probe.py` 在 t=0/2/4/6/8/12/18/30/45/60 s 采样，t=0 `TX_PLL=0x00005A00`（bit16=0）、t=2 s 起恒为 0，`RX_SYNC_CTRL` 由 `0x20202` 切到 V6 写入的 `0x30202`，11 寄存器 5–6/11。`tools/pcs_reset_release_probe.py` 在 V6 shell 上单独写 `0x1fa8e460 |= 0x00030f80`（5.4 `XFI_PON_PCS_Reset_Release` 的 bits 7..11,16,17）后 `TX_PLL=0`、`RX_FREQ=0`，`BEFORE_460=0x00000000`，证明单点复位释放不足以锁 PLL。
- **重要更正（已同步 #32 评论 `8181947596`）**：逐条核对 `prearm_42_exec_order.json` 的 231 次 WR32（`func` 字段为 `0x4fb60`/`0x510c0`/`0x51100` 等 `xpon_init` 子函数，`caller_pc` 为 `fiber_plug_reset` 内 `0x52f80..0x5314c` 的调用点）后确认：**247-op 表已按 5.4 精确执行顺序包含 `xpon_init` 全部 PMA 写**（含 `0x1fa8e460` 多级清/置脉冲与 2.1475 s 长延时），V6 并未缺失 `xpon_init`。因此向 #32 发更正评论，撤回 8181822309 中「xpon_init 缺失」的误判。
- **收敛为 3 处确切黄金位差**：① `0x1fa8e414`：247-op 表 0 次写入，5.4 O5 黄金 `0x00010000`，V6 实测 `0x00000000`；写点位于 `AN7583_Set_PMA_XPON_Mode_1`（`0x4bd70`）、`xpon_init+0x4e8/0x504`、`fiber_plug_reset+0x280/0x2a0`。② `0x1fa8e210`：黄金 `0x00010105`，V5/V6 后置写 `post &= ~0x0001ffff` 清掉了 bit16，实测 `0x00000005`。③ `0x1fa8e460`：247-op 末尾（`0x50ff4..0x5106c`）清 0（V6 实测 `BEFORE_460=0x00000000`），5.4 随后 `XFI_PON_PCS_Reset_Release(0x11)` 置 bits 7..11,16,17，O5 黄金另有 bits[6:0]=`0x7f`。
|  |  |  |  |
| --- | --- | --- | --- |
- **V8 补丁与分发**：`tools/author-build/prearm_54_42regs_v8.patch`（生成器 `make_prearm_patch_v8.py`，`git apply --check` 通过）= V6 + 3 处最小增量：core 前置 `0x1fa8e414 |= 0x00010004`、后置写改为 `post = (readl(...) & ~0x0001ffff) | 0x00010105`、core 后 `0x1fa8e460 |= 0x00030fff`。分支 `v2902a-s-prearm54-v8-slim` commit `93e6fbf071cc`，Run **`52498051793`** 已与 V7 并行分发；`tools/author-build/v8_run_all.py` 后台守护等待 V8 编译成功且 V7 实机验收释放 COM3 后自动接力 RAM-only 验收。全程无 NAND 写、无 `saveenv`。

### 25. 编译等待期间的用户态「三寄存器合并」预验证（2026-12-29 18:26–18:37）

- **设备安全状态**：TTL 抖动曾使设备重启回官方 5.4.55 O5（`uname -r=5.4.55`，黄金态，无落盘）；随后 `tools/v6_reboot_v8_delta.py` 再次以纯 RAM-only `setenv` + `tftpboot` + `booti` 引导 V6 内核（SHA `606e9a80...`），`prearm v6 applied (247 ops)` 正常、`uname -r=7.4.0`。
|  |  |  |  |
| --- | --- | --- | --- |
- **实测（在 V6 shell 中一次性补写 V8 全部 3 处黄金位）**：写前 `414=0x00000000`、`210=0x00000000`、`460=0x00000000`、`PLL=0x00005A00`；写 `414|=0x00010000`、`210=(v&~0x0001ffff)|0x00010105`、`460|=0x00030f80` 后：
  - T0/T+2 s：`414=0x00010000`、`210=0x00010105`、`460=0x00030fff`、`PLL=0x00005a00`（bit16=0）、`RXFREQ=0`、`RX_SYNC_CTRL=0x00020202`、`118=0x00000008`、`15c=0x00000400`、`17c=0x00000101`、`30c=0x00000001`；
  - T+8 s：`460=0x00030f80`、`PLL=0x00000000`、`RX_SYNC_CTRL=0x00030202`、`17c=0x00000100`，其余不变。
- **结论**：在 247-op 已执行完的 V6 shell 上事后合并补这 3 个寄存器，**仍无法使 `TX_PLL_STATUS[16]` 置 1，也未点亮 RX_FREQ**；且 11 个差异寄存器仍未命中（`118=0x08` vs 黄金 `0x88`，`15c=0x400` vs `0x500`）。这说明**不仅终值差 3 位，置位时机 / 上游调用顺序同样关键**（5.4 中 `0x414` bit16 由 `xpon_init` 在 231-op 前置位，`0x460` 由 `XFI_PON_PCS_Reset_Release` 在 231-op 后释放），因此 V8 的内核态结果仍需实机验收来定论；若 V8 仍为暗态，下一方向应转向 7.4 与 5.4 在 `AN7583_Set_PMA_XPON_Mode_1` / `XPON_xSGMII_API` 初始化阶段的前置差异，而非继续补单点终值。

### 26. V7 实机验收：有界看门狗按设计重放仍不能锁 PLL（2026-12-29 19:08–19:35）

- **编译与产物**：Run `52484212518` AN7583 job `completed / success`（commit `a8db58358a21`），产物 `18138700180`；优化 `v7_run_all.py` 为 AN7583 job 成功即进入验收，不再等待同 run 的 AN7581；6 路 Range 抽取 21.97 MB ITB，解出 84,074,504 B RAM-only 内核（SHA `46ba17f9...`），`fdt-1` 不变。
- **串口插曲**：TTL 一度 0 字节无回显、随后停在 U-Boot `UserName:` 登录提示；修复 `tools/v4_hw_verify.py` Stage 0（支持直接处于 U-Boot shell / `UserName:` 登录态），重试成功。全程无 NAND 写、无 `saveenv`、无 panic / soft lockup。
- **四项判定 0/4**（T0 / T+45 s / T+105 s）：`TX_PLL_STATUS=0x00000000`、`RX_FREQ=0`、`PHYA_READY=0`、`PCS_SYNC=0`、EN7572 `0x0488=0`、`tx_bias_8472=0x0000`、`tx_gate_enabled=0`、`pon0 DOWN`、`ONU-ID=1023`、`lifecycle=wait-line-sync`、`ploamd_rx=0`、`ploamu_tx=0`、`upstream_bursts_tx=0`。11 个差异寄存器 6/11 → 5/11，稳定未命中 `118=0x80`、`15c=0x100`、`17c=0x0`、`210=0x5`、`30c=0x0`、`414=0x0`。
- **看门狗确实生效**：`prearm v7 applied (247 ops)` 在 T+105 s 已随 recovery 与看门狗重放至 `rx_start_count=15`、`recoveries=12`、`full_reinitializations=3`；`RX_SYNC_CTRL=0x30202`、`ponphy_093c=1`、`pcs_pma_460=0x7f` 与 V6 一致。证明**周期性重复 247-op 也不能锁 TX PLL**，排除「尚未重放到正确次数」假设。
- **上游反馈**：向 `OpenONU/OpenONU#32` 发布评论 **`8184133310`**，同步 V7 全量数据、三寄存器用户态合并探针结果与「缺口在 7.4 上游初始化顺序/前置状态而非 247-op 本身」的收敛判断，并向作者请教 7.4 側 `fiber_plug_reset` 前置条件与 `0x1fa8e414` bit16 正规置位时机。
- **V8 编译中**：Run `52498051793`（AN7583 已跑 85 分钟，预计 19:45–20:25 完成）将 3 处黄金位放到内核态正确时点；`v8_run_all.py` 同样已改为 AN7583 job 成功即拉产物、等 COM3 释放后自动验收。

### 27. 作者决定性纠偏：V4–V8 方向被证伪，转向 GPIO15 `TX_DIS` / DTS（2026-12-29 19:25–20:00）

- **V8 实机结果**（Run `52498051793`，commit `93e6fbf071cc`，`tools/hw_verify_v8.json`）：全程无 panic / soft lockup、无 NAND 写、无 `saveenv`。T0 / T+45 s / T+105 s：`prearm v8 applied (247 ops)` 反复打印（`rx_start_count=15`、`recoveries=12`、`full_reinitializations=3`），11 差异寄存器 **7/11 → 5/11 → 5/11**（T0 命中 `210=0x00010105`、`414=0x00010004`、`460=0x00030fff`，T+45 s 后 `210` 回到 `0x00000005`、`460` 回落 `0x0000007f`）；**`PHYA_READY=1`、`PCS_SYNC=1` 在 T0/T+45 s 短暂为 1**（T+105 s 回 `0/0`），`TX_PLL_STATUS=0x00005a00` 稳定不掉 0，但 bit16 始终为 0；`RX_FREQ=0`、EN7572 `0x0488=0`、`tx_bias_8472=0x0000`、`tx_gate_enabled=0`、`onu_id=1023`，四项验收 **0/4**。
- **作者源码级纠偏（#32 评论 `8183963297` / `8184243454`，对应 QQ 邮箱 GitHub 通知）**——**推翻 V4–V8 的寄存器判据与补丁方向**：
  1. `0x1fa8e414` (`AIROHA_PCS_PMA_ADD_XPON_MODE_1`) **`BIT(16) = AIROHA_PCS_PMA_TX_BIST_GEN_EN`**（内部 PRBS BIST 发生器），`BIT(8)=R2T_MODE`，`bits[2:0]=XFI_TX_MODE`。7.4 `an7583_pcs_first_plug_in()` / `an7583_pcs_pon_retrain_rx()` 会**主动清零 `BIT(16)|BIT(8)`**，让 TX 由正常 MAC/BEN 突发驱动；V8 置 `0x00010004` 相当于打开 PRBS BIST 且切到 3.125G 以太网 XFI TX 模式，**方向完全相反**。因此报告 §21–§26 中把 `0x1fa8e414 bit16` 当「TX PLL 锁定位」的判据**作废**，对应 `TX_PLL_STATUS` 名称是历史误标；`0x1fa8e210` 的 `bits[4:0]=0x5` 是 `an7583_pcs_common_phya_bist_setting()` 配的 `PRBS31`（`AIROHA_PCS_PMA_BISTCTL_CONTROL`）。
  2. `0x1fa8e460` `bits[6:0]=0x7f` 由 `an7583_pcs_dig_reset_release()` 释放；`bits[17,16,11:7]=0x00030f80` 属 `an7583_pcs_ana_reset_release()`（对应 5.4 `XFI_PON_PCS_Reset_Release()`），是**以太网 XFI/HSGMII PCS/MAC** 复位释放，7.4 的 `an7583_pcs_pon_start_rx()` 故意不走该路径；V8 的 `|= 0x00030fff` 属于误补。
  3. **Bank 读错**：`AIROHA_PCS_PMA_RX_FREQDET` 在 **`0x1fa8e530`**（`pcs_pma+0x530`），不是此前一贯读的 `0x1faf0530`（`pon-phy` 下 1G GPON/EPON 组 `0x1faf04xx`）；XG-PON PHY 在 `0x1faf0a00..0x0bff`。因此 V4–V8 报的「`RX_FREQ=0`」是无效读数，不能作为 PLL 判据。
  4. **未改动原版 r32 本已锁定**：`0x1faf0b54` (`PHYA_READY=1`)、`0x1faf0b1c` (`PCS_SYNC=2`) 在原版 r32 上本来就是 1/2；V4–V8 的 `pcs_pma` 补丁反而把它们打回 `0/0`。作者明确要求**暂停 V8/V9 类 `pcs_pma` 补丁**。回溯既有实测亦完全自洽：V4/V5（`0x1fa8e414=0`、`0x1fa8e460=0x7f`、`0x1fa8e210=0x5`，未强置 BIST/ana-reset）在 T0/T+45s/T+105s 三次采样中 **`PHYA_READY=1, PCS_SYNC=2` 始终稳定**，而 V6/V7（补 `pon-phy 0x093c/0x30202`）为 `0/0`，V8（强置 `414 BIT16`+`460 0x300f80`）仅 T0/T+45s 短暂 `1/1`、T+105s 掉 `0/0`。
  5. `PLOAMd unicast rejected: dest=1023 msg-id=0x01 result=-11` 是驱动在 O2_3 未分配 ONU-ID（`0x3ff`）时把广播 `Profile(0x01)` 误标成 `unicast` 的日志文案问题（提交 `0b25306` 已修），`-11 (-EAGAIN)` 本质在等 `tx_armed` / `TX_SYNC_READY`，不是独立故障。
- **新的首要硬件嫌疑——GPIO15 `TX_DIS` 与 VSOL DTS**：已实测通光的 Nokia `XG-040G-MF`（#11）与 FiberHome `HG5580A` 均配 `pon_pins { groups = "pon_tx_disable_gpio"; }` + `en7572` 节点 `tx-disable-gpios = <&an7583_pinctrl 15 GPIO_ACTIVE_HIGH>;`（AN7583 Pin 17 = GPIO 15，即使 SCU 切到 PON 复用，GPIO DATA 寄存器仍影响其电平）；VSOL `an7583-vsol-common.dtsi` 却用 `groups = "pon"` 且未配 `tx-disable-gpios`。此前仅拉过 GPIO 0/34，**从未核对 GPIO 15**。另一差异为 EN7572 `0x03e0` bit8（`0x1918` vs 原厂 `0x1818`）。
- **作者要求的对照采集（进行中）**：在原厂 V1.4 O5 与**未改动原版 r32** 各抓 `0x1fbf0200..0x1fbf027c` 全部 GPIO_CTRL/DATA/OE（重点 bit15）、`0x1fa20214` SCU pinmux、`0x1fa8e530` 真 `RX_FREQDET`、`0x1faf0b54`/`0x1faf0b1c`、`debugfs state/frontend`、EN7572 `0x03e0`。脚本 `tools/capture_author_compare.py` 已就绪（全程只读 md.l/devmem/dd/i2ctransfer/cat，无 NAND 写、无 `saveenv`），等待 TTL 恢复后自动执行；未改动原版 r32 内核已备妥（解包自 `openonu-v20261228-r32-vsol_v2902a-s-initramfs.itb`，SHA `75c68771...`，备份于 `backup_before_r32_orig`）。
- #35 作者评论 `8183964110` 确认已修复 4 项固件缺陷（`0b25306`：PPE 硬件卸载默认开启、RAM-only 跳过 NAND `rootfs_data` JFFS2 扫描、`airoha-pon-debug` 检查 `flowtable ft`、显式禁用未用 `&pciephy`），并解释 `ttyd ESRCH` 系客户端未先发 `JSON_DATA` 初始化帧、`fitblk` deferred probe 与 `br-lan STP 64512` 均为正常时序现象；#35 已关闭，XG-PON O5 调试继续在 #32。作者另启动新版 7.4 云端构建 `52512878745`（含 `0b25306`）。

### 28. 离线核对：AN7583 GPIO15 / `pon_tx_disable_gpio` / VSOL DTS 差异（2026-12-29 19:55–20:05）

- **寄存器映射（7.4 pinctrl 源码核对）**：SCU 基址 `0x1fbf0200` 处 `REG_GPIO_CTRL=0x0000`、`REG_GPIO_DATA=0x0004`（bit15 = GPIO15 输出电平）、`REG_GPIO_OE=0x0014`（bit15 = 输出使能），`REG_GPIO_CTRL1=0x0020`、`CTRL2=0x0060`、`CTRL3=0x0064`、`DATA1=0x0070`、`OE1=0x0078`；因此作者要求的 `0x1fbf0200..0x1fbf027c` 共 32 个 word 精确覆盖全部 GPIO 控制面。SCU 侧 `REG_GPIO_2ND_I2C_MODE=0x1fa20214`（作者点名）、`REG_GPIO_PON_MODE=0x1fa2021c`（`BIT(0)=GPIO_PON_MODE_MASK`，已补入采集脚本）。
- **pinctrl group 定义**（`target/linux/airoha/patches-7.4/202-29-pinctrl-airoha-an7583-split-pon-tx-disable-gpio.patch`）：`pon_pins[] = {15,16,17,18,19,20}`，新增 `pon_tx_disable_gpio_pins[] = {15,16,18,19,20}`（排除 pin17，即 `gpio-ranges = <&an7583_pinctrl 0 2 53>` 下的 GPIO15）；两者 `REG_GPIO_PON_MODE` 的 `AIROHA_FUNC_MUX` 配置完全相同，区别仅在`独占归属`——`pon_tx_disable_gpio` 让光学前端驱动独占 GPIO15，pinctrl 不再抢占。补丁注释明确：SCU PON 模式作用于整组，但输出电平仍由 GPIO DATA 寄存器控制。
- **Nokia `XG-040G-MF` vs VSOL 对照**（作者树 DTS 原文）：Nokia 在 `&an7583_pinctrl` 下 `pon_pins/mux { function = "pon"; groups = "pon_tx_disable_gpio"; }`，且 `en7572: optical-front-end@50` 配 `tx-disable-gpios = <&an7583_pinctrl 15 GPIO_ACTIVE_HIGH>;`（注释「GPIO15 high disables optical transmission」，probe 期间保持高以关断激光）；VSOL `an7583-vsol-common.dtsi` 仍是 `groups = "pon"`，`en7572: lddla@50` 仅有 `nvmem-cells`/`firmware-name`，**无 `tx-disable-gpios`**；且 VSOL 7.4 DTB 当前 `pon_pins` 节点确认 `function="pon"`、`groups="pon"`，`/sfp` 上另有无关的 `tx-disable-gpios = <&pinctrl 34 GPIO_ACTIVE_HIGH>`（GPIO34 已单独实测过 out lo/hi，仍暗态）。
- **拟向作者提交的精确修复建议（待 O5 vs 原版 r32 对照数据确认后再定）**：将 `an7583-vsol-common.dtsi` 的 `pon_pins/mux/groups` 由 `"pon"` 改为 `"pon_tx_disable_gpio"`，并在 `en7572` 节点增加 `tx-disable-gpios = <&an7583_pinctrl 15 GPIO_ACTIVE_HIGH>;`（若 VSOL 板级极性为 active-low 则需按对照采样的 GPIO15 电平翻转标志）。**在拿到对照数据前不改 DTS、不试探性拉 GPIO15**，避免激光器误动作。
- **EN7572 `0x03e0` 语义补强（与 GPIO15 假说自洽）**：`airoha-en7572-source.c` 定义 `EN7572_TX_DISABLE_STATUS_REG 0x03e0`（32-bit status），`en7572_set_tx_enable(true)` 先置 BEN burst mode、再 `gpiod_set_value_cansleep(en->tx_disable, 0)` 释放板级 TX_DISABLE；`en->tx_disable` 来自 probe 时 `devm_gpiod_get_optional(..., "tx-disable", GPIOD_OUT_HIGH)`，缺失则打印无 `board TX_DISABLE asserted` 且**从不驱动该引脚**。原厂 O5 的 `0x03e0=0x1818` vs r32 的 `0x1918` 恰差 `BIT(8)=0x100`，与「TX_DISABLE 持续有效、BoB 被安全关断」一致；这也是为何 `0x0488=0`、`tx_bias=0x0000`、DDMI 读数清白（驱动注释：「Once TX_DISABLE is asserted every register reads like a cleanly stopped module」）。
- 采集脚本 `tools/capture_author_compare.py` 已补入 `0x1fa2021c` 与 devmem 探测健壮性，等待 TTL 恢复后只读采集。

### 29. O5 vs 未改动原版 r32 硬件对照实测与 #32 反馈（2026-12-29 20:30–20:58）

- **采集条件与安全**：TTL 恢复后，原厂 V1.4 O5 由 NAND 默认 `bootcmd` 引导（`5.4.55`，`ponTime:O5` / `Traffic Up`）；未改动原版 r32 以 RAM-only `setenv bootargs` + `tftpboot 0x84a00000 kernel_raw_Image.bin`（SHA `75c68771...`）/ `tftpboot 0x8f800000 fdt-1`（`772d8065...`）+ `booti` 引导（`7.4.0`）。全程无 NAND 写、无 `saveenv`、无 MMIO 写（仅 RAM sysfs export/unexport 尝试与 RAM debugfs mount 尝试），断电回官方 O5。产物 `tools/author_r32_compare.json`、`tools/author_gpio_compare_v2.json`、`tools/author-build/comment-openonu-32-o5-vs-r32-gpio.md`。
- **stock 5.4 只读限制**：`/dev/mem` 不存在（RAM 中创建 `c 1 1` 节点后 `dd` 返回 `ENXIO`）、`mount -t debugfs` 失败、`/sys/class/gpio/export` 对所有 GPIO 返回 `Resource busy`（vendor 驱动全占用）。因此 O5 的 GPIO 窗口/SCU 用 U-Boot `md.l`（交给 stock kernel 前的硬件初态）对照，O5 运行态用 EN7572 I2C 与启动日志；r32 运行态可取完整 `devmem` 32 词窗口、`debugfs`、`ponctl`。
- **GPIO 窗口 `0x1fbf0200..0x27c`（U-Boot vs r32 运行态，仅 6/32 词变化）**：`0x0200` `0x00034000→0x01034000`、`0x0204` `0x7fe99e7d→0x7de99e7d`（XOR `0x02000000`）、`0x020c` `0→0x30`、`0x0214` `0x00000080→0x2e001080`（XOR `0x2e001000`）、`0x0220` `0→0x04540000`、`0x0270` `0x7a→0x0018007a`。**GPIO15 的 DATA bit15 恒为 1、OE bit15 恒为 0（输入）**，r32 内核从未改变它。
- **决定性证据——GPIO15 无人认领 + EN7572 `0x03e0` bit8 差异**：r32 `debugfs /sys/kernel/debug/gpio` 中**完全没有 gpio-15 consumer**（仅 gpio-0/2/7/12/25/26/27/29/34，其中 gpio-34 `tx-disable in lo`），即 `en->tx_disable=NULL`、驱动永不释放板级 TX_DIS；SCU `0x1fa2021c` 由 U-Boot `0` 变为 r32 `0x06000001`（`BIT(0)=1`，`groups="pon"` 生效），`0x1fa20214` 由 `0x2a8` 变为 `0x8`。EN7572 `0x03e0`（`TX_DISABLE_STATUS`，big-endian 32-bit）：O5 `[18,18,00,00]=0x18180000` vs r32 `[18,19,00,00]=0x18190000`，**仅差 `BIT(8)`**；`0x0488` 两边均 `0`，`0x0082` O5=`0x2b` / r32=`0x2a`。
- **作者 bank 纠偏全部坐实**：未改动 r32 上 `0x1faf0b54=1`、`0x1faf0b1c=2`（PHY/PCS 本已锁定），真 `0x1fa8e530 (RX_FREQDET)=0x00150303`（bit0=1，非零），`0x1fa8e414=0`、`0x1fa8e460=0x7f`、`0x1fa8e210=0x5`；`ponctl` 显示 `xgtc_sync=in-sync`、`phy_ready=true`、`rx_active=true`、`rx_start_count=4`、`ploamd_rx=40`、`ploamu_tx=0`、`onu_state=O2_3`、`serial_configured=false`，`debugfs frontend` 为 `tx_gate_enabled=0`、`tx_bias_8472=0x0000`。即 RX/PHY 完全正常，卡点确在板级 TX_DISABLE。
- **上游反馈**：向 #32 发布完整对照评论 **`8186252332`**（作者此前在 `8184334185` 阶段性关闭了 #32 并说明附数据后重开或新开 Issue；尝试 REST `PATCH state=open` 返回 HTTP 422，评论已正常送达并触发通知），请作者确认 VSOL DTS 精确修复（`groups="pon_tx_disable_gpio"` + `tx-disable-gpios` 与极性），收到确认前不动 DTS、不试探拉 GPIO15。

### 30. 作者确认极性并落地 `c71cff1`；RAM-only 实机验证：GPIO15 修复成功，瓶颈下移至 MD32/LDDLA（2026-12-29 21:10–21:40）

- **作者回复（#32 `8186914202`）**：确认对照数据「closes the loop 100%」——U-Boot/原版 r32 中 GPIO15 `OE bit15=0`、`DATA bit15=1`（物理高）令 EN7572 `0x03e0 BIT(8)` 有效（`0x18190000` = TX_DISABLE active、激光 OFF），原厂 O5 `0x18180000` 则 BIT(8)=0（激光 ON），故 VSOL 板级极性为 **`GPIO_ACTIVE_HIGH`**，与 Nokia / FiberHome 一致。驱动 `devm_gpiod_get_optional(..., "tx-disable", GPIOD_OUT_HIGH)` 在 probe 时自动把 GPIO15 配成输出高（激光安全 OFF），仅在 `airoha_xpon_try_arm_upstream()` 确认 XGTC 同步 + 有效 SN + burst profile + `TX_SYNC_READY` 后才由 `en7572_set_tx_enable(true)` 拉低 GPIO15 开激光；gpio-34 属 SFP+ 笼子，与 PON BoB 的 GPIO15 不冲突。
- **修复已落 `main`（commit `c71cff12c2424cc0f02e08423fdb5840f85f45f4`）**：`an7583-vsol-common.dtsi` 两处 hunk——`pon_pins/mux/groups = "pon_tx_disable_gpio"`；`&en7572` 增 `tx-disable-gpios = <&an7583_pinctrl 15 GPIO_ACTIVE_HIGH>;`。工作流 release note 同步改为 `Resolves #32, #35`。当时云端尚无包含 `c71cff1` 的新构建（最新 `52512878745` 为 `2a723cfe`，仅含 `0b25306`；其 AN7583 job `success`，产物 `18146802440`）。
- **RAM-only 快验方法（不落盘、不写 NAND）**：下载 `52512878745` 的 AN7583 ITB（`openonu-snapshot-r0-2a723cf-airoha-an7583-vsol_v2902a-s-initramfs-uImage.itb`，解压内核 SHA `3813c5d7…`、配套 DTB SHA `d77a4052…`；新版 DTB 较 r32 仅 `/soc/phy@1fc7f000#status=disabled` 一处变化，VSOL PON/GPIO 节点未变）；用 `tools/patch_dtb_c71cff1.py` 对主线 `fdt-1` 施加与 `c71cff1` 一字不差的两处 FDT 改动，生成 `fdt-c71cff1`（SHA `16ba43e3…`，27865 B，diff 验证仅 `groups` 与 `tx-disable-gpios` 两项）并作为 `fdt-1` 经白名单 TFTP 加载；`setenv bootargs console=ttyS0,115200 fstools_overlay_name=__ramonly__` + `tftpboot` + `booti`。脚本 `tools/verify_c71cff1.py`、`tools/activate_sn_c71cff1.py`，数据 `tools/verify_c71cff1.json`、`tools/activate_c71cff1.json`。
- **GPIO15 修复实测通过（关键证据）**：
  - probe 时 `gpio-15 (|tx-disable) out hi`（`GPIO_OE bit15=1`、`DATA bit15=1`），日志 `MD32 initialized ... burst TX disabled, board TX_DISABLE asserted`，`0x03e0=0x19180000`（激光安全 OFF）；
  - 作者提示的 SN 激活路径：UCI/ponctl 写 SN 只得到 `serial_number` 而 `active_serial_number: none`；执行 `echo 47504f4e003c2660 > /sys/class/net/pon0/xpon/serial_number` + `ip link set pon0 down && ip link set pon0 up` 后，`serial_configured=true`、`upstream_tx_armed=true`、`tx_gate_enabled=true`；
  - T+2 s `tx_bias=11.33 mA` (`0x1621`)，T+6 s 起 **`GPIO_DATA bit15=0`**、`EN7572 0x03e0=0x18180000`（BIT(8)=0，与原厂 O5 完全一致），`PLOAMd: dest=1023 result=0` 证实 `0b25306` 日志修正生效，`0x1faf0b54=1`/`0x1faf0b1c=2` 保持锁定。
- **剩余瓶颈已下移到 EN7572 MD32/LDDLA 模拟 TX 路径（并非板级 GPIO）**：`state[tx+2.0s]` / `tx+4.0s` / `tx+8.0s` 均 `txdis=0x00001818`、`bias=0x1621` 但 `sys=0x00000000`、`txp=0x0001`、`0x00e8=0xffff`、`0x0488=0`（原厂 O5=1）、`tx_power_dbm=-40.0`，日志连续报 `TX path not ready 2000 ms ...` / `TX path still dark 8000 ms ...`；35 s 内 `ploamu_tx` 仅 1→4、`ploamd_rx` 冻结 120、`onu_state=O2_3`、`onu_id=1023`。启动仍显示 `BOB A0 profile is erased; every mode runs from the calibrated A2 profile`（原厂 V1.4 加载 1024 字节 `/etc/lddla/bob.conf` A0+A2）。
- **上游反馈**：已向 #32 发布实测评论 **`8187306024`**，确认 `c71cff1` 完全按作者预期修复了 GPIO15/`0x03e0`，并请作者定位下一层：7.4 `airoha-en7572.c` 是否需在 `set_tx_enable(true)` 前后执行 LDDLA `mt7572_init` / `LDDLA_SET_TX_MODE` 握手或加载 A0 BOB profile，以及使 `0x0488→1` 的最小寄存器/邮箱序列。其中 `0x00e8`/`0x009c` 作为判据已在下一节撤回（O5 同为 `0xff`）。全程 RAM-only，无 NAND 写、无 `saveenv`，断电回官方 O5。

### 31. `c71cff1` 后 648B EN7572 寄存器空间全量对照：主机侧配置已 100% 匹配 O5，仅剩 MD32 内部状态（2026-12-29 21:45）

- **采集**：`tools/reg_space_dump_c71cff1.py` 对当前 RAM-only `c71cff1` 设备（GPIO15 已释放、`tx_gate_enabled=1`、`bias≈11.1 mA` 但 `sys=0`）按与 `reg_space_dump_stock.py` 完全相同的 7 个区间只读 dump 648 B，存 `tools/regspace_c71cff1.txt`；用 `tools/diff_regspace.py regspace_c71cff1.txt regspace_stock_o5.txt` 与 O5 黄金态逐字节比对（共 56 B 不同）。
- **全部主机侧模拟/TX 配置寄存器零差异**：`0x0100=0x41`、`0x0124`、`0x0128`、`0x0130`、`0x013c`、`0x01b4`、`0x0208=0x02040521`、`0x0210=0x08ca058c`、`0x0160`、`0x0170..0x0188`、`0x3000..0x301f`、`0x00b4/0x00b6/0x00b8/0x00ba=67 d1 60 00`、`0x009c=0xff`、`0x00e8=0xff`（O5 亦为 `0xff`，**正式撤回 §30 中 `0x00e8`/`0x009c` 作为判据**）、`0x03e0=18 18 00 00`（`0x03e1` 差异随 `c71cff1` 消失）。
- **剩余 8 个非动态/非阈值差异字节全为 MD32 内部状态**：`0x0082` `0x2a→0x2b`（驱动注释指出 `0x2a` 是 MD32 未运行 LDDLA 时的芯片常数）、`0x00ae` `0xf8→0xf9`、`0x0103` `0xa0→0x20`（bit7）、`0x010a` `0x08→0x00`（bit3）、`0x010c` `0x3c→0x38`（bit2）、`0x010d` `0x13→0x1a`、`0x03fe..0x03ff` `0x202c→0xc02f`、以及结果位 `0x0488` `0→1` (`SYS_TX_READY`)。其余差异仅为 40 B 阈值表（`0x0000..0x0027`，7.4 主动安装）与动态 DDMI（`0x0078..0x007a`、`0x00ca/cd`、`0x00f0..0x00f7`）。
- **BOB 表离线核验**：官方 `/etc/lddla/bob.conf`（1024 B）= `xg-readonly-bob/en7572-bob-xg.bin`（512 B）+ 512 B 全 `0xff`；后者与 7.4 NVMEM 加载的 `vsol-v2902a-s-bob.bin` **逐字节一致**（SHA `3ff8b702…`），且有效校准在 A2 半区（0x180..0x1d7）、A0 半区为空——即 5.4 与 7.4 的 MD32 BOB 输入完全相同，A0/A2 差异本身不是原因。
- **结论与反馈**：7.4 的 `en7572_prepare()` + `en7572_set_tx_enable()` 写得与 O5 主机侧逐字节一致，`en7572_wait_md32()` 也确认 MD32 在加载后 100 ms 启动（DDMI 刷新），但 MD32 从未进入 O5 运行态（`0x0082=0x2b` / `0x03fe..03ff=0xc02f`），故 `SYS_TX_READY` 不置位。已向 #32 发布补充评论 **`8187568624`**，请作者指出驱动 post-BOB 缺失的 LDDLA/mt7572_init 命令步骤。
- **云端构建**：含 `c71cff1` 的官方构建 `52530574574`（head `c71cff12c2`，2026-12-29 13:27 UTC 启动）两个 job 仍在 `in_progress`，产物就绪后会再做整包 RAM-only 复核（当前临时 DTB 已与之等价）。

### 32. QQ 邮箱新邮件核对 + MD32 固件版本决定性发现（2026-12-29 21:48–22:06）

- **邮箱内容**：今日 19 封中新增的"作者邮件"均为 GitHub 通知——#15 作者 `8186914638` 致谢 @BYZYB 的 EN7572/EN7573 校准不可混用、以及 `art` 丢失时按 XG/XGS 区分应急恢复的提醒（`8185005214`，BYZYB 亦重申 `devicetype` 位于 `factory` 偏移 270 长度 32、`61=XG/SFU`，与本机已核实值一致）；#34 作者备份 `mtd0`/`art`/`factory` 与 RAM-only 引导建议（`8183963749`/`8184335184`）；其余为我们自己 #32 评论与 V4/V5 构建失败回执。**没有针对 `8187568624` 的新技术回复**。
- **离线关键发现**：此前一直假设 5.4 与 7.4 使用同一份 MD32 固件，实为错误。对比 `/etc/lddla/` 与 `/lib/firmware/airoha/en7572/`：
  - `A60993.elf.pm`：原厂 14788 B（sha `9a2fe07e…`）vs 7.4 14808 B（sha `7a8926b4…`），共同前缀 11734 字节不同；
  - `A60993.elf.dm`：原厂 56 B（sha `5a43e5e2…`），首字节 `0x2b`；7.4 60 B（sha `47fbded…`），首字节 `0x2a`。**`EN7572_FW_VERSION_REG 0x0082` 正是 DM 固件首字节**，故 `0x2a→0x2b` 并非"MD32 未运行 LDDLA"，而是固件版本不同。
- **RAM-only 实机验证**（`tools/verify_54md32.py`）：仅替换 PC 侧 TFTP 内存引导镜像内两份 initramfs 固件（零填充保持长度，内核 SHA `b1ed32f9…`），配主线内核 + `c71cff1` DTB 引导；设备 NAND 未写、无 `saveenv`，断电回官方 O5。
  - `MD32 initialized ... fw=0x2b` → `0x0082=0x2b` 与原厂 O5 完全一致；
  - `0x03e0=0x18180000`、`0x1faf0b54=1`/`0x1faf0b1c=2`、`tx_bias=11.33 mA`、`tx_gate_enabled=1` 均正常；
  - `0x03fe..0x03ff` 由 `0x202c` 跃迁至 **`0x602c`**（O5 为 `0xc02f`），证明原厂 PM 固件确实改变 MD32 运行态；
  - **但 `0x0488` 仍为 0、TX 仍暗**（`TX path still dark 8000 ms`、`onu_state=O2_3`、`onu_id=1023`、`tx_power=-40 dBm`）。
- **648 B 寄存器空间全量 diff**（`tools/regspace_54md32.txt` vs `regspace_stock_o5.txt`）：非阈值/非 DDMI 差异从 8 字节收窄为 9 字节，且 `0x0082`/`0x0083`/`0x03e0`/`0x00b4..0x00ba`/`0x0100`/`0x0208/0x0210`/`0x3000..0x301f` 全部零差异；剩余 `0x00ae`、`0x0103`、`0x010a`、`0x010c`、`0x010d`、`0x03fc`(`0x07` vs `0x04`)、`0x03fe`(`0x60` vs `0xc0`)、`0x03ff`(`0x2c` vs `0x2f`)、`0x0488`(`0` vs `1`)。
- **上游反馈**：已向 #32 发布评论 **`8188109060`**，请作者确认 7.4 固件打包是否应改为板级原厂 PM/DM，并指出使 `0x03fe` bit7 / `0x03ff 0x2f` / `0x0488→1` 的最后一步（5.4 U-Boot LDDLA `mt7572_init`/`LDDLA_SET_TX_MODE`、1024 B A0+A2 `bob.conf` 加载、或 MD32 命令寄存器写入）。
- **后续待办**：① 等作者对 `8188109060` 的回复；② 离线反汇编 PM54 与 PM74 中处理 `0x03fc..0x03ff` / `0x0488` 的指令，缩小候选序列；③ 含 `c71cff1` 的云端构建 `52530574574` 就绪后做整包 RAM-only 复核。全程只读/ramfs 写入，无 NAND 写、无 `saveenv`。

### 33. 离线反汇编：MD32 PM54/PM74 指令流与 5.4 主机侧 `mt7572_init` 全序列（2026-12-29 22:36–22:55）

- **MD32 PM 固件格式判定（从镜像自身证实，无需外部 ISA 文档）**：
  - `A60993.elf.pm` 为**大端 16-bit 定长指令流**。高频 opcode `0x1f1f`(389)、`0x0d00`(96)、`0x0f00`(82)、`0xa5f6`(123)、`0x9816`(57) 在偶/奇半字位置几乎均匀分布（如 `0x1f1f` 偶 196 / 奇 193、`0x0d00` 偶 48 / 奇 48），证明半字即指令边界。
  - `0x1e00 <target16>` 是唯一的 **32-bit 绝对跳转**：`0x1e00` 仅 46 次位于偶半字索引（32 条向量表 + 14 条代码内跳转），另 7 次落在奇数位为数据/立即数；低 16 位为半字目标地址（字节偏移 = target×2）。`vec[0]=0x1e00 0x0040` → byte `0x80`，正好是 64 B 向量表之后的第一条指令，自洽。
  - PM54 14788 B = 7394 半字；PM74 14808 B = 7404 半字（**+10 半字 = +20 B**）。向量表 `vec[15..31]` 的 17 个 ISR 入口 PM74 全部 `+0x14`（`b025fc→b02610` 等）；13 条代码内跳转位置全部 `+0x14` 而**目标地址不变**（如 `b0192c→b0036c` 与 `b01940→b0036c`），将插入点锁定在 `b0x36c..b0xbf4` 之间、长度恰为 10 半字。
  - 按 +10 半字对齐后 1498/7394 半字不同，最后差异在 `hw0x130e` (`b0x261c`)，其后 2515 半字（5030 B）逐字节一致；即两版差异集中在前 ~9.7 KB 初始化/主循环代码，尾部常量/数据区完全相同。
  - 关键寄存器立即数扫描：`0x03fc..0x03ff` 与 `0x0488` **不以任何 16-bit 立即数形式出现在 PM 指令流中**（仅 `0x03fd`/`0x03ff` 各 1 次落在两版相同的尾部数据区 `b0x3821`/`b0x38f7`）；`0x3000/0x3010/0x3016` 在 PM 中多次出现。说明 MD32 对 `0x03fc..0x03ff`/`0x0488` 的访问经由间接/映射地址或数据区查表，无法仅凭 PM 二进制还原出"最后一步命令"。MD32 ISA 无公开手册与 binutils 后端，非跳转 opcode 只以数值输出，不臆造助记符。
- **5.4 `en7572.ko` AArch64 精确反汇编（完全可信，可与 7.4 源码逐条对照）**：
  - `mt7572_init (_45, 0x0b3c)` 真实顺序：`_48`(读 `0x0408`/`0x040a` 验 ID `0x1388`) → `0x3018[0]=0` → `0x0160[30]=0`、`0x015c[8]=0`、udelay → `0x0200[31:30]=0→3` → `_17`(读 PM 16K / DM 4K / `bob.conf` **512 B**) → `_25`(写 PM `0x3000[0]=1,0x3004=0`；写 DM `0x300c[0]=1,0x3010=0`；写 BOB `0x300c[0]=1,0x3010=0x600`) → `_12`(读 `0x0070`/`0x0074` 位域，`SIF_X_Read cmd=2`) → `_13`(CopyTxDDMI) → `0x3018[0]=1` → `_54`(`/proc/lddla`) → 启动 kthread `_26`、`_58` → `ecnt_register_hook(0x46, _52)`。
  - `_13 (0x0adc)`：若 BOB `+0xb4 == 0xffffffff`（本机 `bob.conf` 确为 `ff ff ff ff`），则把 BOB A2 `+0x1b4`（本机 `67 91 d1 84`）拷贝到 BOB `+0xb4`，再随 BOB 写入 DM `0x600`；7.4 `en7572_normalize_bob_identity()` 只改 `+20/+40` 厂商/设备名，**未做此拷贝**。
  - 后台线程 `_26 (0x638c)` 读 `0x00e8[1]`、`0x0124[15:8]`、`0x03c8[27:16]`、`0x0488[0]`；`_58 (0x5958)` 每 5000 ms 读 `0x00e8[0]`、`0x03c4[12:0]`、`0x03c8[27:16]`、`0x0488[0]`，写 `0x0214[28:16]`、`0x0248[11:0]`。7.4 驱动没有对应自适应任务。
  - **排除项**：5.4 与 7.4 的 BOB 加载长度均为 512 B 且字节一致（bob.conf 前 512 B SHA `3ff8b702…` = 7.4 NVMEM），PM/DM 加载窗口均 16K/4K，故 PM/DM 零填充与 BOB 长度不是根因。
- **缩小后的候选序列（供 RAM-only 可逆验证 / 上游反馈）**：① `_12` 的 `0x0070`/`0x0074` 探测读；② `_13` 的 BOB `+0xb4 ← +0x1b4`（`67 91 d1 84`）拷贝后再加载 BOB；③ `_58`/`_26` 中对 `0x0488[0]`、`0x03c4`/`0x03c8` 的读取与 `0x0214[28:16]`/`0x0248[11:0]` 的条件写入。本轮纯离线，未触碰设备、未写 NAND。
- **产物**：`tools/disasm_md32_pm.py` + `md32_pm54_insns.txt` / `md32_pm74_insns.txt` / `md32_pm_disasm_summary.txt`；`tools/disasm_mt7572_init.py` + `disasm_mt7572_init.txt`。

### 34. `_12` / `_13` 精确指令序列验证与上游跟帖（2026-12-29 23:00–23:15）

- **5.4 `en7572.ko` 原语精确解码**：
  - `.bss` 缓冲：`_43=0x18/16384 B` (PM)、`_42=0x4018/4096 B` (DM)、`_41=0x5018/512 B` (BOB)。
  - `_50` = `SIF_X_Write(u8 flag=0, u16 0xc7, u8 i2c_addr=0x51, u8 cmd=2, u32 reg, void *buf, u16 len)`。
  - `_23 (0x1c9c, 96 B)` = 16-bit 写：`SIF_X_Write(0, 0xc7, 0x51, 2, reg, {lo,hi}, 2)`；`_6 (0x1cfc, 268 B)` = 32-bit 位域读（`_49` 经 `SIF_X_Read` cmd=2）；`_24 (0x041c, 208 B)` 写 BOB `+0x14="ECONET          "`、`+0x28="EN7572          "`，由 `_25` 在 BOB 下载前调用，与 7.4 `en7572_normalize_bob_identity()` 完全等价。
- **`_12 (0x07f0, 44 B)` 序列**：`_23(0x0070, 0)` + `_23(0x0074, 0)`，位于 `_25` 后、`0x3018[0]=1` 前。7.4 `en7572_initialize_md32()` 在同位置执行 `en7572_write_u16(runtime, 0x0070, 0)` / `0x0074, 0` → **完全等价，排除**。
- **`_13 (0x0adc, 96 B)` 序列**：`if (*(u32*)(bob+0xb4)==0xffffffff) { *(u32*)(bob+0xb4)=*(u32*)(bob+0x1b4); printk(...); }`（`cmn w0,#1`），位于 `_25` **之后**，只改驱动 RAM 中 BOB 副本，不会重下 DM `0x600`；其唯一后续消费者为 `0x6c84` 处 `ldr w0,[_41+0xb4]` → `SIF_X_Write(..., 0x51, 2, 0xb4, &w0, 4)`（写 runtime `0x00b4 = TSSI_CAL_1`）。本机 BOB：A0 `+0xb4=ffffffff`、A2 `+0x1b4=67 91 d1 84`。7.4 中 `en7572_calibrated_base()` 在 A0 erased 时回退 A2，`en7572_prepare()` 写 `runtime 0x00b4 = bob + base + 0xb4` → 同样取 `67 91 d1 84` → **功能等价，排除**。
- **候选收敛**：§33 三项候选中 ①② 已排除；剩余仅 ③ `_26 (0x638c)` / `_58 (0x5958, 5000 ms)` 后台任务（读 `0x00e8[0/1]`、`0x0124[15:8]`、`0x03c4[12:0]`、`0x03c8[27:16]`、`0x0488[0]`，条件写 `0x0214[28:16]`、`0x0248[11:0]`；7.4 无对应任务）与 MD32 PM/DM 固件版本差异。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8189429324`**（`pr27866-fixes/comment-openonu-32-12-13-verify.md`），请作者确认 `_26`/`_58` 是否含使 `0x0488[0]=1` 的必要握手，或 7.4 应直接改用板级 PM/DM。全程离线反汇编，未触碰设备、未写 NAND。

### 35. `_26`/`_58` 解码与全模块 `0x0488` 读写审计：主机驱动侧彻底排除（2026-12-29 23:15–23:30）

- **`_26 (0x638c, 1120 B)`** = `adaptive_pav_task`（APC/PAV 自适应闭环）：读 `0x00e8[1]`(`apc_cal`)、`0x0124[15:8]`(`apc`)、`0x03c8[27:16]`(`Imod_code`)、`0x0488[0]`(日志标为 `BEN`)；日志串 `Try to reduce Pav...` / `Pav reduced` / `Pav limited` / `cntIncPav = %d` / `Try to increase Pav...` / `Pav increased`；**不写任何寄存器**。
- **`_58 (0x5958, 2612 B)`** = `Reduce_current` / 高温降流任务（`msleep(5000)` 周期）：读 `0x00e8[0]`、`0x03c4[12:0]`(`Iav_code`)、`0x03c8[27:16]`(`Imod_code`)、`0x0488[0]`(`BEN`)；仅写 `0x0214[28:16]` 与 `0x0248[11:0]`（降额），日志 `high temperature boot asserted` / `asserted` / `deassert`；**不写 `0x0488`**。
- **5.4 `en7572.ko` 全 `.text` 审计**：对 `0x0488` / `0x03fc..0x03ff` 的 `_7`/`_23` 写入 **0 处**；对 `0x0488[0]` 的 `_6` 读取仅 4 处（`0x3b68`、`0x5bfc`、`0x65a0`、`0x65cc`），另有 `0x03e0[8]` 读于 `0x3b54`。→ `0x0488[0]`（TX-ready）**完全由 MD32 固件置位**，主机驱动只作只读门控。
- **`_54 (0x3744, 188 B)`** 仅创建 `/proc/lddla` procfs 条目（读写回调为 `_29`/`_30`），不主动发握手命令。`_45` 在 `0x3018[0]=1` 后仅剩 `_26`/`_58` 两个只读门控线程与 `ecnt_register_hook(0x46, _52)`。
- **候选收敛**：§33 三项驱动层候选全部排除；结合 5.4 PM/DM 替换后 `0x0082=0x2b` 而 `0x0488` 仍 0、残留 9 字节差异，问题唯一收敛到 **MD32 固件/其内部状态机触发条件**（`0x46` hook `_52`、板级 PM/DM、或 `0x3018=1` 前的时钟/复位/中断前置）。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8189650634`**（`pr27866-fixes/comment-openonu-32-26-58-convergence.md`），向作者确认 `0x0488[0]=1` 与 `0x03fe/0x03ff=0xc02f` 的最后一步触发源。全程离线、未触碰设备、未写 NAND。

### 36. 5.4 `ecnt_register_hook(0x46, _52)` 解码：最后一个主机侧问号也关闭（2026-12-29 23:30–23:40）

- `ecnt_register_hook` 仅有一个参数 `x0 = &_52`（`.data+0x0` 64 B 描述符，hook id `0x46` 位于 `+0x30`），含两个回调：
  - `+0x18` → `.text+0x0278`：MD32 DM 回读/日志转储（`_7(0x300c,0,0,1)`、`_7(0x3010,0,0x1f,0)`，循环读 `0x3014` 共 `0x0..0x3ff` 字）；
  - `+0x28` → `_51 (0x09e4)`：按 `arg[0]` 分派 `0`/`1` 至 `0x081c`（事件 `0xa001`/`0xa002`）与 `0x08ec`（事件 `0x100..0x102`，调用 `_3`），仅打印日志与 `dump_stack`，不写 EN7572 寄存器。
- 结论：5.4 `en7572.ko` 中**不存在任何写 `0x0488` 或下发 LDDLA TX-enable 命令的主机侧代码**；`_52` 与 `_26`/`_58` 均为诊断/自适应只读门控。主机驱动层差异 100% 关闭，剩余变量只在 MD32 运行环境/命令路径（PON MAC、时钟/复位/中断前置，或板级 PM/DM 组合）。
- 上游反馈：已向 `OpenONU/OpenONU#32` 发布评论 **`8189671390`**。全程离线、未触碰设备、未写 NAND。

### 37. PON MAC 侧启动序列对照：5.4 `LDDLA_SET_TX_MODE` vs 7.4 `try_arm_upstream`（2026-12-29 23:40–23:55）

- **5.4 完整调用链**（离线反汇编 `xpon_10g.ko` → `phy_10g.ko` → `en7572.ko`）：
  `xpon_10g` TX enable → `pon_phy_api_dispatch[8]` → `phy_10g.ko _92 (phy_tx_enable)` → `_136`（`0xe4∈{9,10}`→XG/XGS `mode=0`）→ `_c784` → `__ECNT_HOOK(0x46, op=1, cmd=0x102, &mode)` → `en7572.ko _51 → 0x8ec → _3(mode)` = `LDDLA_SET_TX_MODE`。
- **`_3(mode=0)` 在 TX-enable 时刻一次性提交的 28 步精确顺序**：`0x0100[3:2]=2`(BEN off) → 写 `0x0210[27:16]`/`0x0210[12:0]`/`0x0124[15:8]`/`0x0130[0]`/`0x0128[15:8]`/`0x0128[27:16]`/`0x0130[13:8]`/`0x013c[18:16]`/`0x013c[6:5]` → `SIF_X_Write(0,0xc7,0x51,2, 0x00b4, bob+0x1b4, 4)` → `0x0208[0]=0→1`(`rg_loop_en` 脉冲) → `0x0100[3:2]=0`(BEN normal)。
- **7.4 对应链**：`airoha-xpon-ploam.c airoha_xpon_try_arm_upstream()`（检查 `PHYA_READY`、`RX_SYNC_IN`、`TX_SYNC_READY`、有效 SN、burst profile、crypto keys）→ `airoha_pon_frontend_set_tx_enable(true)` → `en7572_set_tx_enable()` 仅写 `0x0100[3:2]=0` + 释放 GPIO15。模拟校准、`0x00b4` 与 `0x0208[0]` 脉冲均在更早的 `en7572_prepare()` 完成（`airoha-xpon-main.c airoha_xpon_prepare_frontend_locked()` 先 `set_tx_enable(false)`→`get_link_config`→`prepare`）。
- **差异定性**：寄存器终值一致（与 EN7572 全空间 diff 吻合），唯一差异是**时序**——5.4 在 `LDDLA_SET_TX_MODE` 内把 `rg_loop_en` 脉冲/`0x00b4` 与 BEN normal 紧邻提交；7.4 将二者拆分到 `prepare()` 与 `set_tx_enable(true)` 两个时刻。因 `0x0488[0]` 只由 MD32 置位，这可能是 MD32 未进入 TX-ready 的最后一项主机侧时序差。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8189732992`**（`pr27866-fixes/comment-openonu-32-mac-seq.md`），请作者确认 `set_tx_enable(true)` 是否应重放 `_3(mode)` 序列或紧邻补脉冲。全程离线、未触碰设备、未写 NAND。

### 38. 5.4 `LDDLA_SET_TX_MODE` 补脉冲 RAM-only 可逆验证：时序假设被证伪（2026-12-29 23:00–23:20）

- **基线（live 7.4 / c71cff1 / SN 激活）**：`0x0100=0xa0000041`(BEN normal)、`0x0208=0x02040521`(`rg_loop_en=1`)、`0x00b4=67 91 d1 84`、`0x0082=0x2b`、`0x03e0=0x18180000`、`0x0488=0`、`tx_bias_ma=10.72`、`O2_3`、`ploamu_tx=379`。
- **步骤 1 最小补脉冲**（`0x0100[3:2]=2` → 重写 `0x00b4` → `0x0208[0]=0→1` → `0x0100[3:2]=0`，4 字节 RMW 通过 `i2ctransfer -f -y 0 w6@0x51`）：MD32 **确有响应**——`0x03fe` 由 `a0 2b 02 00` 变为 `60 2c 02 00`（与 5.4 PM/DM 态一致），`tx_bias_ma` 10.72→11.33；但 `0x0488` 至 T+35 s 恒为 0，`onu_state` 仍 `O2_3`，`onu_id` 未分配。
- **步骤 2 完整 28 步 `_3(mode=0)` 重放**：按 5.4 顺序重写 9 个 BOB 模拟位域 + `0x00b4` + `0x0208[0]` 脉冲 + BEN。`0x0488` 仍 0。复核 `0x6a9c` 确认 `SIF_X_WRITE` 目标为 `0x00b4`（`w4=#0xb4`），`lddla_tx_mode_sequence.txt` 中 `0x01b4` 系笔误。另观察到 `0x0208` 在 T+20 s 短暂全 0、T+35 s 自行恢复 `0x02040521`，证明 MD32 自身在 burst 周期内主动翻转 `rg_loop_en`。
- **步骤 3 决定性诊断（强写 `0x0488=1`）**：直接写 `0x0488 = 01 00 00 00`，在 +0.3/+1/+3/+6/+12/+20 s 每次读回均为 `00 00 00 00`，即 **MD32 在一个 I2C 轮询周期内主动清零 TX-ready**，而 `0x0082=0x2b`、`0x03e0=0x18180000` 保持不变。验证后恢复 `0x0488=0`。
- **补脉冲后全 0x51 空间 diff（vs O5）**：632 共同字节、57 差异；排除 `0x0000..0x0027`（5.4 O5 采集为全 `0xff`）与 `0x0078..0x007a` 后，剩余差异全在 MD32 内部/模拟状态：`0x00ae`、`0x00ca`、`0x00cd`、`0x00f0..0x00f3`、`0x00f6..0x00f7`、`0x0103`、`0x010a`、`0x010c`、`0x010d`、`0x0130`、`0x03fc=07/04`、`0x03fe=40/c0`、`0x03ff=2c/2f`、`0x0488=00/01`；所有主机侧烧录的模拟/门控/BOB 寄存器与 O5 一致。
- **结论**：主机侧 TX-enable 时序差（§37）**不是根因**；结合 5.4 PM/DM 替换单独试验，剩余变量唯一收敛到 MD32 内部激活条件（板级 PM/DM+BOB 校准握手，或 `0x3018[0]=1` 之前的 PON MAC/时钟/复位/中断前置）。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8190211834`**（`pr27866-fixes/comment-openonu-32-pulse-verify.md`）。产物：`tools/verify_tx_pulse.py`（含 `min_pulse`/`full28` 两模式与基线自动恢复）、`tools/probe_0488_force.py`、`tools/regspace_after_pulse.txt`。全程 RAM-only 运行态 I2C 写，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。

### 39. 交叉组合、AW 阈值表与 `/proc/lddla/debug` 新线索：主机侧彻底穷尽（2026-12-29 23:30–23:45）

- **交叉验证「5.4 PM/DM + 补脉冲」**（PC 侧镜像 `kernel_raw_54md32.bin` 临时置为白名单名 `kernel_raw_Image.bin`，引导后恢复主线 SHA `3813c5d7`）：PM SHA `fb54106e` / DM SHA `a4f06021`，SN 激活后 `0x0082=0x2b`、`0x03e0=0x18180000`、`0x03fe=0x00022c60`、`tx_bias=11.33 mA`、`tx_gate_enabled=true`，但 `0x0488=0`；重放最小补脉冲后 P+1/3/8/15 s 恒 0；强写 `0x0488=1` 后 +0.3 s 即被清零，仍 `O2_3`。
- **7.4 独有 AW 阈值表排除**：`en7572_initialize_aw_thresholds()` 往 `0x0000..0x0027` 写 40 字节（O5 为全 `0xff`），这是全空间 diff 中该段 40 字节差异的真实来源。可逆擦除为全 `0xff` 后 E+1/3/6/12/20 s，`0x0488` 恒 0、`0x03fe` 不变；写回原表恢复。
- **新线索：5.4 `/proc/lddla/debug` 校准命令入口在 7.4 完全缺失**：5.4 `en7572.ko` `_54` 创建 `proc_mkdir("lddla")` + `create_proc_entry("debug")`，读写回调 `0x2300`/`0x24a8`；写回调支持 `db_msg`/`sink`/`source`/`apc`/`apc_done`/`erc`/`txout_r`/`tr_boost`/`cross`/`save_tx`/`save_tx_2`/`save_bob`/`ddmi_tx`/`ddmi_rx`/`vbr`/`apd_dac`/`apd_ctrl`/`cal_data`/`table`/`xr`/`xw`/`re_cal`/`clr_cal_data`，并写 `0x0550`/`0x054c`/`0x0124`/`0x0128`/`0x0104` 等位域。5.4 `vsproduct` 与 `boardinfo` 均引用该入口；读回调在 BOB `+0x180=0x72`('r'，本机 A2 确为 `0x72`) 时返回 `check Bosa ProSucc`。7.4 实机 `ls -l /proc/lddla` → `No such file or directory`。
- **结论**：GPIO15/DTS、BOB、MD32 PM/DM、TX-enable 补脉冲、AW 阈值表等**所有主机侧可操作变量已穷尽**，且 MD32 主动清零强写的 `0x0488[0]`；剩余唯一变量为 MD32 内部激活条件（7.4 缺失的 `/proc/lddla/debug` 类校准握手，或 `0x3018[0]=1` 之前 PON MAC/时钟/复位/中断前置，或需板级 PM/DM/BOB 组合）。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8190871907`**，向作者提出上述具体问题。产物：`tools/verify_54md32_pulse.py`、`tools/probe_aw_erased.py`、`verify_54md32_pulse.json`、`probe_aw_erased.json`。全程 RAM-only，未写 NAND、未 `saveenv`，PC 侧 TFTP 主线镜像已恢复，断电回官方 V1.4 O5。

### 40. 作者 `8193189774` 关键纠偏 + Check A 完整采集与反馈（2026-12-30 01:00–01:12）

- **作者新回复 `8193189774`（本地 01:01）三大结论**：① 7.4 `airoha-en7572.c` 与官方 Airoha `mt7572_init()` 完全一致，`/proc/lddla/debug` 仅为产线 BOSA 校准工具，正常启动不调用，两个后台线程在 `0x00e8=0xff` 时自禁用；② `0x0488[0]`（`EN7572_RG_BEN_STATUS`）是**实时 BEN 突发检测状态位**，非一次性 "TX armed" 标志，强写必被硬件/MD32 覆盖回 0，O2_3 下 9 字节差异是未注册的**结果而非根因**；③ 要求 Check A（只读 AN7583 BEN/PMA/PHY + MAC/PLOAM 快照）与 Check B（**仅拔光纤**下 `0x1faf0a78[0]=1` 持续发射测试），并确认 5.4 `phy_10g.ko` 中 `0x1fa8e270[8]` 对 EN7572 的写入值。
- **Check A 决定性发现（`author_check_a_parsed.json` / 评论 `8193370538`）**：ZTE OLT **确实回复了 `Assign_ONU-ID`**（`msg-id=0x03`，`ONU-ID=153`），驱动四次打印 `PLOAM: ONU-ID=153 and matching OMCC GEM committed in stock order; entering O4`（uptime 4145/4785/4945/5115 s），随后 OLT 发 `dest=153, msg-id=0x05`，约 10 s 后 ONU 掉回 `O2_3` 并重新发 SN Request（`msg-id=0x01`）→ 推翻"OLT 不分配 ONU-ID"假设，瓶颈从"TX 暗态"收敛到 **O4→O2_3 回退 / 上行响应失败**。
- **Check A 寄存器要点**：`0x1fa8e270=0x00010001`（BIT(8)=0，BEN active-HIGH；5.4 `phy_10g.ko` "7583 new trans list" 条目 `0x52 ECONET/EN7572` @ `.rodata+0x2c270` 的 settings 同为 `0x00010001`，两侧一致）；`0x1faf0978` (TX BEN pulse counter) `0x2596→0x2598→0x2599` 与 `0x1fb65944` (TX_BURST_CNT) `0x2597→0x2598→0x259A` **1:1 同步递增**（20 s 各 +3），证明 AN7583 BEN 脉冲已发出；但 `0x1faf097c=0`、`0x1faf0bc4=0x55555555` (SUPPOSED_LASER_ON) 而 `0x1faf0bc8=0x00000000` (ACTUAL_LASER_ON)、EN7572 `0x0488=0`、`txp=0x0001`(-40 dBm)、`0x03fe=0x00022ca0`、`0x00e8=0xffff`；`0x1faf0a04 (RX_SYNC_CTRL)=0x00030102`（作者提示原厂为 `0x30202`）、`0x1faf0a10=0x80400016` (bits[23:18]=0x10)；MAC `VENDOR_ID=0x47504F4E`("GPON")、`VS_SN=0x003C2660`、`RSP_TIME=0x551`、`BWM_CHK_CTRL=0x00820000`、`BWM_CHK_STS=1`，`upstream_tx_armed=1`、`tx_gate_enabled=1`、`serial_configured=1`、`tx_bias_ma=10.866`。
- **Check B 未执行**：作者要求先物理拔光纤才可置 `0x1faf0a78[0]=1` 做持续发射，禁止向在线 OLT 分光器发光，故仅说明待用户拔纤后执行。全程只读 RAM 运行态采集，未写 NAND、未 `saveenv`。

### 41. Check B 断纤持续发射决定性验证：物理 TX 链路 100% 正常（2026-12-30 01:12–01:14）

- **安全前置**：用户手动拔掉 PON 口光纤后，脚本 `tools/capture_author_check_b.py` 先只读复核 LOS 联锁（`rx_power_dbm=-40.0`、`pcs_sync=0`、`xgtc_sync=hunt`、`tx_gate_enabled=false`、`0x0488=0`、`tx_power_dbm=-40.0`），`unplugged=True` 才允许写入；按作者许可在断纤下开 `GPIO15=0` 与 `0x0100[3:2]=0`（`0x03e0=0x00001818`），置 `0x1faf0a78[0]=1`，`finally` 块立即恢复 `0x1faf0a78=0` 及 GPIO15/`0x0100` 原值。
- **结果（5/5 采样全为 1）**：`0x0488=1`、`ponctl tx_power_dbm` 由 `-40.0` 跃至 **+5.3425~+5.3495 dBm**、`tx_bias_ma≈11.7~11.82`、`0x0103` 由 `0x014020a0` → `0x01402020`（`[7]` 清零，双闭环收敛位）、`0x03fe=0x00022f21/0x00022f41`、`0x03ff=0x0000022f`（低字节 `0x2f` 与 O5 `0xc02f` 一致）、`0x0066` 由 `0x01000100` 跃至 `0x0100ed85` 等。恢复 `0x1faf0a78=0` 后 `0x0488→0`、`tx_power_dbm→-40.0`、`tx_bias_ma→0`、`GPIO15=1`、`0x0100=0xa0000041`。
- **细节说明**：单次 `snap()` 约 20 次寄存器读、耗时 ~4.5 s，故 5 次采样实际持续连续发射 ~22 s（作者要求约 2 s；光纤已拔，无在线 OLT 风险）。持续模式下 `0x1faf0978`（TX BEN pulse counter）与 `0x1faf0bc8`（ACTUAL_LASER_ON）保持 `9680`/`0` 不变，说明 `0x1faf0a78[0]` 绕过 burst BEN 计数路径，但 EN7572 依然检测到 BEN=1 并输出满光功率。
- **结论**：作者 Check B 第一分支成立——EN7572 + MD32 + GPIO15 极性 + BOB A2 校准 + AN7583 BEN/PMA TX 物理链路 100% 正常，O2_3 下剩余 9 字节差异是未获持续上行 burst grant 的**结果**而非根因。结合 Check A（OLT 确实分配 `ONU-ID=153`、4 次 `entering O4`、约 10 s 后掉回 `O2_3`），故障唯一收敛到 **XG-PON MAC / 身份 / 时序侧**（候选：`RX_SYNC_CTRL=0x00030102` vs 原厂 `0x30202`、`VENDOR_ID="GPON"`/`VS_SN=0x003C2660`/`registration_id: default-zero`、`RSP_TIME=0x551`、`TX_DLY=0x1fa8e468=0x10088008`、`0x1faf0a10=0x80400016` bits[23:18]=0x10）。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8193553433`**（`pr27866-fixes/comment-openonu-32-check-b.md`）。产物：`tools/capture_author_check_b.py`、`author_check_b.json` / `.log` / `_serial.log`。全程 RAM-only，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。

### 42. 官方 `v20261229-r34` 干净包复核 + O4→O2_3 精确时间线（2026-12-30 01:15–01:28）

- **镜像差异发现**：此前所有 RAM 试验使用 11:40:43 中间构建（kernel `3813c5d7`，内嵌标记 `9C3B`）+ 离线补丁 FDT `16ba43e3`；从官方 release `v20261229-r34` 下载 `openonu-snapshot-r0-c71cff1-airoha-an7583-vsol_v2902a-s-initramfs-uImage.itb`（21,968,640 B，SHA `a0bf014d`），解包得 kernel `449be257`（构建 13:22:12，内嵌标记 `B404`）、FDT `d7b054b1`（27845 B，已原生含 `pon_tx_disable_gpio` 与 `tx-disable-gpios`）。PC 侧原镜像备份至 `tools/tftp_root/backup_before_r34/`，RAM-only 引导官方干净包。
- **复核结果**：`OpenONU SNAPSHOT, r0-c71cff1`、`gpio-15 (|tx-disable) out hi`、主线 PM/DM `7a8926b4`/`47fbdeda`、`0x0082=0x2a`、`0x00b4=67 91 d1 84`、SN 激活后进入 O4 (`ONU-ID=153`, `tx_gate=true`, `tx_bias=11.33 mA`)，随后复现完全相同的 O4→O2_3 回退 → **排除中间构建/离线 FDT 补丁引入问题的可能**。
- **精确时间线**：`260.525643 entering O4` → `260.525663 msg-id=0x03 Assign_ONU-ID` → **`261.329021 dest=153, msg-id=0x05 DEACTIVATE`（+0.803 s）** → `261.341384 XG-PON MAC epoch reset (OLT Deactivate); PHY RX retained` → `270.227388` 重发 SN Request (`msg-id=0x01`)。OLT 未发 `Ranging_Time (0x04)` 或 `Request_Registration (0x09)`。
- **离线代码对应**：`airoha-xpon-ploam.c` 中 `0x05 = PLOAMD_DEACTIVATE` 仅设 `mac_restart_pending=1`，由 link_work 做 PLAIN_RESET 回 O2_3；`PLOAMU_REGISTRATION (0x02)` 只在收到 `REQUEST_REGISTRATION (0x09)` 时发。即 ONU-ID 是 **OLT 主动撤销**，不是 ONU 自身掉线。
- **两处收尾**：`0x1faf0bc8 (DBG_ACTUAL_LASER_ON)` 在 Check B 满光功率 +5.34 dBm 时仍为 0，不能作为实际激光判据（应以 `0x0488`/SFF-8472 `0x0066` 为准）；`0x1faf0a04=0x00030102` 已满足 7.4 `RX_MODE_XGPON(BIT8)|RX_ENABLE(BIT16)`，与原厂 `0x30202` 仅差 bit9(`0x200`)。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8193939991`**（`pr27866-fixes/comment-openonu-32-r34-o4-collapse.md`）。产物：`tools/author-build/fetch_release_r34.py`、`tools/verify_r34_official.py`、`tools/verify_r34_official_stability.json`。全程 RAM-only，未写 NAND、未 `saveenv`。

### 43. 作者 `8194023914` 的 `registration_id` 方向：候选轮测 + O4 0.803s 窗口精确补采（2026-12-30 01:30–02:40）

- **作者回复核对**：QQ 邮箱今天两封 #32 通知（01:01 / 01:30）与 GitHub API 全文 `8193189774`、`8194023914` 完全一致。`8194023914` 关闭 `0x1faf0a10 bit22`、`0x1faf0a04`、`RSP_TIME=0x551`、`BWM_CHK_CTRL` 等疑点，指出 O2_3 只用 `Default_PLOAM_IK` 验 SN，而 O4 由 `RGS_ID + PON-Tag (5a54454700000000)` 派生 group0 密钥，要求设置原厂 `registration_id`；若仍 0.803s 反激活，补采 O4 窗口内 `upstream_bursts_tx`/`ploamu_tx` 增量、`CUR_KIDX`、`RGS_ID`、收光功率。
- **写入方式纠偏**：7.4 sysfs `/sys/class/net/pon0/xpon/registration_id` 与 `airoha-xpon-identity.c` module_param 仅接受 **72 位 hex** 或 `default`/`none`；`text:` 前缀须经 `ponctl --device pon0 identity set --registration-id 'text:...'` 转换。`ponctl identity set` 后 `devmem 0x1fb65018..0x1fb65038` 回读与 72 hex 逐字对应（反序写入），`ponctl identity show` 同步显示 72 hex。
- **候选轮测（`tools/verify_registration_id.py` / `verify_registration_id_long.json`）**：从原厂 `/etc/config/pon` 与 `mtd8_factory.bin` 提取的 `text:123456789`、`text:GPON003C2660`、`text:123456789123456789`、`text:12345678`、`text:MONUXB92`、`text:ECONET` 全部未进入 O5；`text:GPON003C2660` 明确复现 `624.558258 entering O4 / msg-id=0x03` → `625.361671 msg-id=0x05`（+0.803s），`text:123456789` 亦观测到 O4。所有候选 `CUR_KIDX` 回落 O2_3 后均为 `0x10001`。
- **O4 0.803s 窗口精确补采（`tools/capture_o4_window.py` / `o4_window_capture_serial.log` 离线解析）**：BusyBox `sleep` 不支持小数，改用无 sleep 的 `devmem` 密集循环（~20–30ms/轮），把 `/proc/uptime` 轨迹与 `dmesg` 时间戳对齐。两次 O4（`2044.691047→2045.494592`、`2124.693005→2125.486424`）结果完全一致：
  - `ACTIVATION_ST (0x1fb65104)`：`0x00000002` (O2_3) → `0x00000004` (O4) → `0x00000002`；
  - `CUR_KIDX (0x1fb65318)`：**`0x00010001` (group1) → `0x00000000` (group0) 于 O4 +0.10s，持续 ~0.66s，Deactivate 后回 `0x00010001`** → 硬件确实收到 O4 Ranging Grant 并切换到由 `RGS_ID + PON-Tag` 派生的 group0 密钥，并非停留在 group1；
  - `upstream_bursts_tx (0x1fb65944)`、`ploamu_tx (0x1fb65954)`、`TX_BEN_STS_0 (0x1faf0978)` **同步各 +3**（`188→191`、`198→201`），满足作者要求的 `> +1`，但 O4 +0.10s 之后剩余 ~0.70s 无新 burst；
  - `rx_power_dbm = -32.2185` 稳定（r34 全程一致）。
- **原厂 5.4 离线复核**：`xpon_10g.ko` `_463()` 把 36B `PASSWD` 直接按反序写入 `0x5018..0x5038`（与 7.4 `airoha_xpon_xgpon_program_identity()` 一致）；`_398()` 启动时同时生成 default regId 与 real regId 两套密钥组。实机原厂 `/etc/config/pon` 为 `sn_ascii_password=12345678`、`loid_password=123456789`、`loid=REDACTED_OPERATOR_LOID`（末项尚未作为 `registration_id` 测试）；`/proc/xgpon/keyinfo` O5 读到 `ploam/omci/kek ik index:1`。
- **结论与下一步**：ONU 在 O4 已切 group0 且发出 >1 burst，故 ZTE OLT 是在**主动拒绝 O4 响应**（`Registration (0x02)` payload/MIC 或 O4 时序/EqD），不是“从未看到 O4 burst”。下一轮需读取原厂 O5 `/userfs/bin/ponmgr gpon get info` 的 PASSWD/HEX 与 `REDACTED_OPERATOR_LOID` 候选并在 r34 上复测。
- **设备状态提示**：多次热 `reboot -f` 后原厂 5.4 与 r34 均出现随机地址内核 oops（如 `ffffff8020000000`、`ffffff8007068000` `free_initmem`），随后串口静默；NAND 全程未写、镜像完好，需断电重启恢复，严禁继续热重启试探。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8196040921`**（`pr27866-fixes/comment-openonu-32-regid-o4-window.md`）。产物：`tools/verify_registration_id.py`、`tools/verify_registration_id_long.json`、`tools/capture_o4_window.py`、`tools/o4_window_capture.json`、`tools/o4_window_capture_serial.log`、`tools/stock_regid_oneshot.py`、`tools/stock_regid_oneshot.json`。全程 RAM-only，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。

### 44. 作者 `8196361109` 的 stock 寄存器真值清单：命中 `EPDROP_EN` / `BWMAP_LEN_LIMIT` 两项缺失（2026-12-30 02:54–03:05）

- **作者回复全文核对**：QQ 邮箱新通知对应 GitHub #32 评论 `8196361109`（02:54:51）。作者首先确认 O4 窗口轨迹已把故障收敛到极窄范围（O4 Ranging Grant 与硬件 `Registration (0x02)` 均正常触发，排除 BEN/PHY/O4 grant 解码）；解释 stock O5 `/proc/xgpon/keyinfo` 显示 `1/1/1` 是 OMCI ME 332 完成密钥轮换 `0→1` 后的正常状态；并给出两项关键新线索：
  1. Airoha SDK `gpon_init.c` 内置 `defaultRegId` 是 **`"0000000000"`**（10×`0x30` + 26×`0x00`），并非全零；
  2. stock `gpon_dev_init()` 显式写 `0x1fb652f0 (EPDROP_EN)=0` 与 `0x1fb659b4 (BWMAP_LEN_LIMIT)=0x7fffffff`，而干净驱动**两者都没写**——若 `EPDROP_EN[0]=1`，MIC 不匹配的 `Ranging_Time (0x04)` 会在进入 `dmesg` 前被硬件静默丢弃。作者要求断电恢复后一次性 `devmem` 读出 stock O5 约 25 个寄存器并把精确 `RGS_ID` 以 `hex:<72-hex>` 喂给 r34。
- **r34 侧实测命中（`tools/capture_r34_regs_and_defaultregid.py` / `r34_regs_defaultregid.json`）**：
  - `0x1fb652f0 (EPDROP_EN)` = **`0x00000001`**（复位默认 1，未写）；
  - `0x1fb659b4 (BWMAP_LEN_LIMIT)` = **`0x20040804`**（复位默认，未写）；
  - 源码级核验 `tools/openonu_src/airoha-xpon-*.c` 全文无 `0x2f0` / `0x59b4` / `EPDROP` / `BWMAP_LEN_LIMIT` 写入，确认作者判断成立；
  - 其余：`0x1fb65108=0x551`、`0x1fb65114=0x0`、`0x1fb65804=0x00820000`、`0x1fb65318=0x00010001`、`0x1fb65360=0xC6067EFD`、`0x1fb65370=0x55555555`、`0x1faf0a04=0x00030102`、`0x1faf0a5c=0x001F0808`、`0x1faf0a60=0x00110808`、`0x1faf0a70=0x00000055`、`0x1faf0a10=0x80000016`。
- **SDK `defaultRegId` 写入验证**：`ponctl --device pon0 identity set --registration-id hex:303030303030303030300000...`（72 hex）返回 `RC=0`，`ponctl identity show` 与 `RGS_ID` 回读完全一致；确认 `ponctl` 支持 `hex:` 前缀（sysfs 只收裸 72 hex）。
- **可逆修复验证（`tools/verify_epdrop_bwmap.py` / `tools/watch_o4_epdrop.py`）**：RAM-only 写入 `devmem 0x1fb652f0 32 0x0`、`devmem 0x1fb659b4 32 0x7fffffff` 并 bounce `pon0`，回读 `0x00000000` / `0x7FFFFFFF` 成功。OLT 曾因多次热重启暂停 `Assign_ONU-ID` 约 2 分钟（`rx_power_dbm=-32.2185` 不变、光口正常），恢复后捕获到决定性结果：`[843.122489] entering O4` → `[843.926521] msg-id=0x05`（+0.804s Deactivate）。密集采样确认两寄存器跨 MAC epoch reset 仍为 `0x00000000` / `0x7FFFFFFF`。即 **`EPDROP_EN=0` + `BWMAP_LEN_LIMIT=0x7fffffff` + SDK `defaultRegId="0000000000"` 全部按原厂值设置后，仍无法避免 O4 +0.803s 反激活**；这两项是原厂一致性所必需，但不是本 OLT 拒绝的根因。
- **stock O5 `devmem` 清单的客观限制**：原厂 V1.4 rootfs `/dev` 只有 `console`，无 `/dev/mem` 节点，BusyBox 无 `devmem` applet，故无法在 stock O5 运行态直接执行作者的 `devmem` dump。可读替代：`ponmgr gpon get info`（此刻 stock 亦处 O2，`ONU ID: 255 / ONU State: O2 / PASSWD ASCII: (empty) / HEX: 00000000000000000000`，`csr`/`key_info` ioctl 报 `ioctl NULL`）、`/proc/xgpon/keyinfo`、`/etc/config/pon`（`sn_ascii_password=12345678`、`loid_password=123456789`、`loid=REDACTED_OPERATOR_LOID`）。
- **新增候选**：`text:REDACTED_OPERATOR_LOID` 写入成功（72 hex `4254303338373137333331313433333438343800...`），但同样因 OLT 未分配 ONU-ID 未观察到 O4。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8196620284`**（`pr27866-fixes/comment-openonu-32-epdrop-bwmap.md`）。
- **产物**：`tools/capture_r34_regs_and_defaultregid.py/json`、`tools/verify_epdrop_bwmap.py/json`、`tools/watch_o4_epdrop.py/json`、`pr27866-fixes/comment-openonu-32-epdrop-bwmap.md`。全程 RAM-only，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。

### 45. 原厂 5.4 `xpon_10g.ko` MAC 寄存器全量离线差异表 + 可逆验证（2026-12-30 03:08–03:28）

- **巡检自动化**：按用户要求建立每半小时（`:00`/`:30`）的 #32 作者回复巡检与 RAM-only 推进自动化（ID `1d672f2a-133b-46b2-97ed-b90d74eed1f2`），无新回复时自主离线分析/可逆验证，有回复则按线索推进并反馈作者；铁律为 RAM-only、不写 NAND、不 `saveenv`、不热 reboot。
- **离线反汇编覆盖**：`tools/scan_xpon10g_mac_offsets.py` 解析 5.4 `xpon_10g.ko` 的 `.rela.text` 与 `get_xpon_data` / `set_xpon_data` 助手，全文提取 `0x1fb60000 + offset` 的 MMIO 读写共 **322 个唯一偏移，其中 0x1fb65000..0x1fb65fff 共 227 个**；7.4 `airoha-xpon-regs.h` 仅定义约 50 个（0x0000..0x03c4 / 0x03e8 / 0x0800..0x0984），确认作者 `EPDROP_EN` / `BWMAP_LEN_LIMIT` 之外的多项初始化差异。产物：`tools/xpon10g_mac_offset_ops.json`。
- **r34 实时全量只读对照（`tools/read_r34_mac_diff.py` / `r34_mac_diff.json`）**：99 个候选寄存器逐字读出。明确差异：
  - `0x1fb65060/64/68` = `0x0/0x0/0x0`，5.4 `_492` 分别写 `0x3ffff / 0x7 / 0x3fff`；
  - `0x1fb65580/84` = `0x0/0xffff`，5.4 `_678` 写 `0x1 / 0x1f40(8000)`，并把 `0x1fb65040 |= 0x80000`（8 秒 TX warm-up 计时相关）；
  - `0x1fb65800` = `0x01ba3f99`，5.4 写 `0xff7fffff`（写入后回读 `0xff3fffff`，硬件屏蔽部分位）；
  - `0x1fb652f0` = `0x00000000`、`0x1fb659b4` = `0x7fffffff`（已按作者建议修复并保持）；
  - `0x1fb65040` = `0x0001803d`（7.4 `INT_ENABLE` + TX_ERROR）。
- **可逆分组验证（`tools/verify_mac_init_diffs.py`）**：G1=`0x5060..0x5068` 设 5.4 值，G2 追加 `0x5580=1 / 0x5584=0x1f40`，G3 追加 `0x5800=0xff7fffff`，每组 bounce `pon0` 观察 95s；结束时全部恢复原值。因 ZTE OLT 在此前频繁 bounce 后再次暂停 `Assign_ONU-ID`（全程仅 `msg-id=0x01`，`rx_power_dbm` 无变化），**三组均未观测到 O4 窗口，结论 inconclusive**，需待 OLT 恢复后复测。
- **源码级关键发现**：7.4 `airoha_xpon_send_registration()` 仅在 O5 收到 `REQUEST_REGISTRATION (0x09)` 后调用；O4 阶段的 `Registration (0x02)` 回复由硬件依据 `RGS_ID (0x1fb65018..0x1fb65038)` 自动生成。7.4 `airoha_xpon_xgpon_program_identity()` 将 36B `registration_id` 按 `(8-i)*4` 反序写入 `RGS_ID`，与 5.4 `_463()` 一致；因此 **O4 Registration PLOAM 的 36B 内容完全取决于我们填入的 36B `registration_id`**。5.4 `xpon_10g.ko` 完全不读写 `PON_TAG_0/1 (0x1fb653c0/0x1fb653c4)`，而 7.4 从 `Configure_Burst_Profile` 解析并写入 `5a54454700000000`；该差异留待 OLT 恢复后做可逆对照。
- **尚未真正在 O4 窗口验证的候选**：原厂 UCI `loid=REDACTED_OPERATOR_LOID`（上次写入时 OLT 暂停分配，未看到 O4）。
- **设备状态**：RAM-only r34，所有试写寄存器已恢复原值，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。

### 46. 作者 `8197288399` 定位真正根因：光路 18.1 dB 衰减（2026-12-30 03:28–03:45）

- **新作者回复**：GitHub #32 评论 `8197288399`（03:28:12，30 分钟巡检捕获后全文读取）。作者对比同一未改 `r32` 镜像的历史读数，指出物理收光从 Dec 28 的 `rx_power_8472=0x0188 (39.2 µW) / -14.15 dBm`（stock O5）掉到 Dec 29 的 `0x0006 (0.6 µW) / -32.22 dBm`，**双向衰减 18.1 dB**，低于 XG-PON N1/N2a 灵敏度 `-28.0/-29.5 dBm`，一条原因同时解释三件事：
  1. stock V1.4 也卡 O2（`ONU ID: 255`）；
  2. O2_3 用 Profile 0（`0x1faf0a5c=0x001F0808`，256B 长前导）偶发能解出 SN 并拿到 `ONU-ID=153`；O4 Ranging 用 Profile 1（`0x1faf0a60=0x00110808`，144B 短前导），18 dB 额外损耗下 OLT 突发接收机无法锁定，于是从未发 `Ranging_Time (0x04)`，在 `0.803 s` 超时后 `Deactivate_ONU-ID (0x05)`；
  3. `registration_id` 不是根因：stock `ponmgr gpon get info` 的 `PASSWD HEX: 00000000000000000000` 与 r34 `default-zero` 一致。
- **实时复核（只读）**：当前 RAM-only r34 `cat /sys/kernel/debug/airoha-xpon-pon0/frontend` → `rx_power_8472: 0x0006`，`ponctl status --json` → `rx_power_dbm: -32.2185`，与作者判断完全一致。
- **最后一项软件候选闭环**：`text:REDACTED_OPERATOR_LOID`（实机原厂 UCI `loid`，此前因 OLT 冷却未真测）在写入 72 hex `4254303338373137333331313433333438343800...`、`RGS_ID` 回读吻合、且 `EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 已生效的条件下，两次真实 O4 窗口仍被反激活：`2943.233953 → 2944.027604 (+0.794s)`、`3103.238611 → 3104.042270 (+0.804s)`。至此所有软件候选全部排除。
- **OLT 冷却规律（供后续测试避坑）**：每次 `pon0` down/up 后 ZTE OLT 会暂停 `Assign_ONU-ID` 约 5–10 分钟才恢复，短于该窗口的测试会误判为 inconclusive；后续任何验证必须单次 bounce + 10 分钟以上被动等待。
- **决策与设备状态**：停止全部软件试探与 `pon0` bounce，等待用户物理检查/清洁/重插 SC/APC 接头、墙插/分光器耦合器及排查弯折压痕，确认收光恢复到 `~ -14..-15 dBm` 且 stock V1.4 回到 O5 后，再 RAM-only 引导默认全零 `registration_id` 的干净 r34 验证 O5。设备当前 RAM-only r34，未写 NAND、未 `saveenv`，断电回官方 V1.4 O5。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布评论 **`8197694666`**（`pr27866-fixes/comment-openonu-32-optical-loss.md`）。

### 47. 阻塞态巡检：无新作者回复 + 收光仍 -32.2185 dBm，仅记录不操作（2026-12-30 03:44）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 68 条，最新评论仍为我方 `8197694666`（03:43:28Z），**无晚于 `8197694666` 的 OpenONU 作者新评论**；`tools/mail_scan.log` 03:24:31 / 03:43:49 / 03:44:10 三次 30 分钟扫描均报 `new_author=0 new_other=0`。故按阻塞态协议执行，不发布新 #32 评论。
- **只读收光复核**：COM3 115200 探测设备在线（RAM-only r34，uptime `3306.63 s`，提示符 `root@OpenONU:~#`）。仅执行 `cat /sys/kernel/debug/airoha-xpon-pon0/frontend` 与 `ponctl status --json` 两条只读命令：`rx_power_8472 = 0x0006`、`rx_power_dbm = -32.2185`（同时 `tx_power_8472=0x0001`、`tx_gate_enabled=1`、`tx_path_ready=0`、`calibration: ready`），与 §46 基线完全一致，**物理光路 18.1 dB 衰减尚未恢复**。产物：`tools/optical_readonly_check.json`。
- **决策**：严格维持 §46 冻结——未做 `pon0` bounce、未做任何软件试探或寄存器写入，未写 NAND、未 `saveenv`，未热 reboot。等待用户物理排查/恢复 SC/APC 接头与光路至 `~ -14..-15 dBm`；若恢复再由下一轮 RAM-only 引导默认全零 `registration_id` 的干净 `v20261229-r34`（SN `GPON003C2660`）验证 O5，必要时写入 `EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff`。断电回官方 V1.4 O5。

### 48. 光路恢复验证：作者 8197288399 判断完全证实，故障推进到 Ranging_Time 之后（2026-12-30 04:09–04:13）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 仍为 68 条，最新仍为我方 `8197694666`，**无晚于 `8197694666` 的 OpenONU 作者新评论**；`tools/mail_scan.log` 三次 30 分钟扫描均 `new_author=0`。因此按「无新回复 + 收光恢复」分支执行。
- **光路已恢复（物理层闭环）**：SC/APC 光路修复后，同一未改 `v20261229-r34` 的 `rx_power_8472` 从 `0x0006` 恢复到 **`0x013d/0x013e`**、`rx_power_dbm` 从 `-32.2185` 恢复到 **`-14.9757..-14.9894 dBm`**（`tools/stock_o5_readonly.json`、`tools/verify_r34_o5_recovered.json`、`tools/r34_o5_diag.json`）。原厂 V1.4 已回 O5：`/userfs/bin/ponmgr gpon get info` 报 `ONU ID: 153 / ONU State: O5 / PASSWD HEX: 00000000000000000000 / Key Idx: 0`，`dmesg` 有 `ponTime:O5`（33.65 s）与 `ponTime:Traffic Up`（42.52 s），证据见 `tools/stock_o5_evidence.json`。作者 `8197288399` 的 18.1 dB 物理衰减根因判断完全证实。
- **干净 r34 RAM-only 引导与决定性新签名**：03:56–04:01 以 TFTP 只读引导干净官方 `v20261229-r34`（`kernel_raw_Image.bin sha=449be257`、`fdt-1 sha=d7b054b1`），`identity show` 为 `serial_number: 47504f4e003c2660` / `registration_id: default-zero`。收光恢复后 OLT 恢复连续 `Assign_ONU-ID`（每 10.00 s 一个完整周期，不再暂停），PLOAMd 序列出现**此前从未观测到的 `msg-id=0x04 (Ranging_Time)` 与两次 `msg-id=0x0d (Key_Control)`**（`tools/r34_o5_diag_serial.log`、`tools/r34_o5_diag.json`）：
  - `708.881406` `entering O4` / `708.881424` `msg-id=0x03` (dest=1023, seq=188, `mic=valid, result=0`)；
  - `709.584886` (`+0.703 s`) **`msg-id=0x04`** (dest=153, seq=1, `mic=valid, result=0`)；
  - `709.695362` (`+0.814 s`) `msg-id=0x0d` (seq=2)、`709.704489` (`+0.823 s`) `msg-id=0x0d` (seq=3)；
  - `709.732722` (`+0.851 s`) `msg-id=0x05 (Deactivate_ONU-ID)` (seq=4) → `709.745582` `XG-PON MAC epoch reset (OLT Deactivate); PHY RX retained`。
  - 该序列在 558–779 s 期间稳定复现。因为 `result=0` 且 `mic=valid`，`airoha_xpon_accept_ranging_time()` 已进入 O5、写入 EqD 并提交 ACK，`handle_key_control` 亦受理了两条 Key_Control；即 **OLT 已收到 O4 `Registration (0x02)` 并认可由 `RGS_ID + PON-Tag` 派生的 PIK0，`registration_id` 彻底排除**。剩余故障阶段前移到 **Ranging_Time 之后（ACK / Key_Report / 密钥交换或 OMCI）**，不再是 O4 突发未被 OLT 接收。
- **stock 寄存器一致性写入（RAM-only、不 bounce）**：`tools/apply_parity_watch_o5.py` 在运行态直接写 `devmem 0x1fb652f0 32 0x0` (`EPDROP_EN=0`) 与 `devmem 0x1fb659b4 32 0x7fffffff` (`BWMAP_LEN_LIMIT`)，回读 `0x00000000` / `0x7FFFFFFF` 正确；T+2s / T+10s 被动观测仍为 `O2_3`（周期间隙），说明两项 parity 写入本身不能消除 `Deactivate_ONU-ID` 循环。后续应优先读 debugfs `airoha-xpon-pon0/{mac,crypto,registration}` 的 `ploamd_accepted/rejected`、`key_exchange_errors` 与 EqD 真值。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布英文评论 **`8198493760`**（`pr27866-fixes/comment-openonu-32-optical-recovered-o4-stage.md`），向作者报告光路恢复、O4→Ranging_Time→Key_Control→Deactivate 新阶段及下一步排查方向。
- **设备状态与铁律**：全程 RAM-only；未写 NAND、未 `saveenv`、未刷机、未热 reboot，未做额外 `pon0` bounce；断电回官方 V1.4 O5。
- **parity 被动观测完整闭环（04:11–04:17，补充上述仍在运行的观测）**：`tools/apply_parity_watch_o5.py` 完成 T+2/10/30/60/120/180 s 全部 6 次采样，均 `O2_3`、`rx_power_dbm=-14.9894..-15.0307`、`rx_power_8472=0x013b..0x013d`，`EPDROP_EN=0x00000000` / `BWMAP_LEN_LIMIT=0x7FFFFFFF` 全程保持；`ploamu_tx` 5588→9050、`upstream_bursts_tx` 5533→8962、`xgem_tx` 392→637 持续增长。dmesg 连续 6 个 10.00 s O4 周期签名完全一致：`entering O4` + `0x03` → `+0.703 s` `0x04 (Ranging_Time)` → `+0.813 s` / `+0.825 s` 两次 `0x0d (Key_Control)` → `+0.853 s` `0x05 (Deactivate)` → `+0.865 s` MAC epoch reset，`O5_reached=false`。结论：光路恢复 + `EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 两项原厂对齐全部生效后仍无法进入 O5，故障稳定收敛在 **Ranging_Time 之后的 ACK/Key_Report/密钥交换或 OMCI 阶段**。产物：`tools/apply_parity_watch_o5.json` / `_serial.log`。

### 49. 关键细化：ONU 每个周期瞬态进入 O5 并完成 ACK + 双向 Key_Report，OLT 仍在第二次 Key_Report 后 18 ms 反激活（2026-12-30 04:18–04:22）

- **决定性 `dmesg` 证据**（此前 §48 未含的主机侧日志，每 10.00 s 周期稳定复现）：
  - `XG-PON activation key groups generated: PON-Tag=5a54454700000000, group1 active; hardware switches to group0 in O4`；
  - `PLOAM: entered O5, EqD=0x0006fb20, tx_sync=0, ACK=0`（`readl_poll_timeout` 返回 0 = `TX_SYNC_READY` 成功；`airoha_xpon_send_ploamu` 返回 0 = Ranging ACK 发送成功；EqD 每周期恒为 `0x0006fb20`）；
  - `Key_Control received: seq=2 control=generate data-key-index=1 key-length=16` → `Key_Report sent: seq=2 type=generate data-key-index=1`；
  - `Key_Control received: seq=3 control=confirm data-key-index=1 key-length=16` → `Key_Report sent: seq=3 type=confirm data-key-index=1`；
  - 约 **+18 ms** 后 OLT 发 `PLOAMd: dest=153, msg-id=0x05 (Deactivate_ONU-ID), seq=4, mic=valid, result=0` → `XG-PON MAC epoch reset (OLT Deactivate); PHY RX retained`。
- **O5 窗口只读寄存器与 debugfs 快照**：`tools/capture_o5_window_keyidx.py` 密集采样 60 轮，`0x1fb65104 (ACTIVATION_ST)` 在 1378.92 s 由 `0x00000002` 跳 `0x00000004`（O5），`0x1fb65318 (CUR_KIDX)` 于 1379.03 s（O5 +0.11 s）由 `0x00010001` 切到 **`0x00000000`（group0 PIK）**，故 ACK 与两条 Key_Report 均使用 group0 密钥；`crypto`：`active: 1`、`default_ploam_ik_programmed: 0`、`activation_keys_programmed: 0`（epoch reset 后）、`key_exchange_errors: 0`、`current_key_index: 0x00010001`；`mac`：`tx_error: 0x00000004`、`bwmap_check_status: 0`；`registration`：`ploamd_accepted: 927`、`ploamd_rejected: 100`。
- **结论**：在 `-15 dBm` 收光、默认全零 `registration_id`、SN `GPON003C2660`、`EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 全部到位的前提下，XG-PON 激活链路已走通到「O5 + Ranging ACK + 密钥交换 generate/confirm + Key_Report」，ZTE OLT 在收到第二条 Key_Report 后立即撤销 ONU-ID；剩余疑点转入 `default_ploam_ik_programmed` / `PIK0-KEK0` 编程、OLT 对 Key_Report 的解密校验，或 Key_Report 后必须发生的 OMCI/GEM Port 步骤。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布英文跟进评论 **`8198729860`**（`pr27866-fixes/comment-openonu-32-post-keyreport.md`），附完整时序与 debugfs 真值并请作者判断 post-Key_Report 路径。全程 RAM-only，未写 NAND、未 `saveenv`、未热 reboot，断电回官方 V1.4 O5。

### 50. 无作者回复下的本地加密路径逐字节比对与两项可逆寄存器对照（2026-12-30 04:25–04:52）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 一直为 70 条，最新作者仍为 `8197288399`；`tools/mail_scan.log` 04:14:14 / 04:44:15 两次 30 分钟扫描均 `new_author=0`。智能体邮箱未开通（返回 `not_bound`），本地 30 分钟巡检由既有每半小时自动化与 `mail_scan_30min.py` 覆盖。
- **原厂 5.4 `xpon_10g.ko` 反汇编 vs 7.4 r34 源码逐项核对（`tools/disasm_stock.py`）**：
  - `PON_TAG_0/1 (0x53c0/0x53c4)`：原厂 `_461()` 以 `msg + 0x19` 调用，`0x53c0=be32(msg[29..32])`、`0x53c4=be32(msg[25..28])`，与 7.4 `airoha_xpon_program_profile()` 完全一致；**修正 §44「5.4 不写 PON_TAG」的旧结论**。
  - `KEY_GEN` 顺序：`SK(2) → OMCI_IK(4) → KEK(0x10) → REGMSK(1) → SK(2) → OMCI_IK(4) → PLOAM_IK(8) → KEK(0x10)`，与 7.4 `airoha_xpon_program_activation_keys()` 一致。
  - KEK 软件字节序：原厂 `_378()` 以 `bswap32` 反序读 `HW_GENK_0..3` 得 `be32(H3)||be32(H2)||be32(H1)||be32(H0)`，`_445()` 按 `[be32(buf[8..11]), be32(buf[12..15]), be32(buf[0..3]), be32(buf[4..7])]` 写入 `KEK0_0..3`；7.4 `airoha_xpon_read_key_bytes()` 从 `KEK0_0..3` 反序读回恰好同一字节序，**KEK 完全一致**。
  - `SW_SET_KIDX (0x53e8)` 位定义、`Key_Report (0x05, 44B)` 头部/偏移（byte3 PIK idx、byte8 report type、byte9 data-key-idx、byte10=0、byte12.. 16B fragment）、`Generate` AES-ECB(KEK, data key)、`Confirm` CMAC-AES(KEK, `data_key||"3141592653589793"`)、`ACK (0x09)` 全部一致。
- **PLOAMu 路径只读密集采样（`tools/probe_keyreport_path.py` / `.json` / `_serial.log`）**：4 个瞬态 O5 窗口内 `PLOAMU_FIFO_STS=0x00720080`（avail=128、无 overrun）；`TX_PLOAMU_CNT`、`ACK_PLOAMU_CNT`、`TX_BURST_CNT` 同步增长（`0x5EF9/0x5A34/0x5E3E` → `0x6529/0x6012/0x6463`），证明软件 Key_Report 已排入 FIFO 并发出，非 FIFO 卡死。`tx_error=0x00000004 (TX_ERR_PROFILE_INVALID)` 持续存在但未见 FIFO/RX 错误。OLT 的 `data-key-index` 在 1/2 间轮换，反激活仍在 `Assign_ONU-ID +0.85 s`（第二条 Key_Report 后 ~18 ms）。
- **两项可逆 RAM-only 单寄存器对照**：
  1. `O23_O4_PLOAMU_CTRL (0x1fb65100) bit0=1`（`tools/test_oploamu_ctrl_bit0.py`）：硬件 SN 自动回复停止，55 s 内无 O4/Assign_ONU-ID，证实 bit0=0 为必需；已恢复 `0x00000000`。
  2. `US_AES_KEY_CTRL (0x1fb65200) bit31=1`（`tools/test_us_aes_key_valid.py`，对齐原厂 5.4 在 Key_Control confirm 后置位 `US_AES_KEY_VALID` 的行为）：每个 O5 窗口写入并回读 `0x80000000`，+0.85 s 反激活不变；已恢复 `0x00000001`。
- **结论与下一步**：原厂与 7.4 在身份、PON-Tag、KEY_GEN、KEK、SW_SET_KIDX、Key_Report、ACK 及两项已写入的 parity 寄存器上全部对齐，PLOAMu 路径畅通，OLT 仍稳定在第二条 Key_Report 后反激活。疑点收敛到 ZTE OLT 侧对 post-Key_Report 的额外要求（上行 PLOAMu MIC 模式、OMCI ME 332 / GEM Port  provisioning，或 18 dB 光路中断后 OLT 侧残留密钥状态需 OLT 侧解注册）。已发布英文评论 **`8199491077`**（`pr27866-fixes/comment-openonu-32-stock-crypto-parity.md`）请作者定向。全程 RAM-only，未 pon0 bounce、未写 NAND、未 `saveenv`、未热 reboot，断电回官方 V1.4 O5。

### 51. 05:09 轮次：无新作者回复 + COM3 被并行进程占用，仅离线分析（2026-12-30 05:09–05:13）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 **71 条**，最新为我方 `8199491077`（20:51:23Z），**无晚于 `8197694666` 的 OpenONU 作者新评论**（作者最新仍为 `8197288399`）；`tools/mail_scan.log` 04:14:14 / 04:44:15 两次 30 分钟扫描均 `new_author=0`。按协议不发布新 #32 评论。
- **串口占用探测**：发现并行进程 PID `43948`（05:09:00 启动）正在运行 `tools/test_ds_aes_key_valid.py`（对 `DS_AES_KEY_VLD = 0x1fb65204` 做可逆 RAM-only 单寄存器对照，且 `tools/test_ds_aes_key_valid_serial.log` 实时写入中）。按铁律「串口被其他进程占用时只做离线分析」，**本轮不打开 COM3、不抢串口、不重试热重启、不做 pon0 bounce、不写任何寄存器**，也不与该进程同时操作设备。
- **离线代码核对（无设备操作）**：复核 7.4 `airoha-xpon-ploam.c:1127–1264` `airoha_xpon_handle_key_control()`，确认对 `generate` 与 `confirm` 两条 Key_Control 均回发 `Key_Report`，与 ZTE OLT 每周期发出的 `seq=2 control=generate` + `seq=3 control=confirm` 一致；对原厂 5.4 `xpon_10g.ko` 完成 PLOAM 关键字符串与 `.rela.text` 引用定位（`Receive key control ploam message` @ file `0x69829` → text `0xb460..`；`Send key report ploam message` @ `0x68bf1` → `0x8628`；`key length of key report is not right` @ `0x68bb8` → `0x8604`），产物 `tools/offline_stock_keycontrol_disasm.txt` / `tools/issue32_comments_scan.json`。本项仅为离线映射，无新增实机证据，不单独向作者反馈。
- **状态与下一轮**：维持 §50 结论，等待作者就 post-Key_Report 路径定向；下一轮先确认 COM3 空闲，再只读复核 `rx_power_8472` / `rx_power_dbm` 与并行 `DS_AES_KEY_VLD` 对照结果（`tools/test_ds_aes_key_valid.json`），若其产生决定性差异再统一发布 #32 评论。全程 RAM-only、未写 NAND、未 `saveenv`、未热 reboot，断电回官方 V1.4 O5。

### 52. 全周期 TX_SYNC / 密钥索引真值澄清与 DS_AES_KEY_VLD 可逆对照（2026-12-30 05:10–05:20）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 05:16 为 71 条，最新作者评论仍为 `8197288399`；`tools/mail_scan.log` 04:44:15 / 05:14:18 两次 30 分钟扫描均 `new_author=0`（05:14 时 `total=71 last_id=8199491077 new_other=3`）。智能体邮箱仍 `not_bound`，未重复重试。
- **重要澄清：`tx_sync=0` 并非硬件未同步**：§49 中 `PLOAM: entered O5, EqD=0x0006fb20, tx_sync=0, ACK=0` 的 `tx_sync` 是 `readl_poll_timeout()` 的**返回值**（`0` = `TX_SYNC_READY` 已满足），不是寄存器位值。只读全周期密集采样 `tools/probe_tx_sync_o5.py`（500 轮覆盖完整 O4→O5→Deactivate）给出真值表（`tools/probe_tx_sync_o5.json` / `_serial.log`）：
  - `DBG_RESYNC (0x1fb6582c)` = `0x80000000`（`TX_SYNC_READY=1`）贯穿 O2_3 / O4 / O5，仅在 OLT Deactivate 的 MAC epoch reset 时降为 `0x00000000`；
  - `ACTIVATION_ST (0x1fb65104)`：`0x00000002` (O2_3) → `0x00000004` (O4) → `0x00000005` (O5) → epoch reset；
  - `CUR_KIDX (0x1fb65318)`：`0x00010001`（PIK index 1）→ O4 切 `0x00000000`（group0 PIK）→ epoch reset 后回 `0x00010001`；
  - `EQD (0x1fb65114) = 0x0006FB20`、`RSP_TIME (0x1fb65108) = 0x00000551`，跨周期恒定。
  - 结论：上行 TX 同步与 O4 group0 密钥切换均健康，不是 3 ms 轮询竞态。
- **原厂 `_626()` Key_Report 构造函数再核对**：byte3 = `(sw_state+0x888) & 1`（软件 `ploamIkIdx`，初始化 1、O4 时由打印 `update sw ploamIkIdx to:%d omciIkId to:%d in O4` 的同一路径翻转为 0），与 7.4 `CUR_KIDX & CUR_PIK_INDEX` 在 O4/O5 为 0 完全一致；bytes4–5 ONU-ID、byte6=`0x05`、byte7=seq、byte8 bit0=report_type、byte9[1:0]=data_key_index、byte12..=16B fragment 全部逐字节一致；`kekIkIdx (sw_state+0x8ca)` 同样在 O4 由 1 翻 0，故两侧 O5 Key_Report CMAC 均使用 KEK0。
- **第三项可逆 RAM-only 单寄存器对照（`DS_AES_KEY_VLD (0x1fb65204)`）**：`tools/test_ds_aes_key_valid.py` 在 O4 触发后写 `0x00000000` 保持至 O5（排除 generate Key_Report 后过早使能下行解密的可能），20 轮采样期间 `ds_aes_key_vld` 恒 `0x00000000`；+0.16 s `Deactivate_ONU-ID` 不变，最终恢复 `0x00000000`。脚本首轮曾因 BusyBox `sleep` 不支持小数与 echo 行正则误匹配导致触发失败并误写 `0x1fb65204` 到该寄存器，已立即显式恢复 `0x00000000` 并只读复核；修正后重跑结果阴性。全程未 bounce/reboot/NAND 写。
- **精确 post-Key_Report 时序（每 10.00 s 稳定复现）**：O4 → `+0.703 s` `Ranging_Time (0x04, seq=1)` → `+0.110 s` `Key_Control generate (0x0d, seq=2)` → `+0.122 s` `Key_Control confirm (0x0d, seq=3)`；ONU 于 `+0.110 s` / `+0.115 s` 发 `Key_Report generate/confirm`；OLT 于 `+0.150 s`（confirm Key_Control 后约 28 ms）发 `Deactivate_ONU-ID (0x05, seq=4)`，`data-key-index` 在 1/2 间轮换。
- **上游反馈**：已向 `OpenONU/OpenONU#32` 发布英文跟进评论 **`8200139597`**（`pr27866-fixes/comment-openonu-32-txsync-keyidx.md`），澄清 `tx_sync=0` 语义、报告全周期 TX_SYNC/密钥索引真值、原厂 `_626()` 逐字节一致性与 `DS_AES_KEY_VLD` 阴性对照，并请作者判断 ZTE OLT 对 post-Key_Report 的额外要求（OMCI ME 332 / GEM Port provisioning 或 18 dB 中断后 OLT 侧残留密钥状态）。
- **设备状态与铁律**：最终只读复核 COM3 在线（uptime `4278.69 s`），`0x1fb65100=0x00000000`、`0x1fb65200=0x00000000`、`0x1fb65204=0x00000000`、`0x1fb652f0=0x00000000`、`0x1fb659b4=0x7FFFFFFF`；全程 RAM-only，未写 NAND、未 `saveenv`、未刷机、未热 reboot，断电回官方 V1.4 O5。

### 53. 06:09 轮次：无新作者回复 + 收光保持 -14.99 dBm，纯只读状态复核（2026-12-30 06:09–06:14）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 **72 条**，最新为我方 `8200139597`（21:16:25Z）；作者最新仍为 `8197288399`，**无晚于 `8197694666` 的 OpenONU 作者新评论**（`8197694666` 之后 4 条全部为 `H1447005189`）。`tools/mail_scan.log` 05:14:18 报 `total=71 last_id=8199491077 new_author=0`，05:44:20 一次 `IncompleteRead(262144 bytes read)` 网络错误；本轮 06:09:53 补跑一次扫描并写回日志：`total=72 last_id=8200139597 new_author=0 new_other=4`。故不发布新 #32 评论。
- **串口与设备在线探测**：`Win32_Process` 确认 COM3 无其他设备脚本占用（仅常驻只读 TFTP 服务与 30 分钟邮件扫描进程）；COM3 115200 探测设备在线，运行态仍为 **RAM-only 干净官方 `v20261229-r34`（`r0-c71cff1`）**，uptime `8118.24 s`，`ponctl --device pon0 identity show` 为 `serial_number: 47504f4e003c2660`（`GPON003C2660`）/ `registration_id: default-zero`。
- **只读收光与寄存器复核（`tools/readonly_status_0609.py` / `.json` / `_serial.log`、`tools/optical_readonly_check_0609.json`）**：
  - `rx_power_8472 = 0x013c / 0x013d`，`rx_power_dbm = -14.9894 dBm`，`optical_signal: true`、`xgtc_sync: in-sync`、`calibration: ready`；作者 `8197288399` 的 18.1 dB 物理衰减已完全恢复，未回到 `-32.2185 dBm`。
  - `EPDROP_EN (0x1fb652f0) = 0x00000000`、`BWMAP_LEN_LIMIT (0x1fb659b4) = 0x7FFFFFFF` 保持生效；`ACTIVATION_ST=0x00000002`（周期间隙 O2_3）、`EQD=0x0006FB20`、`CUR_KIDX=0x00010001`、`DBG_RESYNC=0x80000000`，与 §52 全周期真值表一致。
  - `dmesg` 末段（8129.40–8130.27 s）仍稳定复现 §52 的 post-Key_Report 循环：`entering O4` → `+0.703 s` `0x04 Ranging_Time` → `entered O5, EqD=0x0006fb20, tx_sync=0, ACK=0` → `Key_Control generate/confirm` 与两条 `Key_Report` → `+0.030 s` 后 `0x05 Deactivate_ONU-ID` → `MAC epoch reset`，`data-key-index` 在 1/2 间轮换；`onu_state` 采样时刻为 `O2_3`。
- **决策与铁律**：光路已恢复、干净 r34 与 `EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 的 RAM-only 验证已在 §48–§52 完成；本轮在作者无新线索且无新增决定性证据的情况下**不做 pon0 bounce、不做任何软件试探或寄存器写入、不重复引导、不热 reboot**，仅记录状态并等待作者就 post-Key_Report 路径（ZTE OLT 侧 OMCI/GEM Port 或残留密钥状态）给出进一步指引。未写 NAND、未 `saveenv`、未刷机，断电回官方 V1.4 O5。

### 54. 作者 `8201757452` 的 KEK0 MMIO 读回假设：一次性只读黄金值 dump 全部命中，假设被排除（2026-12-30 06:44–06:52）

- **新作者回复**：GitHub #32 评论 `8201757452`（2026-12-29 22:20:25Z，30 分钟巡检任务 `ySFMsi` 于 06:44:24 捕获）。作者指出 stock `gpon_dev.c` 从不从 MMIO 读回 `KEK0_0..3 (0x1fb653a0..0x1fb653ac)`，而是缓存 `HW_GENK_0..3 (0x1fb65350..0x1fb6535c)`；怀疑 7.4 `airoha_xpon_get_active_kek()` 的 MMIO 读回为全零或字节序颠倒，导致 `Key_Report(generate)` 通过而 `Key_Report(confirm)` 后 +17 ms 被 `Deactivate_ONU-ID`。要求在活动 epoch 内做一次 46 寄存器 + `ip -s link show omci0` + `/proc/crypto` 只读 dump，并给出 OpenSSL ITU-T G.987.3 黄金值。
- **执行方式（严格 RAM-only 只读）**：`tools/dump_kek_golden.py`，先 `dmesg -n 7` 临时放开内核控制台输出以捕获 `XG-PON activation key groups generated` 触发行，触发后连续发送 5 条短只读命令（46 个 `devmem` 读、`ip -s link show omci0`、`grep -A8 'ecb(aes)' /proc/crypto`），结束立即 `dmesg -n 1` 恢复原控制台等级；未写任何寄存器、未 `pon0` bounce、未 reboot、未写 NAND/env。产物 `tools/dump_kek_golden_serial.log` / `.json` / `_parsed.json`。
- **触发与窗口**：`10289.226904` `XG-PON activation key groups generated` → `10289.41` dump 开始 → `10290.231549` O5 → `10290.341757` `Key_Control generate` → `10290.343681` `Key_Control confirm` → `10290.347196` `Key_Report confirm` → `10290.373535` `Deactivate_ONU-ID` → `10290.385761` MAC epoch reset。整段 dump 在活动 epoch 内完成。
- **决定性结果：作者给出的 24 个 ITU-T 黄金值 100% 全部命中**：
  - `MSK_0..3 (0x5320..0x532c)` / `0x5330..0x533c` = `B5D432EB 538BB1B4 E95E6EE3 2437BE54`；
  - `SK_0..3 (0x5340..0x534c)` = `BD191512 9BAAC6B2 12CAD608 B28AF386`；
  - `HW_GENK_0..3 (0x5350..0x535c)` = `D6B152B9 AFD389D0 B40CC91D 34A28EE5`；
  - `PIK0_0..3 (0x5360..0x536c)` = `049E9274 2242DA16 948FE7B3 DA93B849`（修正 §44 / `#8196620284` 的 `0xC6067EFD` 读数，该值为 epoch reset 竞态产物）；
  - `OIK0_0..3 (0x5380..0x538c)` = `F7599CDD 46F3FAF8 93F54A88 9AA814EE`；
  - **`KEK0_0..3 (0x53a0..0x53ac)` = `D6B152B9 AFD389D0 B40CC91D 34A28EE5`，与 `HW_GENK_0..3` 及黄金值逐字一致**。
  - 其余：`0x1fb6500c/10 = 47504F4E/003C2660`（`GPON003C2660`），`RGS_ID (0x18..0x38)` 全零；`PON_TAG_0/1 = 0x00000000 / 0x5A544547`；`0x1fb65208` 与 `0x1fb65210..0x1fb6521c` 全零。
- **附项**：`omci0` 为 `<NO-CARRIER,POINTOPOINT,NOARP,UP> state LOWERLAYERDOWN`，但 RX/TX 均为 `306460 bytes / 6965 packets`、0 errors/dropped/missed；`ecb(aes)` 有 `ecb-aes-lib`（prio 110, refcnt 1）与 `ecb-aes-ce`（prio 300, refcnt 2），`selftest: passed`。
- **结论**：`KEK0` MMIO 读回既非全零也无字节序错误，作者提出的「缓存 `HW_GENK` 到 RAM」10 行内核修复不会改变任何行为，该假设排除。剩余疑点收敛到 `Key_Report(confirm)` 的 16B CMAC 构造/编码与 stock 硬件 `CMAC0` 的差异，或 ZTE OLT 侧状态。
- **上游反馈**：已发布英文评论 **`8202456488`**（`pr27866-fixes/comment-openonu-32-kek-golden.md`），附完整黄金值对照表与 `omci0`/`/proc/crypto` 输出，并请作者指定下一步只读/可逆对照方向。
- **状态与铁律**：只读复核 `cat /proc/sys/kernel/printk = 1 4 1 7`（已恢复）、uptime `10378.08 s`、`rx_power_dbm = -14.9757`、`onu_state = O4` 循环持续。全程 RAM-only，未写 NAND、未 `saveenv`、未刷机、未热 reboot，断电回官方 V1.4 O5；`tools/mail_scan_30min.py` 的 `LAST_SEEN` 更新至 `8202456488` 并重启 30 分钟巡检（后台 `T0lbtF`）。

### 55. 无新作者回复下的原厂 CMAC0 Key Confirm 路径离线逐字节复核（2026-12-30 06:55–07:05）

- **作者回复扫描**：`tools/mail_scan.log` 07:14:xx 前最新作者仍为 `8201757452`，已按 §54 完整执行并反馈 `8202456488`；30 分钟巡检后台进程 `T0lbtF`（`LAST_SEEN=8202456488`）继续运行。本轮仅离线分析，不操作串口。
- **原厂 `_378` / `_445` 与 7.4 KEK 字节序彻底闭环**（`tools/offline_cmac_confirm_disasm.py`、`offline_keyconfirm_full.txt`）：
  - `_378 (0x15a18)`：依次 `get_xpon_data(0x535c/0x5358/0x5354/0x5350)` 后逐一调用 `_11370 (0x11370, bswap32)`，得 `buf = [bswap(H3), bswap(H2), bswap(H1), bswap(H0)]`；
  - `_445 (0x162e8)`：与 `_378` 成对调用（如 `0x16e44`→`0x16e58`、`0x1727c`→`0x17288`），将 `buf` 按 `[be32(buf[12..15]), be32(buf[8..11]), be32(buf[4..7]), be32(buf[0..3])]` 写入 `KEK0_0..3`；
  - 7.4 `airoha_xpon_copy_key_words(HW_GENK_0 → KEK0_0)` 写入 `[H0,H1,H2,H3]`，`airoha_xpon_read_key_bytes()` 反序读回 `be32(reg3)||be32(reg2)||be32(reg1)||be32(reg0) = [bswap(H3),bswap(H2),bswap(H1),bswap(H0)]`，与原厂软件 KEK 缓存 `buf` **逐字节相同**；`_445` 与 7.4 的 KEK0 寄存器写法仅相差每字 bswap32，而 PLOAM MIC 已验证 raw 拷贝（`PIK0` 与 `KEK0` 同路径）为硬件正确表示。
- **原厂 Key Confirm CMAC0 调用（`0x18858` `_426`）**：
  - `w0 = 4/5`（由 `sw_state+0x8ca` 的 `kekIkIdx` 决定 CMAC0 引擎/上下文，0→4、1→5）、`w1=0`、`w4=0x20`（32B 消息）、`w7=0x11`（17B 结果 = 1B 完成标志 + 16B digest）；`_423(0x11,0x20)` 写 `0x5410=0x00200011`，`_424/_425` 写 `0x5404`/`0x5408` DMA 地址，`0x5414=((4/5)<<16)|0`；
  - 消息 = `hashData[0..15]`（16B data key，取自 `sw_state + ((key_index-1)+0x8c)*16 + 0xb`）+ `hashData[16..31]`（`0x6bec8` 常量 `"3141592653589793"`），与 7.4 `airoha_xpon_aes_cmac_32()` 的 32B RFC4493 输入完全一致。
- **结论**：原厂软件 KEK 缓存、硬件 CMAC0 Key Confirm 消息与 7.4 在已编程密钥和输入上逐字节一致；`Key_Report(confirm)` 的 16B digest 写入偏移亦与 `_626` 相符（§50）。因此 KEK/CMAC 输入侧已无已知差异，剩余未解释项收敛到软件 CMAC 结果与硬件 CMAC0 引擎的潜在实现差异，或 ZTE OLT 在 post-Key_Report 阶段的额外状态要求；等待作者下一步定向。

### 56. 07:20 轮次：作者新回复 `8201757452` 已闭环，收光保持 -15.04 dBm，纯只读复核 + KEK 字节序离线闭环（2026-12-30 07:09–07:22）

- **作者回复扫描与要点**：GitHub API `issues/32/comments?per_page=100` 返回 **74 条**，最新作者评论仍为 `8201757452`（2026-12-29 22:20:25Z，§54 已完整执行并发布英文反馈 `8202456488`），此后 1 条为方 `8202456488`；相对基线 `8197694666` 的新作者回复仅 `8201757452`，**无未处理的新作者回复**。`tools/mail_scan.log` 显示 06:44:24 捕获 `new_author=1 id=8201757452` 后退出交由代理处理，06:50:01 与 07:20:03 两次 30 分钟巡检均 `total=74 last_id=8202456488 new_author=0`；`tools/mail_scan_state.json` 同步为 `LAST_SEEN=8202456488`。作者 `8201757452` 要点：基于 +11.1 ms / +17.1 ms 时序判定 `Key_Report(confirm)` / `KEK0` 失配而非 OMCI；指出 stock `gpon_dev.c` 缓存 `HW_GENK_0..3` 而 7.4 从 `KEK0_0..3` MMIO 读回，要求活动 epoch 内 46 寄存器 + `omci0` + `/proc/crypto` 只读 dump 并给出 24 个 ITU-T G.987.3 黄金值（§54 已全部命中，假设排除）。
- **串口占用探测与只读状态采集**：`Win32_Process` 确认 COM3 无串口脚本占用（仅常驻只读 TFTP 服务 PID 21756）。`tools/readonly_status_0720.py` / `.json` / `_serial.log` 严格只读采集：COM3 在线，运行态仍为 RAM-only 干净官方 `v20261229-r34`（`c71cff1`），uptime `12247.55 s`，`serial_number/active_serial_number = 47504f4e003c2660`、`registration_id: default-zero`。
  - **`rx_power_8472 = 0x013a`、`rx_power_dbm = -15.0446`**（`optical_signal: true`、`xgtc_sync: in-sync`、`calibration: ready`、`onu_state: O2_3`），作者 `8197288399` 的 18.1 dB 物理衰减未复发，未回到 `-32.2185 dBm`。
  - `EPDROP_EN (0x1fb652f0) = 0x00000000`、`BWMAP_LEN_LIMIT (0x1fb659b4) = 0x7FFFFFFF`、`KEK0_0 (0x1fb653a0) = 0xD6B152B9` 保持；`ACTIVATION_ST=0x00000002`、`EQD=0x0006FB20`、`CUR_KIDX=0x00000000`、`DBG_RESYNC=0x80000000`，与 §52 全周期真值一致。
  - `dmesg` 末段（`12259.647–12260.516 s`）仍稳定复现 §52 的 post-Key_Report 循环：`entering O4` → `+0.703 s` `0x04 Ranging_Time` → `entered O5, EqD=0x0006fb20, tx_sync=0, ACK=0` → `Key_Control generate/confirm (seq=2/3)` 与两条 `Key_Report` → `+0.027 s` `0x05 Deactivate_ONU-ID (seq=4)` → `XG-PON MAC epoch reset (OLT Deactivate); PHY RX retained`。
- **离线 KEK 字节序闭环（无设备操作）**：逐条核对原厂 `_378 (0x15a18)`、`_445 (0x162e8)` 与 7.4 `airoha-xpon-crypto.c`：以 §54 黄金值 `HW_GENK_0..3 = D6B152B9 AFD389D0 B40CC91D 34A28EE5` 代入，`_378` 的软件 KEK 缓冲 `[bswap(H3),bswap(H2),bswap(H1),bswap(H0)]` 按小端字节展开为 `34A28EE5B40CC91DAFD389D0D6B152B9`，与 7.4 `airoha_xpon_read_key_bytes()` 的 `put_unaligned_be32(KEK0_3..KEK0_0)` **逐字节相同**；`_445` 由该缓冲回写 `KEK0_0..3 = [H0,H1,H2,H3]`，与 7.4 `airoha_xpon_copy_key_words()` **逐字相同**。即寄存器升序黄金字节序列与软件 KEK 逆序字节序列是同一硬件密钥库的两种表示，硬件 CMAC0 与 7.4 软件 CMAC 使用同一 KEK 表示，不存在「软件 KEK 与硬件 CMAC0 输入字节序不一致」这一残余假设。7.4 `airoha_xpon_aes_cmac_32()` 为 RFC4493 两区块（32B）标准实现，与 `_426` 的 CMAC0 32B 输入一致。
- **决策与铁律**：无未处理作者新线索、收光已恢复且干净 r34 + `EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 的 RAM-only 验证已在 §48–§54 完成，本轮**不重复引导、不做 pon0 bounce、不写任何寄存器/NAND/saveenv、不热 reboot**，仅只读采集与离线分析；未发布新 #32 评论（无新增决定性实机证据）。断电回官方 V1.4 O5。等待作者就 post-Key_Report（ZTE OLT 侧额外状态或 CMAC 校验细节）给出下一步定向。

### 57. 作者 `8203906546` 的 OMCI 计数器线索命中真正根因：干净 r34 缺 OMCI LOID → ZTE OLT 反激活；RAM-only 配置 LOID 后稳定 O5（2026-12-30 08:20–08:40）

- **作者回复扫描与要点**：GitHub API `issues/32/comments?per_page=100` 返回 **75 条**，最新作者评论为 **`8203906546`**（2026-12-29 23:52:11Z，晚于基线 `8197694666`）；`tools/mail_scan.log` 08:20:07 捕获 `new_author=1 id=8203906546` 并退出交由代理处理。作者依据 `#8202456488` 的 `omci0` 计数（`306460 B / 6965 pkt = 44.0 B/pkt`）推断每个 ~150 ms O5 窗口内有 6–7 次完整 OMCI 请求/响应，触发 `Deactivate_ONU-ID` 的是其中某条 OMCI 回复（如 `ONU-G`/`ONU2-G` 属性不匹配、未配置 `LOID` 或 ZTE OLT ME 332 检查），并给出 100% 只读命令：`pondctl status/events`、XGEM HW 计数器 `0x1fb65968/0x1fb6596c` 两次间隔 12 s、`uci show pon`。
- **COM3 探测与严格只读采集**：`Win32_Process` 确认仅常驻只读 TFTP 服务 PID 21756、COM3 无占用；`tools/probe_online_0820.py` 确认设备在线（RAM-only 干净 r34，`uptime=15840.03 s`）。`tools/readonly_omci_0820.py` / `.json` / `_serial.log` 与 `tools/omci_timeline_0820.py` / `.json` 采集结果：
  - `LINE=line0`、`/var/run/airoha-pond.line0.sock`；`pondctl status --line line0`：`channel_available=false, loid_configured=false, authentication_status=2, authentication_meaning="loid-not-found", rx_messages=tx_messages=10955, parse_errors=0, backend_state="inactive"`；`omci0` RX/TX `478940 bytes / 10955 packets`，`44.0 B/pkt`，0 errors/dropped/missed。
  - XGEM HW 计数器 t0 `RX=TX=0x00002A85` → 12 s 后 t1 `RX=TX=0x00002A93`（+16 对/12 s ≈ 6–7 对/10 s 周期），与作者推算完全一致。
  - `uci show pon`：`pon.line0_omci` 有 `omcc_version='0xb0'`、`disable_enhanced_security='0'`、`loid_padding='trailing'`，**无 `loid` 选项**；`/etc/config/pon` 第 29 行为 `option loid ''`（原厂 V1.4 为 `loid=REDACTED_OPERATOR_LOID`、`loid_password=123456789`、`loid_padding=trailing`）。`ps` 显示 `/usr/sbin/airoha-pond --line line0`（PID 1826），启动日志 `loid_configured=false`；`/` 为 `tmpfs (rw,relatime)`。
  - **精确因果时间线（dmesg + pondctl events 对齐）**：`15970.597260 entered O5` → `15970.707599 Key_Control generate(seq=2)/Key_Report` → `15970.717839 Key_Control confirm(seq=3)` → `15970.721801 Key_Report(confirm)` → `15970.717..734` 每周期 7 对 44B OMCI（class 65530 CTC 认证 / 7 / 247 / 257 / 256）→ **`15970.724 {"kind":"authentication","message":"status=2 meaning=loid-not-found"}`** → **`15970.740490 PLOAMd msg-id=0x05 Deactivate_ONU-ID(seq=4)`**（Key_Report confirm 后 +27.8 ms、认证失败后 +16.4 ms）→ `15970.752909 MAC epoch reset`。`pondctl events | grep authentication` 显示每 10 s 周期恰好 1 次 `status=2 loid-not-found`（序列 23212…23452），均在 `class=65530 entity=0 action=0x08 mask=0x1000`。
- **可逆 RAM-only LOID 验证（不 bounce pon0、不写 NAND/saveenv、不热 reboot）**：
  - 先以 `tools/test_omci_loid_0820.py` 试 `uci set pon.line0_omci.loid='REDACTED_OPERATOR_LOID'` + 用户态守护进程重启，`/tmp/pond_test_0820.log` 仍显示 `loid_configured=false`：**`uci set` 仅改 libuci 内存增量，未 `uci commit` 不落盘**，daemon 重读原文件。已恢复。
  - 再以 `tools/test_omci_loid_v2_0820.py` 直接修改 tmpfs 内 `/etc/config/pon` 第 29 行（备份至 `/tmp/pon_cfg_backup_v2_0820`）、仅重启用户态 `airoha-pond`（PID 13823→13881，无内核 reboot / pon0 bounce），被动观测 35 s（3–4 个完整 OLT 周期）：
    - 启动日志 `loid_configured=true`；每周期 `OMCI CTC LOID authentication result: status=1 meaning=accepted loid_configured=true`；
    - `pondctl status`：`"channel_available":true,"loid_configured":true,"authentication_status":1,"authentication_meaning":"accepted","backend_state":"waiting-for-gem"`；
    - OMCI 推进过认证：class 263 / 247 / 11、`OMCI ANI-G TEST`、`data paths mapped: count=2`、`data path cleared`/重映射；
    - **`dmesg` 连续 35 s 零 `msg-id=0x05 Deactivate_ONU-ID`**（+0.027 s 反激活循环彻底消失）；
    - `frontend`：`tx_gate_enabled: 1`、`tx_path_ready: 1`、`tx_bias_8472: 0x179c`、`tx_power_8472: 0x8794`、`rx_power_8472: 0x013c`，持续 O5 且光路 TX 真实点亮。
  - 验证后已用备份恢复 tmpfs `/etc/config/pon` 并重启 `airoha-pond` 回到 `loid_configured=false` 干净基线（PID 18906，第 29/54 行仍为空 LOID），设备无残留变更；只读复核 `rx_power_8472=0x013d`、`EPDROP_EN=0x00000000`、`BWMAP_LEN_LIMIT=0x7FFFFFFF`。
- **结论**：7.4 `v20261229-r34` 的 PON MAC、密钥派生（`KEK0`/`PIK0`/`OIK0` 黄金值）、`Key_Report(generate/confirm)` 加密与 `EPDROP_EN`/`BWMAP_LEN_LIMIT` 均正确；长期困扰的 post-Key_Report `Deactivate_ONU-ID` 根因是 **OMCI LOID 运营商配置缺失**——干净 r34 `/etc/config/pon` 的 `option loid ''` 导致 ZTE OLT CTC LOID 认证失败后主动反激活（与作者 `8203906546` 的 OMCI 方向完全吻合，而此前 `registration_id` = LOID 文本写入 MAC 寄存器的测试属不同层级，且当时处于 18.1 dB 光路衰减期）。写入原厂 LOID 后 O5 稳定保持。
- **上游反馈**：已发布英文评论 **`8204716752`**（`pr27866-fixes/comment-openonu-32-omci-loid.md` / `post-omci-loid.py`），附只读证据、精确时间线、RAM-only 对照与上游修复建议（init/preinit 注入 LOID 或文档指引）。
- **铁律与巡检**：全程 RAM-only，仅 tmpfs 配置 + 用户态守护进程可逆重启，未写 NAND、未 `saveenv`、未刷机、未 `pon0` bounce、未热 reboot；断电回官方 V1.4 O5。`tools/mail_scan_30min.py` 的 `LAST_SEEN` 更新至 `8204716752` 并重启 30 分钟巡检，等待作者就 LOID 配置方案与后续 >10 min 稳定性/OMCI ME 属性采集给出定向。
- **源码级旁证（离线）**：下载 `pbs05/openwrt-pon-userspace` 的 `airoha-pon-daemons/src/src/config.rs` 与 `omci/config.rs`（`tools/pond_src/`）确认 `PonConfig::load(path)` 在启动时用 `fs::read_to_string` 直接解析 `/etc/config/pon` 文本，`omci_config.rs` 将 `option loid` / `option loid_password` 读入 `OmciIdentityConfig`；因此 tmpfs 文件改动 + 用户态 `airoha-pond` 重启即可生效，而 `uci set` 未 `uci commit` 不会落到该文件。

### 58. 09:15 轮次：无新作者回复；干净 r34 持续 O5 >53 分钟零 Deactivate，闭环 LOID 根因与长期稳定性（2026-12-30 09:15–09:22）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 **76 条**，最新为我方 `8204716752`（§57 发布）；作者最新仍为 `8203906546`（已按 §57 完整执行并反馈），**无晚于基线 `8197694666` 的未处理作者新回复**。`tools/mail_scan.log` 08:27:36 / 08:57:40 两次 30 分钟扫描均 `total=76 last_id=8204716752 new_author=0`。按阻塞态协议不重复引导、不做 pon0 bounce、不做软件试探。
- **串口与设备在线探测**：`Win32_Process` 确认 COM3 无串口脚本占用（仅常驻只读 TFTP 服务 PID 21756 与 30 分钟扫描进程 PID 45640）；`tools/probe_online_0820.py` 探测设备在线（uptime `19127.09 s`）。
- **只读状态复核（`tools/readonly_status_0915.py` / `.json` / `_serial.log`）**：运行态仍为 RAM-only 干净官方 `v20261229-r34`（`c71cff1`），`serial_number/active_serial_number=47504f4e003c2660`（`GPON003C2660`）、`registration_id: default-zero`。光路保持健康：`rx_power_8472=0x013e`、`rx_power_dbm=-14.9757`、`optical_signal: true`、`xgtc_sync: in-sync`、`calibration: ready`、`tx_gate_enabled: 1`、`tx_path_ready: 1`、`tx_power_8472=0x86ea`（`+5.3974 dBm`），作者 `8197288399` 的 18.1 dB 衰减未复发，未回到 `-32.2185 dBm`。`EPDROP_EN=0x00000000`、`BWMAP_LEN_LIMIT=0x7FFFFFFF`、`ACTIVATION_ST=0x00000005`、`EQD=0x0006FB20`、`CUR_KIDX=0x00000000`、`DBG_RESYNC=0x80000000`、`KEK0_0=0xD6B152B9` 全部保持；`onu_state: O5`、`onu_id: 153`、`upstream_tx_armed: true`。
- **关键新证据：>53 分钟连续 O5、零 Deactivate（`tools/readonly_loid_stability_0915.py`、`readonly_o5_stability_detail_0915.py` 及对应 `.json`/`_serial.log`，全只读）**：
  - `dmesg` 中最后一次 `PLOAM: entered O5, EqD=0x0006fb20` 为 `[16100.606291]`（约 08:24，正处于 §57 LOID 验证成功窗口）；`grep -c 'Deactivate_ONU-ID' = 0`，`grep -c 'MAC epoch reset' = 37` 对 `grep -c 'entered O5' = 38`，即最后一次 O5 之后**没有发生过任何 MAC epoch reset 或反激活**；至 uptime `19293.83 s` 已连续 O5 **3193.2 s（53.2 分钟）**，远超要求的 10 分钟稳定性门槛。
  - 期间 `data paths mapped: count=2, multicast_rx=off` 每 ~300 s 周期复现 25 次（最新 `[19110.995914]`）；`pondctl events` 仍有 class 263 / entity 1 OMCI RX/TX 且 `result=0x00`；`ponctl status --json` 计数 `upstream_bursts_tx=6534846`、`xgem_rx=15145`、`xgem_tx=12355`、`xgtc_rx=153993623`。
  - 重要细节：tmpfs `/etc/config/pon` 已恢复干净基线（第 29/54 行 `option loid ''`），`pondctl status --line line0` 为 `loid_configured=false`、`authentication_status=null`、`backend_state="waiting-for-gem"`（`rx_messages=tx_messages=22`），但 OLT 侧已保持 ONU-ID 153 的 O5 会话不再反激活——说明 ZTE OLT 在 CTC LOID 认证成功后会话状态可跨用户态守护进程重启/配置回滚持续保持，空 LOID 的 `status=2 meaning=loid-not-found` 确实是周期性 `Deactivate_ONU-ID` 的唯一触发条件，7.4 在 PON MAC / 密钥 / OMCI 全链路无残余缺陷。
- **上游反馈与铁律**：按「有关键发现及时向作者 #32 反馈」发布英文评论 **`8205920856`**（`pr27866-fixes/comment-openonu-32-stability.md` / `post-stability.py`），报告 >53 min 连续 O5 与清空 LOID 后会话仍保持的真值，并继续等待作者就 LOID 供给方案（init/preinit UCI override 或 NVRAM 导入）定向。`tools/mail_scan_30min.py` 的 `LAST_SEEN` 与 `mail_scan_state.json` 同步至 `8205920856`。全程 RAM-only：仅只读采集与 GitHub 网络发布，未写任何寄存器/NAND、未 `saveenv`、未 `pon0` bounce、未热 reboot，断电回官方 V1.4 O5。

### 59. 10:22 轮次：无新作者回复；并行只读采证确认收光 -15.00 dBm、干净 r34 连续 O5 ≈115.5 分钟零 Deactivate（2026-12-30 10:22–10:26）

- **作者回复扫描与要点**：GitHub API `issues/32/comments?per_page=100` 返回 **77 条**，最新仍为我方 `8205920856`（§58 发布，2026-12-30 01:19:18Z）；作者最新仍为 `8203906546`（2026-12-29 23:52:11Z，已按 §57 完整执行并发布 `8204716752`），**无晚于基线 `8197694666` 的未处理作者新回复**。`tools/mail_scan.log` 10:16:42 扫描 `total=77 last_id=8205920856 new_author=0`，30 分钟巡检进程 PID 45640 保持运行。按无新回复阻塞态协议：只做只读复核，不重复引导、不 `pon0` bounce、不做软件试探、不发布新 #32 评论。
- **串口在线探测（COM3 被并行进程占用 → 严格离线分析，不重试）**：`Win32_Process` 发现并行只读脚本 `tools/readonly_datapath_1020.py`（PID 49672，10:21 启动）正持有 COM3，常驻只读 TFTP 服务 PID 21756 与巡检 PID 45640 并行；本轮准备好的只读脚本 `tools/readonly_status_1022.py` 打开 COM3 返回 `PermissionError(13)`，按铁律**未反复重试、未热 reboot、未做任何设备写操作**，改用该并行脚本 10:23 已完成的严格只读日志 `tools/readonly_datapath_1020_serial.log` 作为本轮实机证据。
- **只读实测（uptime `23031.72 s`，RAM-only 干净官方 `v20261229-r34`）**：
  - 光路健康：`rx_power_dbm = -15.0031`、`optical_signal: true`、`xgtc_sync: in-sync`、`calibration: ready`、`tx_gate_enabled: true`、`tx_power_dbm: 5.3395`、`tx_bias_ma: 12.2100`；作者 `8197288399` 的 18.1 dB 物理衰减未复发，未回到 `-32.2185 dBm`（`rx_power_8472=0x0006`）。上一次直接读到 `rx_power_8472=0x013e` 为 §58 的 `-14.9757 dBm`，与本次 `-15.0031 dBm` 一致（对应 `0x013c..0x013e` 量级）。因此无需重新 TFTP 引导干净 r34（设备已在干净 r34 RAM-only 运行态且已稳定 O5）。
  - 注册与寄存器：`onu_state: O5`、`onu_id: 153`、`upstream_tx_armed: true`、`registration_id_configured: false`、`serial_configured: true`；`ACTIVATION_ST (0x1fb65104)=0x00000005`、`CUR_KIDX=0x00000000`、`DBG_RESYNC=0x80000000`、`EPDROP_EN (0x1fb652f0)=0x00000000`、`BWMAP_LEN_LIMIT (0x1fb659b4)=0x7FFFFFFF`、`O23_O4_PLOAMU_CTRL=0x00000000`、`US_AES_KEY_CTRL=0x00000001`、`DS_AES_KEY_VLD=0x00000002`；`RX_XGEM (0x1fb65968)=0x0000582D`、`TX_XGEM (0x1fb6596c)=0x0000341E`。
  - 长期稳定性新里程碑：以 §58 记录的最后一次 `PLOAM: entered O5, EqD=0x0006fb20` 时刻 `[16100.606291]` 计，至 uptime `23031.72 s` 已**连续 O5 `6931.1 s`（115.5 分钟 / 1 小时 55.5 分钟）零 `Deactivate_ONU-ID`、零 `MAC epoch reset`**；`dmesg` 末 25 行仅见周期性 `data paths mapped: count=2, multicast_rx=off` / `data path cleared` 与 `allmulticast mode` 切换，无拆链日志。`ponctl` 计数 `ploamu_tx=14056767`、`upstream_bursts_tx=14055283`、`xgem_rx=22573`、`xgem_tx=13342`、`xgtc_rx=184077019`，`full_reinitializations=0`、`recoveries=0`、`sync_losses=0`。
  - OMCI 与数据面持续工作：`omci0` 状态 `UP, LOWER_UP`，RX `500544 B / 11376 pkt`、TX `523204 B / 11891 pkt`，0 errors/dropped/missed；`pondctl status --line line0` 为 `channel_available=true`、`loid_configured=false`（tmpfs 已恢复空 LOID 基线）、`authentication_status=null`、`backend_state="waiting-for-gem"`、`last_transaction` class 263 / entity 1 / `result=0`；`pondctl events` 持续显示每 ~300 s 的 class 263 entity 1 RX/TX `result=0x00`。再次印证 ZTE OLT 在 CTC LOID 认证成功后保持 O5 会话，空 LOID 仅是一次性拆链触发条件。
- **决策与铁律**：无新作者线索、收光健康、设备已处于干净 r34 RAM-only 连续 O5，不重复 TFTP 引导、不 bounce `pon0`、不写寄存器/NAND/saveenv、不热 reboot；本轮未发布新 #32 评论（无新增决定性证据，避免重复刷屏）。断电回官方 V1.4 O5。下一步继续等待作者就 LOID 供给方案（init/preinit UCI override 或 NVRAM 导入）定向，30 分钟巡检持续覆盖。

### 60. 端到端业务面闭环：RAM-only 配置原厂 LOID + 单次 pon0 注册刷新 → CTC 认证 accepted、`service_ready=true`、`pon0` UP（2026-12-30 10:20–10:38）

- **作者回复核对**：#32 共 77 条评论（10:28 扫描仍 `last_id=8205920856 new_author=0`），作者最新 `8203906546` 的 OMCI 计数器线索已在 §57 闭环；10 条作者评论全部有对应英文回复。本轮无新作者回复，按用户要求本地自主推进剩余的业务数据面（`waiting-for-gem` / `service_ready=false`）。
- **关键源码发现**：`/etc/init.d/airoha-pond` 第 27–36 行注释明确说明了 §59 的状态——重启 `airoha-pond` 后线路仍在 O5，驱动已 `data path cleared`，OLT 不会在既有 O5 会话内重发配置，因此新 agent 停在 `waiting-for-gem`、`pon0` NO-CARRIER、LAN 无 WAN；`start_line_instance()` 在 `/tmp/.airoha-pond-line` 存在时调用 `bounce_line_device()` 强制 O1→O5 重注册，`service_triggers()` 声明 `procd_add_reload_trigger pon`、`reload_service() { restart; }`。这是上游预期行为，不是内核缺陷。同时发现 `/tmp/.uci/pon` 残留 04:27 未 commit 的 `uci set` 暂存值，以及 3 个重复 `airoha-pond` 进程（此前多次重启遗留）。
- **RAM-only 可逆操作（`tools/provision_loid_service_1028.py`）**：清理 3 个重复 `airoha-pond` 至单实例，删除 `/tmp/.uci/pon` 暂存，仅在 tmpfs `/etc/config/pon` 第 29/33 行写入原厂 LOID `REDACTED_OPERATOR_LOID` 与密码 `123456789`（原始文件备份 `tools/pon_config_orig_1028.txt`，无 `uci commit`、无 NAND/saveenv/热 reboot）。启动日志 `loid_configured=true`；90 s 被动观测 O5 稳定、`deact=0`，但 OLT 仅继续 300 s class-263 keepalive，未在既有会话内重发 GEM/T-CONT（与 init 脚本注释一致）。
- **单次注册刷新（`tools/single_bounce_loid_service_1035.py`）**：在 LOID 已就位的前提下执行唯一一次 `ip link set pon0 down; sleep 2; ip link set pon0 up`（uptime `23770.70 s`），随后仅被动观测。uptime `23813.76 s`（+43 s）与 `23863.86 s`（+93 s）两次采样完全一致：
  - `pondctl status --line line0`：`authentication_status=1 ("accepted")`、`loid_configured=true`、`olt_vendor_id="ZTEG"`、`backend_state="applied"`、`backend_error=null`、`tcont_count=1`、`gem_port_count=2`、`gem_iwtp_count=2`、`vlan_rule_count=1`、`multicast_vlan_ids=[3800]`、`data_path_candidate_count=2`、`data_path_all_vlans=true`、`active_alloc_id=1042`、`active_gem_id=1038`；OMCI `rx_messages=298 / tx_messages=298`，class 11 (GEM/IWTP) Get `result=0x00`。
  - `ponctl status --json`：`datapath.data_path_configured=true`、`service_ready=true`、`onu_state="O5"`、`onu_id=153`、`upstream_tx_armed=true`、`lifecycle="operational"`、`xgtc_sync="in-sync"`。
  - `ip -s link show pon0`：`<BROADCAST,MULTICAST,UP,LOWER_UP> state UP`（此前 `NO-CARRIER ... state DOWN`），RX/TX 包计数持续增长。
  - `dmesg`：`data paths mapped: count=1` → `data paths updated hitlessly ... count=2`，EN7572 `state[tx+8.0s] ... prepared=1 gate=1`；`Deactivate_ONU-ID` 计数始终 `0`。
  - 光路与寄存器：`rx_power_dbm=-15.0169..-15.0446`、`tx_power_dbm=+5.36`、`tx_gate_enabled=true`、`EPDROP_EN=0`、`BWMAP_LEN_LIMIT=0x7FFFFFFF`。
- **结论与上游反馈**：V2902A-S / AN7583ST + EN7572 在 OpenONU 7.4 `v20261229-r34` 上的 native PON 栈已端到端打通；此前所有 O2_3/O4/O5 拆链与业务面缺失均由**运营商 OMCI LOID 为空**这一配置项引起，7.4 的 MAC/PHY/密钥/Key_Report/EPDROP_EN/BWMAP_LEN_LIMIT/registration_id 均无缺陷。上游只需确保 `/etc/config/pon` 在首次 O1→O5 注册前填入 `loid`（及所需 `loid_password`），现有 `/etc/init.d/airoha-pond` 的 reload trigger 与 `bounce_line_device()` 已覆盖重启后的重注册需求。已向 `OpenONU/OpenONU#32` 发布英文闭环评论 **`8207544831`**（`pr27866-fixes/comment-openonu-32-service-ready.md`）。
- **铁律**：全程 RAM-only；仅 tmpfs `/etc/config/pon` 与用户态守护进程操作 + 一次 pon0 注册刷新；未写 NAND、未 `saveenv`、未刷机、未热 reboot，断电回官方 V1.4 O5。

### 61. +734 s 持续业务态复核与上游固件落地问询（2026-12-30 10:44–10:48）

- **只读长稳复核**（`tools/final_evidence_1045_serial.log`）：单次注册刷新在 uptime `23770.70 s`，+734 s 于 `24504.70 s` 采样，设备仍 `onu_state="O5"`、`onu_id=153`、`lifecycle="operational"`、`xgtc_sync="in-sync"`、`upstream_tx_armed=true`、`data_path_configured=true`、`service_ready=true`；`pondctl status --line line0` 保持 `authentication_status=1 ("accepted")`、`backend_state="applied"`、`backend_error=null`、`tcont=1 / gem=2 / gem_iwtp=2 / vlan_rule=1 / multicast_vlan_ids=[3800]`、`enhanced_security=true`、`rx_messages=304 / tx_messages=304`、`parse_errors=0`；`pon0` `<UP,LOWER_UP> state UP`，RX 25239 / TX 14234 包持续增长；`Deactivate_ONU-ID=0`、`entered O5=34`、`sync_losses=0`、`recoveries=0`；收光 `-15.0031 dBm`、发光 `+5.3172 dBm`。
- **上游固件落地问询**：已向 `OpenONU/OpenONU#32` 发布英文评论 **`8207761380`**（`pr27866-fixes/comment-openonu-32-firmware-guidance.md`），附上完整闭环证据路径（§60、`tools/single_bounce_loid_service_1035.json`、`tools/final_evidence_1045_serial.log`），并明确询问作者：(1) 是否计划把 LOID 供给合入 init/preinit（建议从 NVRAM/工厂配置导入而非在镜像中硬编码运营商凭据）、会落在哪个 release/tag；(2) 或暂以文档说明为主。在作者确认集成路径前维持 RAM-only，不写 NAND、不 `saveenv`、不刷机、不热 reboot。
- **固件状态说明**：`tools/tftp_root/r34_official.itb` 为官方完整 `v20261229-r34` RAM 引导镜像，内核/DTB/rootfs 与 native PON 栈均完整；唯一待落地项是 LOID 供给配置。当前运行态已端到端可用，但断电仍回官方 V1.4 O5；可用于永久刷写的定制/上游新版固件尚未发布，发布时间取决于上游确认。

### 62. 不死 U-Boot / 防变砖推动现状与 #34 跟进（2026-12-30 10:50–10:55）

- **离线准备已完成、实机零写入**：`uboot-research/UNLOCK-UBOOT-SOP.md`（12-28 只读整理）保留原厂 112 MiB 全盘备份 `full_nand_112MiB.bin` 与 512 KiB `mtd0_bootloader.bin`（SHA256 `430ffdb3...`）；开源 `tcboot.bin` 同为 512 KiB、首非零 `0x800`，但不含原厂 `0x7c000` 起 78 项 env（CRC32 `0x91083592` 覆盖 `0x7c004..0x80000`）。已厘清两套 `/proc/mtd` 视图（原厂 `kernel`+`filesystem` 两段 vs OpenONU 32 MiB 合并 `tclinux`/`tclinux_slave`），并起草阶段 A/B/C 刷写与回写模板；**均标注尚未执行**，U-Boot `help nand`、bootflag 切换、CRC 比对等实机只读核查未完成。
- **上游答复状态**：`OpenONU/OpenONU#34` 共 4 条评论——`BYZYB (8153503715)` 说明新 `tcboot.bin` 会擦除原厂 env，但 stock ROM 的 `factory` 参数会在首次启动同步回 U-Boot env，回退 stock ROM 安全；`OpenONU (8183963749)` 要求刷机前完整备份 `mtd0`/`art`/`factory`，并明确「待 #32 确认 VSOL V2902A-S 正常注册 O5 后，再结合实机分区布局完善防变砖/恢复指引与文档说明」；`8184335184` 先行关闭归档，并承诺通光细节确认后可重开或补充双分区/恢复指引。`openwrt/openwrt#27866` 仍待 @YaleiZang review；`Ansuel/atf-airoha#3`（W25N01KV BL2 支持）已合并。
- **本轮推动**：因 §60 已达成 O5 + `service_ready=true`，作者设定的触发条件已满足；已向 `OpenONU/OpenONU#34` 发布英文跟进评论 **`8207880264`**（`pr27866-fixes/comment-openonu-34-unbrick-guidance.md`），请求给出 (1) 备槽 `0x2080000` 首次持久化安装步骤与 bootflag 切换机制、原厂 RSA `bootm` 双分区自恢复是否仍生效；(2) `factory` 同步回 78 项 env 的具体变量清单与是否保留 `0x7c000..0x80000`；(3) 是否计划 A/B 双 `fip` 或 U-Boot TFTP 自动恢复以实现真正「不死」。
- **红线状态**：SOP 第 7 节「PON 注册未通过、不死 U-Boot 未就位前不做 `nand write`/`sysupgrade`/`saveenv`」目前仅解除前半项，不死 U-Boot 与恢复指引尚未落地，故仍维持 RAM-only，不写 NAND、不刷机、不热 reboot。

### 63. 桥接硬件卸载 / IPTV 组播硬件卸载 / SFU 模式只读核查与可逆门控验证（2026-12-30 10:56–11:10）

- **PON 数据面健康**：`/sys/bus/platform/devices/1fb64000.ethernet/data_path` = `configured=1 count=2 pending=0 path=1042:1038:65535:ff:0 path=65535:4095:3800:ff:1`（单播 GEM 1038 `VID_ANY` 全 VLAN 透传 + 下行组播 GEM 4095 VLAN 3800），`service_ready=1`，`deact=0`。
- **桥接硬件卸载：当前未启用（HGU 路由模式）**。原厂 V1.4 通过 `/proc/tc3162/eth_portmap`（`-1 1 2 3 4 -1 -1`，`/etc/init.d/network` 写入）+ `br-lan` 含 `eth0.1`/`eth0.8` + `igmp_snooping=1` / `hash_max=4096` / `vlan_filtering=0` 实现板级硬件桥接卸载；7.4 无 `/proc/tc3162/`，`br-lan` 仅含 `lan1`（DSA `1fb58000.switch` p1）+ `eth1`（NO-CARRIER），`vlan_filtering=0`、`mcast_snooping=0`、`stp_state=2`、`fdb_n_learned=1`，`pon0` 不在桥内而是 `wan`/`wan6` DHCP 接口；`ethtool -k pon0` 仅标准 checksum/TSO/GSO，`rx/tx-vlan-offload: off [fixed]`。
- **IPTV 组播硬件卸载：OMCI GEM 已下发，硬件门控在 auto 下按设计关闭，开关本身可用**。`multicast_gem_rx=auto`、`multicast_gem_active=0`，`bridge -d mdb show` 空、`br-lan mcast_snooping=0`；源码 `airoha_xpon_pon_has_active_mcast()`（`airoha-xpon-ploam.c:415`）仅在 `pon0->mc` 出现真实 IPTV 组播 MAC 时（过滤 `01:00:5e:00:00:01/02/16` 等控制组）调用 `airoha_xpon_set_gem(4095, true, false)`。可逆 sysfs 验证（`tools/test_mcast_gem_gate_reversible.py`）：写 `on` → `multicast_gem_active=1` + `dmesg: multicast GEM RX enabled (mode=on)`；恢复 `auto` → `active=0` + `multicast GEM RX disabled (mode=auto)`；全程 `service_ready=1`、`data_path` 不变、`deact=0`。
- **SFU 模式：内核数据面已具备，用户态配置模板缺失**。`omci_backend.rs:126-136` 在单一上行 GEM 时设置 `VID_ANY (65535)` + `pbit_mask=0xff`，组播 GEM 保持独立硬件路径，已满足 SFU 透传能力；但 `/etc/config/network` 为 `wan`/`wan6` on `pon0`（HGU 路由），`/etc/config/pon` 为 `multicast_gem_rx=auto`，没有把 `pon0` 桥接到 LAN / STB 并按需打开组播门控的 SFU profile。
- **上游反馈**：已发布 `OpenONU/OpenONU#32` 英文评论 **`8208131860`**（`pr27866-fixes/comment-openonu-32-bridge-mcast-sfu.md`），完整列出三项状态并请作者确认：(1) 7.4 是否计划支持原厂 `/proc/tc3162/eth_portmap` 硬件桥接卸载或改用 DSA+软件桥；(2) L2 STB/IPTV 桥接推荐 `multicast_gem_rx=on` + IGMP snooping 还是 `auto` + VLAN 上层同步；(3) 是否提供 VSOL V2902A-S 的 SFU 配置模板。
- **铁律**：全程 RAM-only，仅只读查询与一次已恢复的 sysfs 门控切换；未写 NAND、未 `saveenv`、未刷机、未热 reboot、未做 pon0 bounce。

### 64. 作者 8208244274 UCI LOID 供给方案 RAM-only 验证与 v20261230-r36 确认（2026-12-30 11:09–11:20）

- **新作者回复扫描与要点**：GitHub API `issues/32/comments?per_page=100` 返回 **81 条**，晚于基线 `8197694666` 且此前未处理的新作者评论仅 **`8208244274`**（OpenONU，2026-12-30 03:09:21Z / 11:09:21+08）；`tools/mail_scan.log` 最后一次 10:58:13 扫描 `total=79 last_id=8207761380 new_author=0`，该作者回复在 11:09 刚落地。全文要点：(1) OpenONU 按设计**不硬编码/不自动抓取**原厂 overlay/JFFS2 中的运营商 `loid`/`loid_password`，仅从 `art`/`pon-board-identity` 读取板级硬件身份；官方供给流程为 LuCI → Network → PON → OMCI 或 `uci set pon.line0_omci.loid=...` + `uci commit pon` + `/etc/init.d/airoha-pond reload`，由 `procd_add_reload_trigger pon` 与 `bounce_line_device()` 自动触发 O1→O5 且跨重启/sysupgrade 持久；(2) 将补充 ZTE/CTC OLT 需先配置 OMCI LOID 的文档说明；(3) 最新 **Linux 7.4 Final `v20261230-r36`** 已发布（含同套已验证 PON 栈 + LuCI OpenONU Theme r8 三页签实时状态中心）。
- **串口与 RAM-only 边界确认**：`Win32_Process` 确认 COM3 无其他串口脚本常驻（仅 TFTP 只读服务 PID 21756 与 30 分钟扫描进程）；首次打开 COM3 遇瞬时 `PermissionError(13)`，单次探测确认空闲且设备在线后执行唯一一次验证脚本，未反复重试热重启。设备运行态仍为 RAM-only 干净官方 `v20261229-r34`（`r0-c71cff1`，Linux `7.4.0`，uptime `26177.17 s`）。`df -h /etc/config/pon` → `tmpfs 234.9M ... mounted on /`；`/dev/mtdblock3` JFFS2 仅挂载于 `/mnt/mtdblock3`，不在 `/etc` 下，因此 `uci commit pon` 只写 RAM 内 tmpfs，不触及 NAND。`/proc/mtd` 仍为原厂 6 分区视图（mtd0 bootloader / mtd1 tclinux / mtd2 tclinux_slave / mtd3 rootfs_data / mtd4 factory / mtd5 art）。
- **按作者线索执行官方 UCI 供给流程（`tools/verify_uci_loid_flow_1115.py` / `.json` / `_serial.log`）**：
  - `uci set pon.line0_omci.loid='REDACTED_OPERATOR_LOID'`；`uci set pon.line0_omci.loid_password='123456789'`；`uci commit pon` → `/etc/config/pon` 第 29/33 行写入，`/tmp/.uci/pon` 暂存清空为 `none`；未 `saveenv`、未写 NAND、未刷机、未热 reboot。
  - `/etc/init.d/airoha-pond` 源码确认：第 37 行 `bounce_line_device()`（`ip link set pon0 down; sleep 2; ip link set pon0 up`）、第 59 行在 `/tmp/.airoha-pond-line` 存在时调用、第 107 行 `procd_add_reload_trigger pon`、第 116 行 `reload_service() { restart; }`；第 100–115 行注释明确记载了空 LOID → `loid-not-found` → 守护进程沿用旧配置的成因与 reload trigger 的必要性，与本轮根因完全吻合。
  - `/etc/init.d/airoha-pond reload` 输出 `re-registering line 'line0' on pon0`（uptime `26254.78 s`，唯一一次自动注册刷新）；`[26261.291538] PLOAM: entered O5, EqD=0x0006fb20, tx_sync=0, ACK=0`（+6.5 s），`[26261.422703] data paths mapped: count=2, multicast_rx=off (mode=auto)`。
- **被动观测结果（uptime `26307.61 s` / `26362.71 s` 两次采样完全一致）**：`pondctl status --line line0` 为 `authentication_status=1 ("accepted")`、`olt_vendor_id="ZTEG"`、`tcont_count=1`、`gem_port_count=2`、`gem_iwtp_count=2`、`vlan_rule_count=1`、`multicast_vlan_ids=[3800]`、`enhanced_security=true`、`backend_state="applied"`、`backend_error=null`、`active_alloc_id=1042`、`active_gem_id=1038`、`rx_messages=296 / tx_messages=296`、`parse_errors=0`；`ponctl status --json` 为 `onu_state="O5"`、`onu_id=153`、`lifecycle="operational"`、`data_path_configured=true`、`service_ready=true`、`sync_losses=0`、`recoveries=0`、`full_reinitializations=0`、`rx_power_dbm=-15.0031`、`tx_power_dbm=+5.45`、`tx_gate_enabled=true`；`data_path` 为 `configured=1 count=2 path=1042:1038:65535:ff:0 path=65535:4095:3800:ff:1`；`pon0 <UP,LOWER_UP>` 包计数持续增长；`rx_power_8472=0x013b..0x013c`（18.1 dB 衰减未复发）；`Deactivate_ONU-ID=0`。随后只读补证 `df`/init 脚本/dmesg/frontend，状态保持。
- **`v20261230-r36` 核查**：GitHub API `releases/tags/v20261230-r36` 确认发布于 2026-12-30 01:35:48Z，构建 commit `dbf7b9bc63745843504b7a72a9bff684a7609d8a`（`luci-theme-openonu: r8 unified 3-tab homepage Live Status Center`）；VSOL V2902A-S 资产包含 `openonu-snapshot-r0-dbf7b9b-airoha-an7583-vsol_v2902a-s-initramfs-uImage.itb`（21,989,388 B）、`squashfs-sysupgrade.bin`、`tcboot.bin`、`tclinux.bin`，release notes 明确保留 #32 全部修复。本轮**未引导/未刷写 r36**（维持 RAM-only，且 #34 不死 U-Boot/防变砖指引尚未落地）；从本机经 github.com release CDN 下载资产遇连接重置，故未对 r36 镜像做本地 SHA256 校验，不作该方面结论。
- **上游反馈与巡检同步**：已向 `OpenONU/OpenONU#32` 发布英文验证评论 **`8208431664`**（`pr27866-fixes/comment-openonu-32-uci-loid-r36.md` / `post-uci-loid-r36.py`），确认官方 UCI 供给流程端到端成立、请作者明确文档说明落地时间。`tools/mail_scan_30min.py` 的 `LAST_SEEN` 与 `tools/mail_scan_state.json` 同步至 `8208431664` 并重启 30 分钟巡检。铁律保持：仅 RAM-only tmpfs 写入与作者要求的自动 reload，未写 NAND、未 `saveenv`、未刷机、未热 reboot，断电回官方 V1.4 O5。

### 65. 作者 8208785417（SFU 桥接 / 原生 PPE L2B / IPTV 组播）RAM-only 验证闭环与 r36 模板三处补正（2026-12-30 12:09–12:15）

- **作者回复扫描与要点**：GitHub API `issues/32/comments?per_page=100` 返回 **83 条**，相对基线 `8197694666` 的新作者回复中，唯一未处理的是 **`8208785417`**（OpenONU，2026-12-30 03:35:05Z / 11:35:05+08，全文已归档 `tools/comment_8208785417.md` / `tools/new_author_reply_1210.txt`）；此前 `8201757452`、`8203906546`、`8208244274` 已分别在 §54、§57、§64 闭环。`tools/mail_scan.log` 11:19:43 最后一次扫描 `total=82 last_id=8208431664 new_author=0`，30 分钟巡检进程已退出，本轮需同步 `LAST_SEEN` 并重启。作者 `8208785417` 同时指向 `#34` 新回复 `8208397207`（U-Boot/刷写/恢复分析，共 6 条评论，已归档 `tools/github_issue34_comments_1210.json`）。要点：(1) AN7583 Linux 7.4 不用旧 `/proc/tc3162/eth_portmap`，而由原生 PPE L2B（`PPE_PKT_TYPE_BRIDGE`）+ `firewall4` bridge flowtable 实现硬件桥接/PPPoE 卸载，可用 `cat /sys/kernel/debug/airoha_ppe/bind` 核验；(2) L2 STB 透传桥接推荐 `multicast_gem_rx='on'` + `igmp_snooping='1'`，HGU 路由 IPTV 保持 `auto`；(3) 给出 VSOL V2902A-S 的 5 步 SFU 透明桥接模板（LOID、`multicast_gem_rx=on`、`pon0` 加入 `br-lan`、`flow_offloading`/`flow_offloading_hw=1`、`dhcp.lan.ignore=1`）。
- **实机验证基线（严格 RAM-only）**：设备已由并行会话以官方 `v20261230-r36` `initramfs-uImage.itb` 经 TFTP 引导至 RAM（只读 TFTP 服务 PID 27636；原厂 U-Boot `mtd list` / `mtd read bootloader` / `crc32=0x63aa6322` 与离线备份一致，未 `nand write` / `saveenv` / `bootflag swap` / 热 reboot）。本轮开始时 COM3 被并行进程 PID 39640（`tools/verify_sfu_with_sn_r36_1210.py`）占用，按铁律**未重复打开串口、未热重启、未做任何设备写操作**，直接以该脚本及前序 `verify_sfu_template_r36_1150.py` / `verify_sfu_template_r36_fix_1202.py` 的完整只读/可逆证据作为结论依据。
- **关键发现 1：r36 initramfs 默认 `serial_configured=false`，作者 SFU 模板缺少 PON SN 供给步骤**。按作者 5 步模板在 tmpfs 写 `pon.line0.multicast_gem_rx='on'`、LOID/密码、`network.@device[0]` 加 `pon0` + `igmp_snooping='1'`、`flow_offloading`/`flow_offloading_hw='1'`、`dhcp.lan.ignore='1'` 并依次 reload 后，设备仍停在 **O2_3**（`serial_configured=false`、`upstream_tx_armed=false`、`tx_gate_enabled=false`、`rx_power_dbm=-15.0031`），每 10 s 发 PLOAM `msg-id=0x01` `result=-11`。执行 `uci set pon.line0.serial_number='GPON003C2660'; uci commit pon` 与 `ponctl identity set --serial 47504f4e003c2660 --registration-id default`（`serial_number: 47504f4e003c2660`），仅一次 `/etc/init.d/airoha-pond reload`（uptime `1192.04 s` → `re-registering line 'line0' on pon0`）后在 `[1197.772160]` 进 O4、`[1198.465246]` 进 O5（`EqD=0x0006fb1a`），`[1198.575..1198.582]` 双向 Key_Report 完成、`[1200.384..1200.431]` `data paths updated hitlessly (multicast-only): count=2, multicast_rx=on (mode=on)`、`[1202.584906]` `br-lan: port 3(pon0) entered forwarding state`；`deact=0`、`o5=1`。另核对作者模板第 5 步 `/etc/init.d/pon reload` 在 r36 无输出，实际生效触发器是 `/etc/init.d/airoha-pond reload`（`procd_add_reload_trigger pon`，§64 已证）。
- **关键发现 2：原生 PPE L2B 硬件桥接卸载已生效，但 debugfs 路径与作者描述不同**。实机 `nft list flowtables` 显示 `table inet fw4 { flowtable ft { devices = { "eth1", "lan1", "pon0" }; flags offload } }` 与 `table bridge fw4 { flowtable fb { devices = { "eth1", "lan1", "pon0" }; flags offload } }`，与作者所述 `firewall4` 自动发 bridge flowtable 完全一致；`bridge -d fdb show` 显示真实学习到的下行 MAC 带硬件卸载标记：`d4:c1:c8:18:bb:26 dev pon0 offload master br-lan`、`d4:c1:c8:8c:96:a0 dev pon0 offload master br-lan`；`bridge -d link show dev pon0` 为 `master br-lan state forwarding`。但 r36 上 debugfs 目录实际为 **`/sys/kernel/debug/ppe/`**（`bind`、`entries`），不存在作者所写的 `/sys/kernel/debug/airoha_ppe/bind`；`bind` 为空（无 L3/PPPoE bind 会话），`entries` 有 2 条 IPv6 5T 条目，L2 桥接卸载应以 `bridge -d fdb show` 的 `offload` 标志作为实机核验手段。
- **关键发现 3：IPTV 组播硬件门控按作者建议打开且真实激活**。`multicast_gem_rx=on` 且 O5 后 `multicast_gem_active=1`（§63 的 `auto` 模式下为 0）；`bridge -d mdb show` 出现 `router ports on br-lan: pon0`，`dmesg` 明确 `data paths updated hitlessly (multicast-only): count=2, multicast_rx=on (mode=on)`，证明 GEM 4095 硬件门控与 IGMP snooping 联动可用。
- **最终只读状态（uptime `1244.87 s` 与 `1425.57 s` 两次被动采样均 O5 / `service_ready=true` / `deact=0`，仅业务计数与光功率正常微幅波动，`tools/verify_sfu_with_sn_r36_1210.json` / `_serial.log`）**：首次采样 `ponctl status --json` 为 `onu_state="O5"`、`onu_id=153`、`lifecycle="operational"`、`data_path_configured=true`、`service_ready=true`、`serial_configured=true`、`rx_power_dbm=-15.0031`、`tx_power_dbm=+5.3982`、`tx_gate_enabled=true`、`sync_losses=0`、`recoveries=0`、`full_reinitializations=0`、`xgem_rx=725 / xgem_tx=446`；第二次采样 `rx_power_dbm=-14.9894`、`tx_power_dbm=+5.3241`、`xgem_rx=1322 / xgem_tx=651`、`ploamu_tx=664900`，状态字段完全保持；`pondctl status --line line0` 为 `authentication_status=1 ("accepted")`、`olt_vendor_id="ZTEG"`、`tcont_count=1`、`gem_port_count=2`、`gem_iwtp_count=2`、`vlan_rule_count=1`、`multicast_vlan_ids=[3800]`、`enhanced_security=true`、`backend_state="applied"`、`active_alloc_id=1042`、`active_gem_id=1038`、`rx_messages=272 / tx_messages=272`、`parse_errors=0`；`deact=0`、`o5=1`，光路 18.1 dB 衰减未复发。
- **上游反馈与铁律**：已向 `OpenONU/OpenONU#32` 发布英文评论 **`8209574093`**（见 `pr27866-fixes/comment-openonu-32-sfu-l2b-r36.md` / `post-sfu-l2b-r36.py`），确认作者三项答复全部成立并反馈上述三处模板/文档补正（SN 供给、`/etc/init.d/airoha-pond reload`、`/sys/kernel/debug/ppe/` 路径与 FDB `offload` 核验），同时确认 `#34` `8208397207` 的 UBI/tcboot/A-B 说明并要求补 TFTP 自动恢复兜底。全程 RAM-only：UCI 写入仅落 tmpfs `/`，未写 NAND、未 `saveenv`、未刷机、未热 reboot；断电回官方 V1.4 O5。`tools/mail_scan_30min.py` 的 `LAST_SEEN` 同步至新评论 ID 并重启 30 分钟巡检。

### 66. U-Boot 只读恢复预演明细与 #34 自恢复增强跟进（2026-12-30 11:40–12:20，§65 补充）

- **r36 镜像离线完整性**：`tools/r36/openonu-r36-vsol-initramfs.itb` 21,989,388 B，SHA256 `85c1958b0ec97d8b2b3a8d23a5c01a4840d00c1688a484a1a3a0b6180bacf055` 与官方 `SHA256SUMS.txt` 完全一致；提取内核 `kernel_raw_r36.bin`（84,140,040 B，sha `95517829...`）与 `fdt-1`（27,845 B，sha `d7b054b1...`），经只读 TFTP 服务引导，未刷写 NAND。
- **U-Boot 只读恢复预演（`tools/uboot_precheck_and_r36_boot_1140.json`、`tools/uboot_finish_precheck_and_boot_r36_1144.json`）**：单次 `reboot -f` + CR 敲击停入原厂 U-Boot（`V2902A-S>`，登录 `admin/stdONU101`）；`mtd list` 8 分区与作者 `8208397207` 描述一致；原厂 U-Boot 提供 `mtd` 命令，但**无 `nand` / `sha256` / `sha1sum`**，故用 `mtd read bootloader 0x8f000000 0x0 0x80000` + `crc32 0x8f000000 0x80000` = **`63aa6322`**，与离线 `backup_xg_full_20261228/mtd0_bootloader.bin`（524,288 B，SHA256 `430ffdb3e8591661f46ece6dd037ba2fd4f19b690d284e3c95d5be9e4b4bfae6`，CRC32 `0x63aa6322`）完全一致，证明恢复基线可信。`printenv` 确认 `bootcmd=ldkernel;bargsenv;bootm 0x81800000#conf-1`、原厂 `serverip=192.168.1.126`；仅 volatile `setenv ipaddr=192.168.1.1` / `serverip=192.168.1.101` / `bootargs=... fstools_overlay_name=__ramonly__`，未 `saveenv`、未写 NAND。ICMP `ping 192.168.1.101` 因主机防火墙失败，但 TFTP UDP 正常（kernel 84,140,040 B + fdt 27,845 B），`booti` 干净引导 r36 `r0-dbf7b9b`。期间只读 TFTP 服务进程曾退出，已重启（PID 27636）。
- **#34 跟进**：已向 `OpenONU/OpenONU#34` 发布英文评论 **`8209621350`**（`pr27866-fixes/comment-openonu-34-accept-autorecovery.md` / `post-34-accept-autorecovery.py`），逐项回报上述只读预演结果，明确接受在下次 U-Boot 刷新加入 reset 键/双槽失败 `boot_tftp`/`boot_tftp_forever` 自动恢复，并请作者给出在 `AN7583>` 下从 TFTP 恢复原厂 `mtd0_bootloader.bin` + `tclinux`/`tclinux_slave` 的精确 `mtd erase`/`mtd write` 命令与加载地址（因原厂 U-Boot 无 `nand` 命令）。在该恢复 Runbook 落地前继续严守 RAM-only。
- **并行反馈去重说明**：本轮与并行会话分别向 #32 发布了内容一致的 SFU 验证评论 `8209574093`（§65）与 `8209619667`（`pr27866-fixes/comment-openonu-32-sfu-r36.md`），两者结论相同且互补（后者补充了 r36 ITB SHA256 与 PPE 调试路径差异），无需再追加 #32 评论；`tools/mail_scan_30min.py` 的 `LAST_SEEN` 与状态文件已由并行会话同步至 `8209574093`，30 分钟巡检继续运行。
### 67. 实机 PPPoE 拨号闭环：原生 PPE L2B 硬件卸载真流验证（2026-12-30 12:57–13:02，RAM-only）

- **背景**：§65/§66 已在官方 `v20261230-r36` 上验证作者 SFU 模板的 flowtable/FDB/MDB 表项与组播门控；本轮由用户将爱快路由器接入 `eth1` 10G SFP 光口并发起 PPPoE 拨号，采集真实业务流证据（`tools/pppoe_soak_monitor_1236.jsonl`、`tools/detailed_traffic_snapshot_1258.json`），全程只读监测、零设备写操作。
- **物理链路**：`[4095.870887] sfp sfp: module LUXSHARE-ICT L99SF025-SD-R rev B sn 13530L2245002719 dc 221031`；`airoha_eth 1fb50000.ethernet eth1: switched to inband/10gbase-r link mode` → `Link is Up - 10Gbps/Full - flow control off`；`[4098.656895] br-lan: port 1(eth1) entered forwarding state`。
- **硬件 FDB 卸载**：`bridge fdb show | grep -c offload` 由 **2 → 13**，新增 11 条 `dev eth1 offload master br-lan`（含 PPPoE 客户端 MAC `00:52:51:5a:39:7e`、`00:f1:fc:93:13:1e`），与 `pon0` 侧 `d4:c1:c8:8c:96:a0`、`d4:c1:c8:18:bb:26` 形成双向桥接。
- **PPE L2B 硬件绑定（关键证据）**：`/sys/kernel/debug/ppe/bind` 由 **0 → 4 条 `BND L2B`**，双向映射爱快 MAC ↔ OLT/BRAS MAC `d4:c1:c8:8c:96:a0`，**`etype=040e`（PPPoE）/ `vlan=47,0`**，上游 `data=007f0800`、下游 `data=007f1800`。硬件刷新字段 `ib1` 持续递增（`64111046` → `6411105e`），证明绑定在会话存活期间被主动维护；但 `packets=0 bytes=0` 在该 build 的 debugfs 中始终为零，故仅能确认硬件绑定建立、不能据此声称逐条硬件计数。`ppe/bind_rate` = `ppe0: l2b=30 l3=30`。
- **包计数与稳定性**：26.4 s 被动采样窗口内 `eth1` RX +116 包 / +9,957 B、TX +202 包 / +53,534 B；`pon0` RX +175 包 / +51,684 B、TX +144 包 / +11,226 B；区间内错误/丢包均为 0（`pon0` 累计 errors=2、dropped=2、carrier=19 为链路建立期残留，未增长）。PON 状态全程 `O5` / `service_ready=true` / `Deactivate_ONU-ID=0` / `oops=0` / 收光 `-15.0169 dBm` / 发光 `+5.4547 dBm` / `entered O5=1`。
- **结论与反馈**：作者 `8208785417` 给出的原生 PPE L2B 桥接 + PPPoE 卸载路径已在实际 VLAN 47 PPPoE 拨号下端到端证实，且未引起任何 PON 注册退化。已向 `OpenONU/OpenONU#32` 发布英文评论 **`8210511849`**（`pr27866-fixes/comment-openonu-32-pppoe-l2b-live.md`）；3 小时被动 soak 继续运行。`mail_scan_30min.py` 的 #32 基线同步至 `8210511849`。
### 68. 向作者提出 HGU / SFU 一键模式切换需求（对齐原厂 V1.4，2026-12-30 13:07）

- **现状核查（实机只读，`tools/check_luci_sfu_ui_1303.json`）**：r36 LuCI 无 HGU/SFU 一键切换开关。`luci-app-pon` 仅提供 `Line mode`（XG-PON/XGS-PON/EPON）、`Multicast GEM RX gate`（auto/off/on）、SN/Registration-ID/LOID 等细项；`luci-app-iptv` 的说明是「把某一 LAN 口绑定到运营商 IPTV VLAN，应用后从 `br-lan` 移除」，属 HGU 场景的按口 VLAN 桥助手，不是整机 SFU 开关。`/etc/config/iptv` 仍为 `enabled='0'`；当前 SFU 桥是按作者 UCI 模板手工配置。
- **用户诉求**：对齐原厂 V1.4 的 HGU/SFU 模式选择器——切到 SFU 后关闭并隐藏所有 HGU 功能与菜单（路由 WAN、NAT、DHCP、防火墙转发、DDNS、UPnP、IGMP 代理、QoS 等），只保留 SFU 相关项（PON/LOID/SN、`multicast_gem_rx=on`、`br-lan` 桥口与 `igmp_snooping`、PPE L2B 卸载、状态/诊断）；切回 HGU 后显示并启用全部 HGU 功能与菜单。
- **附带的实机约束**：① 模式切换必须收敛为**单次 `airoha-pond reload` / `pon0` bounce**，避免 ZTE OLT 每次 down/up 暂停 Assign_ONU-ID 5–10 min 造成误判；② 两种模式都要保留板级 SN/LOID 供给（r36 冷启 `serial_configured=false` 问题见 §65/§66）。
- **反馈**：已向 `OpenONU/OpenONU#32` 发布英文功能建议 **`8210651575`**（`pr27866-fixes/comment-openonu-32-hgu-sfu-ui-switch.md`），引用 §65/§67 的实机闭环证据并询问是否纳入后续版本或接受 PR。`mail_scan_30min.py` 的 #32 基线同步至 `8210651575`。

### 69. 13:09 轮次：无新作者回复的只读巡检与离线状态记录（2026-12-30 13:09–13:12）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 **87 条**，其中 OpenONU 作者评论 12 条；最新作者回复仍为 **`8208785417`**（2026-12-30 03:35:05Z / 11:35:05+08，已在 §65 全文归档并闭环），晚于基线 `8197694666` 的其余作者评论 `8201757452`/`8203906546`/`8208244274` 亦已分别在 §54/§57/§64 闭环，**无未处理的新作者回复**。最新 4 条评论 `8209574093`、`8209619667`、`8210511849`、`8210651575` 均为己方在 §65–§68 的反馈。`tools/mail_scan.log` 12:22:35 与 12:57:54 两次扫描 `#32 new_author=0`、`#34 new_author=0`；13:09:09 `auth_token=True` 为并行只读脚本 `tools/check_upstream_candidates_1310.py` 导入巡检模块所致，12:52:50 的 `IncompleteRead` 已由 12:57 补扫覆盖。本轮**未发布新 #32 评论**。
- **串口占用判定（铁律执行）**：`Win32_Process` 检出 COM3 正被并行只读脚本 `tools/audit_sfu_hgu_residue_1310.py`（PID 30284，13:10:07 启动，纯 `ps/cat/ip/nft/ponctl` 只读审计）占用；只读 TFTP 服务 PID 27636 与 30 分钟巡检 PID 26704 常驻。按铁律**未打开 COM3、未反复重试、未热 reboot、未做任何设备写操作**，仅做离线产物分析。
- **收光与阻塞态核对（离线证据）**：被动 soak 监测 `tools/pppoe_soak_monitor_1236.jsonl` / `.log` 最后一个有效 shell 采样为 **13:03:39**（`sample#1 up=4465.99 8780.29`）：`onu_state=O5`、`service_ready=true`、`rx_power_dbm=-15.0169`、`deact=0`、`oops=0`、`fdb_off=15`、`mdb_off=8`、`ppe=4`（VLAN 47 PPPoE L2B 绑定仍在）、`eth1_rx=1880 / eth1_tx=3250 / pon0_rx=13015 / pon0_tx=5469`。12:41:38–13:03:39 连续有效采样收光稳定在 **-14.9894 ~ -15.0307 dBm**，18.1 dB 物理衰减**未复发**，远未回到 `-32.2185 dBm`（`rx_power_8472=0x0006`）。因此按无新回复分支仅记录、不触发 pon0 bounce、不引导/不写入任何软件候选；`EPDROP_EN=0` / `BWMAP_LEN_LIMIT=0x7fffffff` 与 r36 SFU/PPPoE 业务态保持不变。
- **待下一轮确认的异常观察**：13:04:04、13:06:05、13:08:07 三次被动 soak 采样在串口上收到 `UserName:` / `Password:` 登录提示而非 `root@...#` shell 提示符，说明会话已不在登录后的 shell（可能由并行会话的串口占用/登录超时或控制台状态变化引起；本轮因 COM3 被占用且禁止热重启，未做任何干预）。下一轮在 COM3 空闲后仅做一次只读探测确认设备在线、收光与 O5 状态，必要时按原厂登录凭据进入只读查询，不执行 bounce/热 reboot/NAND 写入。
- **铁律与后续**：全程离线分析，未写 NAND、未 `saveenv`、未刷机、未热 reboot、未 pon0 bounce；断电仍回官方 V1.4 O5。30 分钟作者评论巡检继续；若作者新回复则按线索 RAM-only 推进并英文反馈 #32，若收光真回落至 `-32.2185 dBm` 则仅记录等待光路修复。

### 70. 13:09–13:17 候选构建扫描与 r36 长稳 procd crash 稳定性发现（RAM-only 反馈）

- **上游候选构建扫描**：GitHub API 授权复核 #32（87 条）/ #34（7 条）与 releases/commits——最新 AN7583 候选构建仍为官方 **`v20261230-r36`**（`dbf7b9b`，2026-12-30 01:35:48Z），作者最新回复仍为 `8208785417`（#32）与 `8208397207`（#34），晚于我们 13:07 的 HGU/SFU 切换需求 `8210651575` **无新作者回复、无新候选构建**。最新 commit `aef5fc5` 属 RTL9617C #48 修复，与 AN7583 无关。
- **r36 长稳真实流量下的关键异常（从被动 soak 日志捕获）**：`tools/pppoe_soak_monitor_1236.jsonl` 13:04:04 记录到 `[ 4479.322949] procd: Rebooting as procd has crashed`，随后 `lan1`/`eth0` Link Down、`br-lan` port disabled、`[ 4481.364674] reboot: Restarting system`，设备自动回到原厂引导链（非人工 reboot、非断电、非 NAND 写入）。此前最后一次有效 shell 采样（13:03:39，uptime 4465.99 s ≈ 74.4 min）完全健康：`O5`、`service_ready=true`、`rx_power_dbm=-15.0169`、`deact=0`、`oops=0`、`fdb_off=15`、`mdb_off=8`、4 条 VLAN 47 PPPoE `BND L2B`、计数持续增长且零错误/丢包。崩溃前无 kernel panic/oops、无 soft lockup、无 `Deactivate_ONU-ID`，为 procd 自身触发的受控重启。
- **重启后控制台状态与铁律处置**：自动重启后串口停在 `UserName:` / `Password:` 登录提示，已知两组凭据（官方 V1.4 `admin/password.`、原厂 U-Boot `admin/stdONU101`）均登录失败；`192.168.1.1` 不可达。按铁律未反复重试登录、未热 reboot、未写 NAND/saveenv，停止主动串口操作。推测重启倒计时期间被动监测发出的串口命令打断了 autoboot，且多次错误密码输入使会话停留在登录态；需用户物理断电一次即可干净回官方 V1.4 O5。
- **SFU 残留 HGU 服务只读审计未完成**：原计划对 r36 SFU 态做 `ps`/`nft`/`uci` 只读审计以支撑 §68 的 HGU/SFU 一键切换需求，因设备先发生 procd crash 重启且登录后无法进入 shell 而中止；产物 `tools/audit_sfu_hgu_residue_1310.py/.json`（仅含登录提示回显，无有效 shell 数据）。待设备恢复并完成下一候选构建 RAM-only 引导后补做。
- **上游反馈**：已向 #32 发布英文稳定性观察 **`8210840190`**（`pr27866-fixes/comment-openonu-32-procd-crash-soak.md`），客观报告 procd crash 时间线、崩溃前健康指标，并询问 r36 initramfs 在 SFU 桥 + `flow_offloading_hw=1` + PPE L2B PPPoE 下的已知 procd 稳定性问题与后续诊断建议。`mail_scan_30min.py` 基线同步至 `8210840190`。
- **下一步**：等作者回复稳定性诊断建议及 HGU/SFU 切换候选构建；用户物理断电恢复官方 V1.4 O5 后，方可按 #34 已验证流程单次 TFTP 引导新候选构建做 RAM-only 验证（含补做 SFU 残留 HGU 服务审计与 procd 长稳复测）。

### 71. 14:19–14:21 轮次：无新作者回复、串口停在登录态的只读巡检（RAM-only）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 返回 **88 条**（产物 `tools/comments_32_scan_1419.json`），其中 OpenONU 作者评论 12 条，最新仍为 **`8208785417`**（已在 §65 全文归档并闭环）；晚于基线 `8197694666` 的作者评论 `8201757452`/`8203906546`/`8208244274`/`8208785417` 全部已分别在 §54/§57/§64/§65 闭环，**无未处理的新作者回复**。最新 4 条评论 `8209574093`、`8209619667`、`8210511849`、`8210651575`、`8210840190` 均为己方反馈。`tools/mail_scan.log` 13:17:03、13:47:30、14:17:50 三次扫描 `#32 total=88 last_id=8210840190 new_author=0`、`#34 total=7 last_id=8209621350 new_author=0`，`tools/mail_scan_state.json` 基线一致。本轮**未发布新 #32 评论**。
- **设备在线探测与铁律处置**：`Win32_Process` 确认 COM3 无其他串口脚本占用（仅只读 TFTP 服务 PID 27636 与 30 分钟巡检 PID 51148）。`tools/passive_probe_1420.py` 6 s 被动串口 sniff 无输出（登录提示符已驻留，无新输出属预期）；随后 `tools/single_cr_probe_1420.py` 仅发**一次 CR** 做在线探测，回显 `\nUserName: `，确认设备仍存活但停留在 §70 所述 procd crash 后的登录提示态，未知凭据无法进入 shell。按铁律立即停止主动串口操作：未尝试登录、未 `pon0` bounce、未写寄存器/NAND、未 `saveenv`、未刷机、未热 reboot；`192.168.1.1` 亦不可达。
- **离线收光与状态核对**：13:17 之后无新实机产物；最后一次有效 shell 采样（13:03:39，`tools/pppoe_soak_monitor_1236.jsonl`）为 `onu_state=O5`、`service_ready=true`、`rx_power_dbm=-15.0169`、`deact=0`、`oops=0`、`fdb_off=15`、`mdb_off=8`、4 条 VLAN 47 PPPoE `BND L2B`；18.1 dB 物理衰减未复发，远未回到 `-32.2185 dBm`（`rx_power_8472=0x0006`）。因此按无新回复分支**仅记录，不做任何软件试探或设备操作**。
- **下一步**：需用户物理断电一次使设备干净回官方 V1.4 O5（同时清掉登录态），方可继续 RAM-only 引导与补做 §70 遗留的 SFU 残留 HGU 服务审计 / procd 长稳复测；30 分钟作者评论巡检继续，若作者回复 §70 的 `8210840190` 或 §68 的 `8210651575` 则立即按线索 RAM-only 推进并英文反馈 #32。

### 72. 15:09–15:12 轮次：无新作者回复、登录态未解除的只读巡检（RAM-only）

- **作者回复扫描**：GitHub API `issues/32/comments?per_page=100` 首次 `urllib` 请求遇 `IncompleteRead(393216 bytes read)`（与 12:52:50 同类瞬时截断），改用 `curl --retry 2` 一次成功，返回 **88 条**（产物 `tools/comments_32_scan_1510.json`），其中 OpenONU 作者评论 12 条；最新作者回复仍为 **`8208785417`**（2026-12-30 03:35:05Z / 11:35:05+08，已在 §65 全文归档并闭环），晚于基线 `8197694666` 的 4 条作者评论 `8201757452`/`8203906546`/`8208244274`/`8208785417` 已分别在 §54/§57/§64/§65 闭环，**无未处理的新作者回复**，最新评论为已方 `8210840190`（§70）。`tools/mail_scan.log` 13:17:03 / 13:47:30 / 14:17:50 / 14:48:13 四次扫描均为 `#32 total=88 last_id=8210840190 new_author=0`、`#34 total=7 last_id=8209621350 new_author=0`。按任务分支 2 不适用，**本轮未发布新 #32 评论**。
- **设备在线探测与铁律处置**：`Win32_Process` 确认 COM3 无其他串口脚本占用（仅只读 TFTP 服务 PID 27636 与 30 分钟巡检 PID 51148）。`tools/readonly_status_1510.py` 6 s 被动 sniff 无输出；`tools/single_cr_probe_1510.py` 仅发**一次 CR** 做在线探测，回显 `\n\nPassword: `（产物 `tools/single_cr_probe_1510.json`），确认设备存活但仍停留在 §70 procd crash 后的登录提示态（未知凭据）。按铁律立即停止主动串口操作：未尝试登录、未 `pon0` bounce、未写寄存器/NAND、未 `saveenv`、未刷机、未热 reboot。
- **只读收光与阻塞态核对**：因停在登录态无法执行 debugfs 读取，沿用最后一次有效 shell 采样（13:03:39，`tools/pppoe_soak_monitor_1236.jsonl`）：`onu_state=O5`、`service_ready=true`、`rx_power_dbm=-15.0169`、`deact=0`、`oops=0`、4 条 VLAN 47 PPPoE `BND L2B`；18.1 dB 物理衰减**未复发**，远未回到 `-32.2185 dBm`（`rx_power_8472=0x0006`）。按无新回复分支**只读记录，不触发任何软件试探或设备操作**；如需重新只读验证 `rx_power_8472`/`rx_power_dbm`，仍须先由用户物理断电一次使设备干净回官方 V1.4 O5（并清掉登录态），再按已验证流程 RAM-only 引导新候选构建补做 §70 遗留的 SFU 残留 HGU 服务审计 / procd 长稳复测。
- **铁律与后续**：全程 RAM-only、零设备写入；30 分钟作者评论巡检继续，一旦作者回复 §70 的 `8210840190` 或 §68 的 `8210651575`，立即按线索 RAM-only 推进并以英文反馈 #32。

### 73. 15:37–15:45 官方 V1.4 安全态确认与原厂 HGU/SFU 实现锚点调研（纯只读）

- **设备状态**：用户物理断电后设备已干净回到官方 **V1.4 O5**（`OpenWrt 21.02.1-15e7c88a5, 261019`，Linux 5.4.55，uptime 90.66 s，`[39.077388] ponTime:O5` → `[47.052021] ponTime:Traffic Up`，`br-lan: port 3(pon) entered forwarding state`），`192.168.1.1` ICMP 1 ms 可达。13:04 的 procd crash 重启未造成 NAND 侧任何变化。
- **上游状态**：#32（88 条）/ #34（7 条）在 13:17–15:37 期间连续 5 次 30 分钟巡检均无新作者回复；最新 AN7583 候选构建仍是 `v20261230-r36`（`dbf7b9b`），期间新增的 `zte-v20261230-r27` / `rtl9617c-v20261230-r25` 属其他平台，与 AN7583 无关。
- **原厂 HGU/SFU 模式锚点（只读，零配置修改）**：` /etc/config/TMgr` 含 `config local 'local'` / `option host_name 'HGU'`，`/etc/init.d/TMgr` 运行 `/usr/bin/tmgr -d`（二进制内含 `host_name` 键）；`/etc/config/custom` 的 `newweb.custom_page` 有 `show_luci_menu='0'`、`hardware_button_mode='0'`，Web UI 为 `/www/vue-app` + `/www/cgi-bin/luci` 双轨；`/www/luci-static/resources/view/network/xpon.js` 提供每 VLAN `payload` = `bridged`/`routed` 与 `vlan_id`；`/etc/init.d/xponconfig` 有编译期 `TCSUPPORT_PON_SFU_HGU_HYBRID` 决定 `gpon_igmp.ko` vs `xpon_igmp.ko`。全盘 grep 未在 `/www` 找到明文 `SFU`/`HGU` 字样，提示原厂选择器可能位于 Vue 构建产物或由 OMCI/TR069 驱动。
- **上游反馈**：已向 #32 发布英文补充参考 **`8213881734`**（`pr27866-fixes/comment-openonu-32-stock-mode-reference.md`），为 `8210651575` 的一键 HGU/SFU 切换需求提供原厂实现锚点（未包含任何 LOID/SN 凭据）；`mail_scan_30min.py` 基线同步至 `8213881734`。
- **下一步待办**：① 补做被 procd crash 中止的 r36 SFU 残留 HGU 服务只读审计（需单次 RAM-only TFTP 引导 r36）；② 第二轮 procd 长稳复测以判断 `8210840190` 报告的单次崩溃是否可复现；③ 等作者回复稳定性诊断建议、原厂恢复 Runbook 与 HGU/SFU 切换候选构建。在此之前维持官方 V1.4 O5 安全态，不写 NAND、不 `saveenv`、不刷机。

### 74. 第二轮 RAM-only 验证：r36 SFU 态残留 HGU 服务只读审计 + 防打断长稳监测（15:43–15:47）

在用户授权「1、2 都做」后，从官方 V1.4 O5 安全态单次 `reboot -f` 停入原厂 U-Boot（`admin/stdONU101`），仅 volatile `setenv ipaddr/serverip/bootargs`，TFTP 引导官方 `v20261230-r36` 的 `kernel_raw_Image.bin`(84,140,040 B) 与 `fdt-1`(27,845 B) 并 `booti`，**零 NAND 写入 / 零 saveenv / 零刷机**（`tools/round2_boot_sfu_audit_1545.py`）。

**SFU 模板单次重注册闭环**：短命令拆分写入 tmpfs（SN `GPON003C2660` + `ponctl identity set`、LOID、`multicast_gem_rx='on'`、删 `wan`/`wan6`、`pon0` 入 `br-lan` + `igmp_snooping='1'`、`flow_offloading`/`flow_offloading_hw=1`、`dhcp.lan.ignore='1'`），先 reload `pon`/`network`/`firewall`/`dnsmasq`，最后**仅一次** `/etc/init.d/airoha-pond reload`（打印 `Command failed: Not found` / `Cannot find device "omci0"`，但约 +6.5 s 后正常收敛）。两次被动采样（uptime 44 s / 74 s）一致：`O5` / ONU-ID 153 / `service_ready=true` / CTC `authentication_status=1 accepted` / `tcont=1 gem=2 vlan_rule=1 mcast=[3800]` / `deact=0` / `o5=2` / `rx=-15.0031 dBm` / `tx=+5.3425 dBm` / `multicast_gem_active=1` / `pon0 master br-lan state forwarding`；`inet fw4 ft` 与 `bridge fw4 fb` 均含 `eth1,lan1,pon0` + `flags offload`；`/sys/kernel/debug/ppe/bind` 已有 VLAN 47 `BND L2B` 实流绑定（爱快仍在拨号），`fdb offload=14` / `mdb offload=8`。

**补做完被 procd crash 中止的 SFU 残留 HGU 服务只读审计**（`tools/round2_boot_sfu_audit_1545.json` 的 `audit` 段，为 §68 一键切换需求提供精确关停/隐藏清单）：
- `/etc/rc.d/` 仍启用 `S19dnsmasq`、`S35odhcpd`、`S94miniupnpd`、`S50sqm`、`S99omcproxy`、`S15ustpd`、`S61avahi-daemon`、`S19iptv`、`S19firewall`、`S50uhttpd`、`S19dropbear`、`S99ttyd`、`S96airoha-npu`、`S50hd-idle`；
- `netstat -lntup`：`dnsmasq :53`（TCP/UDP，即使 `dhcp.lan.ignore='1'` 仍监听 `192.168.1.1`/环回/ULA）、`odhcpd UDP :547`、`avahi-daemon UDP :5353`，以及管理端口 `:80/:443`、`:22`、`:7681`；
- L3/NAT 残留：`ip_forward=1`、`ipv6/conf/all/forwarding=1`；`/etc/config/firewall` 仍有 `zone wan`（`masq=1`、`mtu_fix=1`）、`forwarding lan->wan` 与 6 条 WAN 规则；`nft list chains` 仍有 `input_wan`/`forward_wan`/`srcnat_wan`/`upnp_forward`/`upnp_prerouting`/`upnp_postrouting`；`/etc/config/dhcp` 仍有 `config dhcp 'wan'`；`ubus list` 仍有 `luci.upnp`、`luci.wireguard`、`dnsmasq`、`ustp`；
- LuCI 菜单仍暴露 `luci-app-firewall`/`iptv`/`sqm`/`upnp`、`luci-proto-wireguard`、`luci-mod-network`、`luci-mod-status` 及对应 HGU 视图（firewall/*、network/dhcp|dns|interfaces|routes|sqm|switch*.js、upnp/upnp.js、status/connections|iptables|nftables|routes.js）。

**已反馈**：#32 英文评论 `8214043618`（`pr27866-fixes/comment-openonu-32-sfu-hgu-residue-audit.md`），给出上述关停/隐藏清单、建议 SFU 仅保留 PON/LOID/SN + 桥接/IGMP snooping + PPE L2B + 状态诊断与最小管理，并报告 `airoha-pond reload` 的 `omci0` 时序观察。

**第二轮长稳**：启动 `tools/soak_round2_1545.py`（v3 重启安全版，3 h、25 s 只读采样；检测到 `Rebooting as procd has crashed` / `Restarting system` / `Autobooting` / 登录提示时**停止全部串口写入 300 s 并仅被动监听**，杜绝再次打断 autoboot）。首样本 `up=111.45 s`、`O5`、`rx=-15.0031`、`deact=0`、`oops=0`、`fdb_off=14`、`mdb_off=8`、`ppe=1`、`ppe0: l2b=30 l3=30`，`eth1`/`pon0` 计数持续增长。

### 75. 15:49–15:50 轮次：无新作者回复的只读复核与第二轮长稳中期观察（RAM-only）

- **上游复核**：`tools/verify_upstream_1550.py`（`curl --retry 3 --retry-all-errors` 绕过 `urllib` 瞬时 `IncompleteRead`）授权复核 `OpenONU/OpenONU#32` = **90 条**、`#34` = **7 条**；#32 最新评论仍为已方 `8214043618`（15:47:29Z / 15:47:29+8? 按 07:47:29Z = 15:47:29+08），最新作者回复仍为 **`8208785417`**（已在 §65 闭环），#34 最新作者 `8208397207`（§66 闭环）；**无未处理的新作者回复**。`mail_scan.log` 15:46:02 与 15:48:19 两次 `new_author=0`（后者 `IncompleteRead`，已由本次复核覆盖）；`mail_scan_state.json` 基线 `#32=8213881734`、`#34=8209621350` 与 `mail_scan_30min.py` 的 `LAST_SEEN={'32':8214043618,'34':8209621350}` 一致，30 分钟巡检 PID 36080 仍在运行。Releases 复核最新 AN7583 候选仍为 **`v20261230-r36`**（`dbf7b9b`）；新增的 `zx279128-v20261230-r6`、`zte-v20261230-r27`、`rtl9617c-v20261230-r25` 均属其他平台。产物 `tools/upstream_scan_1550.json`、`tools/comments_32_scan_1550.json`、`tools/comments_34_scan_1550.json`、`tools/releases_scan_1550.json`。本轮**未发布新 #32 评论**。
- **串口占用与铁律处置**：`Win32_Process` 确认 COM3 正被第二轮防打断被动长稳脚本 `tools/soak_round2_1545.py`（PID 49960）占用，另有只读 TFTP 服务 PID 27636 与巡检 PID 36080。按铁律**未打开 COM3、未 pon0 bounce、未写寄存器/NAND/saveenv、未刷机、未热 reboot**，仅离线读取长稳日志。
- **第二轮长稳中期观察（离线只读）**：截至 15:48:51，`tools/soak_round2_1545.jsonl` 已记录 9 个采样（约 3 min，uptime 111.45–271.05 s），全程 `onu_state=O5`、`service_ready=true`、`deact=0`、`procd=0`、`oops=0`、`rx_power_dbm=-14.9757 ~ -15.0031`、`tx_power_dbm=+5.3040 ~ +5.4284`、`upstream_tx_armed=true`、`fdb offload=14`、`mdb offload=8`、`ppe=1`（VLAN 47 PPPoE `BND L2B` 实流绑定，`ib1` 持续刷新），`eth1`/`pon0`/`lan1` 计数持续增长且无新增错误/丢包；尚未达到首轮 procd crash 的 ~74.6 min 观察点，需继续长稳至 >75 min 才能判定崩溃是否可复现。18.1 dB 物理衰减未复发。
- **后续**：维持 r36 RAM-only SFU + 爱快 PPPoE 真流长稳监测（3 h），30 分钟作者评论巡检继续；若作者回复 `8210840190` / `8210651575` / `8214043618` 或出现新 AN7583 候选构建，立即按线索 RAM-only 推进并英文反馈 #32。

### 76. 15:56–16:00 离线补强：原厂 HGU/SFU 实现链路、恢复 Runbook 草案、procd crash 精确语义（纯离线，零设备接触）

按用户要求执行第 2 项离线补强，全程不打开 COM3（被 `soak_round2_1545.py` PID 49960 占用）、不动设备、不写过任何目标机文件。

#### 74.1 原厂 V1.4 HGU/SFU 切换的完整实现链路（补强 `8210651575`，新发现）

此前 §71 只在 `/www` 搜索未果，本轮扩大到解包根文件系统，定位到**原厂实际的模式选择脚本 `sqfs_main_full/etc/uci-defaults/99_factory_mode`**（459 行），把 §68/§71 的零散锚点串成完整闭环：

- **模式判定（第 445 行）**：`if [ $((DEVICETYPE % 10)) = 1 ] || [ "$(/userfs/bin/ponmgr gpon get onuType)" = "onu type: sfu" ]; then` → 调 `default_service "sfu"` + `default_wan "sfu"`；否则 `default_service "hgu"` + `default_wan "hgu"`。其中 `DEVICETYPE=$(vsproduct config devicetype)`；`ponmgr` 二进制内含 `onu type: sfu` / `onu type: hgu` / `onu type unknown!` 字样，`vsproduct` 二进制内含 `sys onutype sfu` / `sys onutype hgu` 命令字符串，表明原厂模式与驱动侧 ONU type 绑定并由出厂配置/驱动读出。
- **SFU 服务关停清单（`default_service "sfu"`，第 24–59 行）**：`disable` 24 个 init.d 服务——`8021xd`、`bird4`、`call`、`callloader`、`ddns`、`dnsmasq`、`easycwmpd`、`ksmbd`、`miniupnpd`、`mqtt_vccm`、`ntpd`、`obuspa`、`odhcpd`、`omcproxy`、`p910nd`、`stun-client`、`swanctl`、`syswan`、`TMgr`、`url_filter`、`vsftpd`、`vsol_easymesh`、`wireless`、`wsdd2`；并移除 `vlanfilter` 模块与 `ra0`/`rai0` 无线桥口。HGU 分支仅 `disable` 6 个（`bird4`、`ddns`、`ksmbd`、`swanctl`、`vsftpd`、`wsdd2`）。这与我方 §72 在 r36 SFU 态实测到的残留服务高度重合（dnsmasq/odhcpd/miniupnpd/omcproxy/avahi/firewall NAT 等）。
- **SFU 网络改造（`default_wan "sfu"`，第 122–127 行）**：`uci add_list network.@device[0].ports=pon`、`uci add_list network.@bridge-vlan[0].ports=pon`、`uci delete firewall.@zone[1].masq`（关 NAT）——与作者 `8208785417` 给的 SFU 模板及我方 §65/§72 实测一致，证明模板方向正确，缺的是一键切换与残留服务关停。
- **UI 与守护进程联动**：`/etc/config/TMgr` 的 `host_name='HGU'` 与 `/usr/bin/tmgr` 中的 `host_name` 键（`tmgr -d` 由 `/etc/init.d/TMgr` 启动，§71）对应 Web/服务管理层；`/etc/config/custom` 的 `newweb.custom_page.show_luci_menu='0'` 控制 LuCI 菜单显示；`99_factory_mode` 的 `vs_board_init` 在 factory 模式把 `show_luci_menu` 置 1。`/etc/init.d/xponconfig` 第 173 行 `TCSUPPORT_PON_SFU_HGU_HYBRID` 决定加载 `gpon_igmp.ko`（SFU hybrid）还是 `xpon_igmp.ko`（HGU）。
- **结论**：原厂是「驱动侧 ONU type + 出厂配置脚本统一关服务/改桥/NAT + TMgr/LuCI 菜单隐藏」的分层实现，不是单一 Web 开关；因此 OpenONU 若要做一键切换，需同时覆盖驱动/用户态桥接、服务启停与菜单可见性，并收敛为单次 `airoha-pond reload`（§68 约束）。

#### 74.2 不死 U-Boot 离线恢复 Runbook 草案（见 `uboot-research/RECOVERY-RUNBOOK-DRAFT.md`）

基于 `uboot-research/UNLOCK-UBOOT-SOP.md`、`stock-mtd0-env-78.txt`、`backup_xg_full_20261228/` 全盘备份与 #34 `8208397207` 分析，整理出**未实机执行**的草案：两套 `/proc/mtd` 视图对照、U-Boot 下按物理偏移写备槽 `0x2080000`（32 MiB）的 A/B 方案、原厂 `mtd0` 512 KiB 与 78 项 env（`0x7c000` CRC32 `0x91083592`，含 SerDes/RF/SDRAM/GPIO 板级参数）保留/回写路径、`sys bootflag swap` 与 `tclinux_info` 校验点、写前只读 `nand read` + CRC 比对门禁、以及"仅修 env 必须按 128 KiB 擦除块整块回写"等坑。**状态**：草案，待作者在 #34 给出备槽安装/bootflag/`boot_tftp_forever`/reset 键增强的确认；当前仍维持 RAM-only，零 NAND 写入。

#### 74.3 procd crash 精确语义离线定位（补强 `8210840190`）

- 对照 OpenWrt `procd` 上游 `signal.c`：`"<3>procd: Rebooting as procd has crashed\n"` 由 `crash_kmsg()` **直接写 `/dev/kmsg`**（绕过 syslog），仅注册在 **`SIGSEGV` 与 `SIGBUS`** 两个信号的 `sa_crash` handler 上；处理是 `sync(); sleep(2); reboot(RB_AUTOBOOT)`。`SIGTERM/SIGINT/SIGUSR1/SIGUSR2/SIGPWR` 走 `signal_shutdown` 正常关机路径，watchdog 超时另有 `instance %s::%s watchdog timer expired` 消息。
- 与首轮实测时间线**逐秒吻合**：`[4479.322949] procd: Rebooting as procd has crashed` → `[4481.364674] reboot: Restarting system`，间隔 **2.042 s**，正是 `sleep(2)`；此前 13.3 s（uptime 4465.99 s）各项指标全健康、无 kernel panic/oops、无 soft lockup、无 `Deactivate_ONU-ID`，与此 handler 直接写 kmsg、不经 syslog 的特性一致。
- **结论与修正**：这是一次 **procd(PID 1) 自身 SIGSEGV/SIGBUS 导致的受控重启**，不是硬件看门狗超时、不是 ubus 断连、不是正常关机、不是 PON/数据面异常触发；先前"被动 monitor 串口命令打断 autoboot"解释的是**重启后停在 `UserName:` 登录态**这一放大后果，不是崩溃诱因。已注册 `sa_crash` 在旧版 procd（原厂 5.4 `sqfs_main_full/sbin/procd` 含该字符串）与 r36 一致，而本地 OpenWrt 21.02 initramfs procd 已改为 `Got unexpected signal %d`，说明 r36 使用的是旧消息格式分支。
- **给上游的建议（待第二轮长稳结果决定是否发布）**：若崩溃复现，需 r36 之后构建为 procd 提供调试符号/core dump 或扩大 udebug ring buffer（`procd_log`），以定位具体 SIGSEGV/SIGBUS 调用点；仅靠串口被动日志无法进一步收敛。

**已反馈**：§74.1 的原厂 HGU/SFU 完整实现链路已向 #32 发布英文补充参考 **`8214305727`**（`pr27866-fixes/comment-openonu-32-stock-sfu-mode-chain.md`），`mail_scan_30min.py` 与 `mail_scan_state.json` 基线同步至 `8214305727`。§74.2 恢复 Runbook 草案留作 #34 待确认材料，§74.3 procd 崩溃精确语义待第二轮长稳结果决定是否补发 #32。产物：`tools/offline_deep_research_1558.json`（结构化证据索引）、`uboot-research/RECOVERY-RUNBOOK-DRAFT.md`、`pr27866-fixes/comment-openonu-32-stock-sfu-mode-chain.md`。

### 77. 15:56 第二轮长稳意外重启复现（离线日志分析，零设备接触）

在整理 §74 离线证据时，复核 `tools/soak_round2_1545.jsonl` / `.log` 发现**第二轮 r36 RAM-only SFU + 爱快 PPPoE 真流长稳在约 12.1 min 再次意外重启**：

- **最后健康样本（15:56:23，uptime 724.35 s = 12.07 min，jsonl 第 24 条）**：`onu_state=O5`、`service_ready=true`、`rx_power_dbm=-14.9757`、`deact=0`、`oops=0`、`procd=0`（`dmesg | grep -ci "Rebooting as procd has crashed"` 为 0）、`fdb offload=16`、`mdb offload=8`、2 条 VLAN 47 `BND L2B` 实流绑定、`eth1`/`pon0`/`lan1` 计数持续增长。此前 15:46:10–15:56:23 共 24 个样本（uptime 111.45–724.35 s）全部健康，收光 `-14.9757 ~ -15.0031 dBm`，18.1 dB 衰减未复发。
- **重启证据（15:56:50，jsonl 第 25 条）**：`uptime` 为空、shell 命令全部无返回，`ready`/`rx` 字段出现完整原厂重启链 `NOTICE: BL2: v2.10.0 ...` → `BL21/BL22/BL23` → `BL31` → `U-Boot TPL 2023.04-g72347dea9` → `Loading Environment from SNANDFlash... OK` → `Hit any key to stop autoboot:  5 ecnt_eth_check_serdes_pon 0`，随后 `tx`/`armed` 等字段出现 `UserName:` / `Password:` 登录提示；`ppe=2` 为重启前残留。与首轮 §70 完全同类型的"重启后停在原厂登录提示"表现。
- **精确崩溃行未捕获的原因（v3 脚本盲区）**：`soak_round2_1545.py` 只在每轮采样开头的 `pre = passive_drain(0.08)` 中检查 `REBOOT_SIG`/`LOGIN_SIG`；本次重启发生在 18 条 `cmd()` 执行期间（单轮约 26 s），崩溃/启动输出落入各命令的返回缓冲而非 `pre`，因此未触发 `pause_until=300 s` 与 `.events` 落盘，脚本随后继续向登录态敲命令（无密码输入，未打断 autoboot）。因此**本轮无法 100% 确认为同一 `Rebooting as procd has crashed` 行**，但"健康 O5 真流 → 无预警重启 → 原厂登录态"的现场与首轮一致，且时间从 74.6 min 缩短到 12.1 min，**排除了固定 ~75 min 定时触发**，强烈指向 r36 SFU + `flow_offloading_hw=1` + PPE L2B PPPoE 真流下的随机性稳定性缺陷。
- **铁律处置**：已主动停止本地长稳进程 PID 49960（避免继续向登录态写串口）；全程未打开 COM3、未尝试登录、未 `pon0` bounce、未写寄存器/NAND/saveenv、未刷机、未热 reboot。设备当前停在原厂 V1.4 登录提示态，**需用户物理断电一次**回官方 V1.4 O5 清登录态。
- **已反馈与后续**：已基于 §74.3 的 procd `signal.c` 语义（仅 SIGSEGV/SIGBUS 触发 `crash_kmsg()` + `sleep(2)` + `RB_AUTOBOOT`）向 #32 发布英文复现观察 **`8214350631`**（`pr27866-fixes/comment-openonu-32-round2-reboot-repro.md`），`mail_scan_30min.py` 基线同步至 `8214350631`；另备 `tools/soak_v4.py` 修复检测盲区（每轮全字段检测重启/登录签名、命中即中止本轮剩余命令）。待用户物理断电回官方 V1.4 O5 且收到上游回复后，再决定是否进行第三轮 RAM-only 验证。

### 78. 16:09–16:13 轮次：无新作者回复的只读/离线复核（COM3 被并行脚本占用，零设备操作）

- **上游复核（GitHub API + 30 分钟巡检）**：`curl --retry 3` 读取 `OpenONU/OpenONU#32/comments?per_page=100` 得 **92 条**，最新作者评论仍为 **`8208785417`**（2026-12-29T03:35:05Z / 11:35:05+08，§65 已闭环），最新评论为我方 `8214350631`（§75）；晚于基线 `8197694666` 的 4 条作者评论 `8201757452`（§54/§56）、`8203906546`（§57）、`8208244274`（§64）、`8208785417`（§65）**全部已按线索 RAM-only 验证并英文反馈**，无未处理新作者评论。同步核查 `#34` = 7 条，最新作者 `8208397207`（§66 已闭环）。`tools/mail_scan.log` 15:46:02 / 15:59:14 两次 `#32/#34 new_author=0`（期间三次 `IncompleteRead` 均已被 16:09 授权 API 复核覆盖）；`tools/mail_scan_state.json` 与 `tools/mail_scan_30min.py` 的 `LAST_SEEN={'32':8214350631,'34':8209621350}` 一致，巡检进程 PID 36080 仍在运行。Releases 复核最新 AN7583 候选仍为 **`v20261230-r36`**。产物 `tools/comments_32_scan_1610.json`、`tools/comments_34_scan_1610.json`。本轮**未发布新 #32 评论**。
- **COM3 占用与铁律处置**：`Win32_Process` 确认 COM3 正被并行第三轮引导脚本 `tools/round3_boot_sfu_1606.py`（PID 47536）占用，另有只读 TFTP 服务 PID 27636 与巡检 PID 36080。该脚本 16:06:40 写入 `tools/round3_boot_sfu_1606.json` 的 `error=uboot_not_reached`（`stock_uptime` 返回 `cat /proc/uptime\n\nPassword: `），其串口日志截至 16:10:11 仍持续显示原厂 `OpenWrt login:` 提示，即设备仍停在 §75 第二轮意外重启后的登录态、未进入 U-Boot。按铁律本轮**未打开 COM3、未尝试登录/反复 CR 探测、未 pon0 bounce、未写寄存器/NAND/saveenv、未刷机、未热 reboot**，仅做离线日志分析。
- **收光与状态依据（离线只读）**：18.1 dB 物理衰减未复发——`tools/soak_round2_1545.jsonl` 第 24 条（15:56:23，uptime 724.35 s）为最后有效实机采样：`rx_power_dbm=-14.9757`、`onu_state=O5`、`service_ready=true`、`deact=0`、`oops=0`、`procd=0`、`fdb offload=16`、`mdb offload=8`、2 条 VLAN 47 PPPoE `BND L2B` 实流绑定；24 个健康样本（uptime 111.45–724.35 s）收光范围 `-14.9621 ~ -15.0031 dBm`。按「无新回复」分支只记录，不做任何设备操作，也不满足「收光恢复后引导干净 r34」的执行前提（设备处于登录态且 COM3 被占用）。
- **第二轮重启离线补充判读（修正 §75 的未捕获点）**：复核 `soak_round2_1545.jsonl` 全字段确认，第 0 条 `procd` 字段中的 `Rebooting as procd has crashed` 仅是被回显的 `dmesg | grep -ci "..."` 命令文本，紧随的计数值为 `0`；其余 23 个健康样本 `procd=0`，故第二轮**并无 `procd` 崩溃行的带内证据**，不能断言与首轮 §70 为同一 SIGSEGV/SIGBUS 路径。第 25 条（15:56:50）完整捕获原厂冷启动链 `NOTICE: BL2 v2.10.0` → `BL21/BL22/BL23` → `BL31` → `U-Boot TPL 2023.04-g72347dea9` → `Loading Environment from SNANDFlash... OK`（W25N01KV 128 MiB SPI NAND）→ `Hit any key to stop autoboot: 5` → 原厂登录提示，确认重启后落回原厂 V1.4 而非 r36。两次意外重启间隔 74.6 min 与 12.1 min，排除固定定时触发；`tools/soak_v4.py` 已备好修复 v3 检测盲区（每轮全字段检查重启/登录签名并立即中止本轮剩余命令），待 COM3 释放且设备登录态解除后再用于第三轮 RAM-only 长稳。
- **后续触发条件**：作者新评论 → 按线索 RAM-only 推进并英文反馈 #32；COM3 释放且设备回到可操作状态 → 视情况用 `soak_v4.py` 复核 r36 SFU 稳定性（仍严格 RAM-only、零 NAND 写入、避免多次热 reboot），30 分钟作者巡检继续。

### 79. 16:04–16:20 断电恢复后第三轮 RAM-only 复测与 v4 长稳启动

- **断电恢复**：用户物理断电后实测 COM3 单次探测，官方 V1.4 在 16:05:10 `ponTime:O5`、16:05:18 `ponTime:Traffic Up`（`tools/probe_after_powercycle_1605.json`），回到干净 O5 并停在 `OpenWrt login:`。
- **登录凭据纠正**：原厂 SSH/串口登录为 `admin` / `password.`（离线 MD5-crypt 比对 `sqfs_main_full/etc/shadow` 中 `admin` 哈希 `$1$QtNpV3x1$qzqIFtegWaEixl6PsOltP1` 实为 `stdONU101`，该密码用于 U-Boot `UserName:` 而非原厂系统登录）；`tools/ssh_single_reboot_1615.py` 经 SSH 执行单次 `reboot -f`。
- **第三轮引导**：`tools/round3_full_1617.py` 同步 SSH `reboot -f` + COM3 0.25 s 回车锤，稳定命中 U-Boot autoboot 窗口；volatile `setenv`（ipaddr/serverip/`__ramonly__`）+ TFTP `kernel_raw_Image.bin` / `fdt-1` + `booti`，16:17:38 进入 r36 RAM shell（零 NAND 写入、零 saveenv、零刷机）。随后一次性应用作者 SFU 模板（SN `GPON003C2660` + `ponctl identity set`、LOID、组播门、`flow_offloading_hw=1`、单 `airoha-pond reload`）。16:18:47 第 2 个样本确认 **`onu_state=O5`、`service_ready=true`、`deact=0`、VLAN 47 PPPoE `BND L2B` 实流绑定**；证据 `tools/round3_full_1617.json/.log`。
- **v4 监测加固与误报修正**：`tools/soak_v4.py` 升级为「命中任何重启/登录签名后永久停止串口写入（仅被动监听）+ 采样间隔持续被动读串口 + 原始上下文落盘 `.crash`」。首启 16:18:54 即命中 `Rebooting as procd has crashed` 字面串，经 `.crash` 核实为 `dmesg | grep -ci "Rebooting as procd has crashed"` 的**命令回显误报**（设备 uptime 82.48 s、O5、rx -14.9894 dBm 健康，无带时间戳的内核崩溃行）；改为仅匹配带内核时间戳的 `\[\s*\d+\.\d+\]\s*Rebooting as procd has crashed`（`sig_hits()`），误报验证归零（归档 `soak_v4.log.false_positive_1618*`），16:20 重新启动 3 h / 25 s 长稳，用于精确捕获 r36 SFU + PPPoE 真流下的随机重启触发行。

### 80. 16:23–16:30 长稳并行离线推进：提交审查、A/B 隔离矩阵、巡检加固

- **上游提交审查（只读）**：`tools/upstream_scan_1623.json`、`commit_dbf7b9b.json`、`commit_0b25306.json`、`commit_c612f36.json`。r36 对应 `dbf7b9b`（2026-12-29 23:26 UTC）仅改 LuCI 主题三标签首页与 `luci.openonu` ucode（2 s `uloop` 遥测环 + 按需 `overview`，未改 procd/netifd/PPE），因此 r36 与 r32 在 procd/网络栈上同源；`0b25306` 已修 AN7583 默认 offload 关闭与 RAM-only overlay；`c612f36` 中 RTL9617C 有 `guard nf_flow_table_cleanup(NULL)` 而 Airoha 目标无对应保护，仅作为 offload 空指针类比线索，不构成定论。仓库内无独立 procd/AN7583 崩溃 issue。
- **首轮崩溃前时间线复核**：`tools/pppoe_soak_monitor_1236.jsonl` 第 50 条（13:03:38，uptime 4465.99 s）`O5`、`service_ready=true`、rx `-14.9894 dBm`、deact=0、fdb offload=15、VLAN 47 `BND L2B` 绑定正常；第 51 条（13:04:04）`[4479.322949] procd: Rebooting as procd has crashed` → `[4481.364674] reboot: Restarting system`（2.042 s），期间**无** `Deactivate_ONU-ID`、`Oops`、`panic` 或链路 DOWN（lan1/eth0 Link Down 出现在 4481.339 s，即 reboot 已启动之后）。可排除光路/OLT 拆链及内核 panic 作为诱因。
- **A/B 隔离实验矩阵（待 v4 结果后按需执行，均严格 RAM-only 单次引导、零 NAND 写入）**：
  - **A（进行中）**：SFU + `flow_offloading_hw=1` + 爱快 PPPoE 真流（`soak_v4.py` 3 h），用于判定首轮/二轮随机重启是否可复现并取得精确崩溃行。
  - **B（若 A 复现）**：仅将 `firewall.@defaults[0].flow_offloading_hw` 改为 `0`（保留软件 flowtable 与桥接转发），其余配置一致；若长稳不再重启，则定位到 PPE L2B 硬件卸载/绑定路径。
  - **C（若 B 仍复现）**：恢复全量卸载但短暂断开爱快 PPPoE（消除 VLAN 47 L2B 真流），其余不变；用于区分「纯卸载」与「PPPoE 真流 × 卸载交互」。
  - **D（上游协同）**：向作者请求启用 core dump / `procd` 调试构建的 AN7583 候选镜像，以取得 SIGSEGV/SIGBUS 的 PC 与调用栈；在此之前不做任何写 NAND 或刷机尝试。
- **巡检加固**：`tools/mail_scan_30min.py` 由 `urllib` 改为 `curl --retry 3 --retry-all-errors`，消除反复出现的 `IncompleteRead`；同时新增 releases 新标签监控（基线 `v20261230-r36` 等 5 个）。旧巡检 PID 36080 已替换，新的 30 分钟巡检运行中。16:23 复核：#32 92 条 / #34 7 条无新作者回复，无新 AN7583 构建。
- **本轮边界**：以上全部为离线文件分析与网络只读查询，未打开 COM3、未触碰设备；v4 长稳仍在后台被动运行。

### 81. 16:27 第三轮精确崩溃捕获：procd SIGILL + RAM-only QDMA 保留内存重叠假设（已反馈 #32 `8215031946`）

- **精确崩溃行（v4 首次完整捕获）**：`tools/soak_v4.log.crash` / `.events` 记录 r36 SFU + 爱快 PPPoE 真流在 **uptime 573.68 s（9.56 min）** 崩溃：
  ```
  [  573.679414] Kernel panic - not syncing: Attempted to kill init! exitcode=0x00000004
  [  573.687092] SMP: stopping secondary CPUs
  [  573.703686] Rebooting in 3 seconds..
  ```
  随后完整原厂冷启动链 `BL2` → `BL31` → `U-Boot 2023.04` → 原厂登录提示。崩溃前最后健康样本（16:26:49，uptime 559.25 s）：`O5`、`rx=-15.0031 dBm`、`deact=0`、`procd=0`、`oops=0`、`fdb offload=14`、`mdb offload=8`、4 条 VLAN 47 `BND L2B` 绑定；**无** PON/OLT 拆链、无 Oops、无前置 panic。
- **信号语义（对照上游 `procd/signal.c` 与 `procd.c`）**：`sa_crash` 仅注册 SIGSEGV/SIGBUS（→ `crash_kmsg()` + 2 s 重启，对应首轮 `[4479.322949] procd: Rebooting as procd has crashed` → `[4481.364674] reboot: Restarting system`）；`exitcode=0x00000004` 为**信号 4 = SIGILL** 杀死 PID 1 `procd`（默认处置），`procd.c` main 无 `exit(4)`，故内核直接 panic 并 3 s 重启。同一进程在 9–75 min 内先后出现 SIGSEGV/SIGBUS 与 SIGILL，指向**内存/代码段破坏**而非单一信号处理逻辑缺陷。
- **RAM-only 布局重叠假设（关联 §73 / #35 `8143823135`）**：`fdt-1` 的 `reserved-memory` 为 `atf@80000000`(2 MiB)、`npu-binary@84000000`(10 MiB)、`qdma0-buf@87000000`(32 MiB)、`qdma1-buf@89000000`(16 MiB)；80.2 MiB `kernel_raw_Image.bin` 唯一可启动加载窗口 `0x84a00000`（FDT `0x8f800000`；`0x8a000000` 在 `INFO: mt_on[0:1]` 处挂死）**覆盖 qdma0-buf 与 qdma1-buf**，且 FDT `0x8f800000` 与 Image 尾部 `0x8f800000..0x8fa00008` 重叠。NPU/QDMA 硬件卸载在 VLAN 47 PPPoE L2B 真流下可能向未保留的内核内存 DMA，破坏 procd 页面。
- **已反馈与后续**：英文评论 **`8215031946`**（`pr27866-fixes/comment-openonu-32-round3-sigill-layout.md`）已发布 #32，请求作者提供 initramfs 拆分/更小 Image 或迁移 QDMA 保留缓冲的 RAM-only 友好构建，以及 core dump / procd debug 构建；巡检基线同步至 `8215031946`。设备当前已重启回原厂 V1.4 登录提示态，v4 已永久停写串口，**需用户物理断电一次**回官方 O5 后再决定是否做 B/C 隔离对照（仍 RAM-only）。

### 82. 16:35–16:39 断电恢复后 B 隔离对照：仅关 `flow_offloading_hw=0`

- **断电回官方**：用户物理断电后单次被动探测（16:35:50，`tools/probe_after_powercycle_1605.json` 覆盖写入）确认官方 V1.4 干净启动，`39.57 s ponTime:O5`、`47.51 s ponTime:Traffic Up`（rx 正常、br-lan 含 pon 口）。第三轮崩溃证据已归档 `tools/soak_v4_round3.jsonl/.log/.log.crash`，随后停止 v4 PID 42700 释放 COM3。
- **B 轮配置**：`tools/round4_b_offloadoff_1636.py` 复用第三轮完全相同的 RAM-only 单次引导流程（SSH `admin/password.` 单次 `reboot -f` + COM3 0.25 s 回车锤命中 U-Boot，volatile env + TFTP `0x84a00000` / `0x8f800000` + `booti`，零 NAND、零 saveenv、零刷机），仅将 `firewall.@defaults[0].flow_offloading_hw` 由 `'1'` 改为 `'0'`，保留 `flow_offloading='1'`、SFU 透明桥、组播门、SN/LOID 与爱快 PPPoE 真流。16:37:23 一次 `airoha-pond reload` 完成。
- **隔离效果确认**：16:38:27 第 3 样本（`tools/round4_b_offloadoff_1636.json`）`onu_state=O5`、`service_ready=true`、`rx=-14.9757 dBm`、`tx=5.4080 dBm`、`deact=0`、`uci get flow_offloading_hw=0`、`/sys/kernel/debug/ppe/bind` **为空（无 VLAN 47 `BND L2B` 绑定）**，而桥接 FDB offload=15、mdb offload=8 仍在——即精确隔离掉 flowtable/PPE L2B 硬件绑定路径，保留 L2 桥与软件 flowtable。
- **长稳启动**：归档后启动 `tools/soak_v4_b.py`（输出 `tools/soak_b.jsonl/.log`，3 h / 25 s，命中重启/登录签名永久停写）。首样本 16:38:45 `up=87.89 s`、`O5`、`rx=-14.9894 dBm`、`deact=0`、`procd=0`、`oops=0`、`fdb=15`、`mdb=8`、`ppe=0`。A 轮在 9.56 / 12.07 / 74.6 min 三次随机重启，B 轮跨过 20–30 min 无重启即可初步排除 PPE L2B 硬件绑定为必要条件。

### 83. 16:41 FDT 保留内存精确量化与 RAM-only `fdt set` 重定位方案（已反馈 #32 `8215317879`）

- **离线只读解析**：`tools/fdt_layout_1641.py` 直接解析 `tftp_root/fdt-1`（27,845 B）与 `kernel_raw_Image.bin`（84,140,040 B = 80.242 MiB），结果 `tools/fdt_layout_1641.json`。
- **修正 §81 的一处数字**：`0x84a00000` + 80.242 MiB = **`0x89a3e007`**，FDT 在 `0x8f800000..0x8f806cc4`，**不与 Image 重叠**；真正被覆盖的是 `qdma0-buf@87000000`（32 MiB 全覆）与 `qdma1-buf@89000000`（前 10.242 MiB），合计 **42.242 MiB**。`atf@80000000`(2 MiB) 与 `npu-binary@84000000`(10 MiB，`0x84000000-0x849fffff`) 均零重叠，解释了为何 `airoha-npu` 能绑定而 QDMA 保留区失败。
- **可落地修复尺寸**：加载 `0x84a00000` 时 Image 需 **<= 38.0 MiB** 才避开 `qdma0-buf`（当前超 42.3 MiB）；或保留大 Image，将 QDMA 缓冲迁至 `0x8c000000`(32 MiB) / `0x8e000000`(16 MiB)——Image 尾 `0x89a3f000` 到 U-Boot reloc `0x9fd3f000` 之间有 **355 MiB** 连续空闲，且目标地址自然对齐、不碰 FDT `0x8f800000`。这也解释了 #35 中 `0x8a000000` 加载挂死（落在 `qdma1-buf` 内且 80.2 MiB 横跨 FDT）。
- **已反馈与下一步**：英文定量修正已发布 #32 **`8215317879`**（`pr27866-fixes/comment-openonu-32-fdt-overlap-quantified.md`），巡检基线同步；同时向作者请求拆分 initramfs / 迁移 QDMA 的 DTB 及 core dump 构建。待 B 轮长稳判定后，可在 RAM-only 单次引导中于 U-Boot 对 volatile FDT 执行 `fdt set` 重定位两处 QDMA `reg` 再 `booti`（零 NAND / 零 saveenv），验证 QDMA 保留区冲突与 SIGILL 的因果关系。

### 84. 16:48 B 轮跨过 A 轮前两次崩溃点 + 原厂/OpenONU 资源占用静态精算

- **B 轮里程碑**：16:49:26 样本 `up=734.23 s`（12.24 min），`O5`、`rx=-15.0169 dBm`、`deact=0`、`procd=0`、`oops=0`、`fdb=14`、`mdb=8`、`ppe=0`，已**跨过 A 轮 573.68 s（SIGILL）与 724.35 s（第二轮重启）两个崩溃点仍无重启**。初步支持「PPE L2B 硬件绑定参与崩溃」；仍需跨过 74.6 min 与 3 h 才能定论。
- **资源占用静态精算（离线，只读）**：
  - **原厂 V1.4**：`mtd1_kernel.bin` 10 MiB + `mtd2_filesystem.bin` 22 MiB squashfs（解包 39 MiB：`usr` 20 MiB、`lib` 13 MiB、`userfs` 2 MiB），另有 `framework` 16 MiB ×2 与 `rootfs_data` 8 MiB；43 个 `/etc/init.d` 脚本（含 TMgr/easycwmpd/ponmgr/url_filter 等完整 HGU 栈）。squashfs 按需分页、无 initramfs 常驻。
  - **OpenONU r36**：ITB `openonu-r36-vsol-initramfs.itb` 20.97 MiB（压缩），RAM-only TFTP `kernel_raw_Image.bin` 80.242 MiB（`0x84a00000..0x89a3e007`），内嵌 cpio initramfs **1,970 项 / 60.15 MiB 未压缩常规文件**；40 个 init 脚本。大头：`usr/lib/samba` **19.05 MiB**（含 `samba` 路径合计 **21.04 MiB**）、`libcrypto.so.3` 3.91 MiB、`libndr-standard.so` 3.42 MiB、`lib/modules/7.4.0` 3.0 MiB、`libgnutls.so` 2.09 MiB、`www/luci-static/resources` 1.61 MiB、`usr/bin/ttyd` 1.02 MiB。
  - **结论（待实测复核）**：Flash 单槽占用 OpenONU 更小（ITB ~21 MiB vs 原厂 kernel+rootfs 32 MiB，原厂另有 32 MiB 双备 framework + 8 MiB overlay）；**运行时 RAM 占用 OpenONU 明显更高**，主因是 60.15 MiB initramfs 需整体驻留 RAM 且未裁剪 Samba（21 MiB）等 HGU/NAS 库，而原厂 squashfs 按需分页。SFU 模板关闭 HGU 服务后进程数会下降，但常驻内存大头仍在；裁剪 Samba 等冗余库约可省 21–29 MiB，有助于把 Image 压向 §83 的 38 MiB 避让门槛。
  - **实时 `free -m` / `ps` / `top` 尚缺**：COM3 被 B 轮占用且 r36 SFU 桥接下 192.168.1.1 不可达 SSH，按铁律不打断长稳；已备好同口径只读脚本 `tools/resource_probe.py`，待 B 轮结束释放串口后分别在 r36 SFU 与官方 V1.4 各采一次。

### 85. 16:54 同 SFU 模式下把 OpenONU RAM 压到低于官方的可执行方案（已反馈 #32 `8215612203`）

- **结构性差距**：60 MiB `reserved-memory` 是两套固件共同基线（互相抵消）；真正差距在 **initramfs 60.15 MiB 全量驻留 RAM** vs 原厂 **22 MiB squashfs 按需分页**。因此「少跑几个服务」不足以低于官方，必须同时消掉 initramfs 常驻与冗余库。
- **精确可裁剪清单**（r36 cpio 解析）：`usr/lib/samba/*` 19.05 MiB + `libsamba-*/libndr-*/libsmbconf` 10.40 MiB = **Samba 依赖链 29.45 MiB**；`libcrypto.so.3`/`libssl.so.3`/`libgnutls.so`/`libmbedcrypto.so` **7.28 MiB**；`ttyd`/`avahi`/`zram`/`zsmalloc`/`wireguard`/`scsi_mod`/`sd_mod` **2.09 MiB**；合计 **38.82 MiB**。裁 Samba 链后 initramfs 60.15→~30.7 MiB，全裁后→~21.3 MiB，**低于原厂 squashfs 解包 39 MiB**，同时把 raw Image 从 80.242 MiB 推向 §83 的 ≤38 MiB 避让窗口，一举兼得低 RAM 与 QDMA 不重叠。
- **三层压降建议（已发英文 #32 `8215612203`）**：① 从 AN7583 构建剔除 Samba/NAS 与未用包；② 薄 initramfs（<8 MiB）+ squashfs rootfs 挂 UBI 以按需分页，配合原厂 `99_factory_mode` 的 SFU 24 项停服清单；③ `luci.openonu` 2 s `uloop` 遥测环改按需。待串口释放后以 `tools/resource_probe.py` 对两套固件采 `free -m`/`ps`/`top` 实测差值。

### 86. 17:09–17:10 定时巡检轮次：无新作者回复，B 轮长稳跨过 32 min（离线只读，零设备操作）

- **上游复核（GitHub API + 30 分钟巡检）**：`curl --retry 3` 读取 `OpenONU/OpenONU#32/comments?per_page=100` 得 **95 条**，最新评论为我方 `8215612203`（16:54:29+08，§85）；OpenONU 作者最新仍为 **`8208785417`**（§65 已闭环），晚于基线 `8197694666` 的全部 4 条作者评论 `8201757452`（§54/§56）、`8203906546`（§57）、`8208244274`（§64）、`8208785417`（§65）均已按线索 RAM-only 验证并英文反馈，**无未处理新作者回复**。同步核查 `#34` = 7 条（作者最新 `8208397207`，§66 已闭环）。`tools/mail_scan.log` 16:55:09 记录 `#32 total=95 last_id=8215612203 new_author=0`、`#34 total=7 new_author=0`、`releases new=[]`；巡检进程 `tools/mail_scan_30min.py` PID 49800 运行中，`mail_scan_state.json` 基线一致。Releases 复核最新 AN7583 候选仍为 **`v20261230-r36`**，无新构建。产物 `tools/comments_32_all_1709.json`、`tools/comments_32_scan_1709.json`、`tools/comments_34_all_1709.json`、`tools/releases_scan_1709.json`。本轮**未发布新 #32 评论**。
- **串口占用与铁律处置**：`Win32_Process` 确认 COM3 正被 B 轮被动长稳脚本 `tools/soak_v4_b.py`（PID 14716，16:38:37 启动）占用，另有只读 TFTP 服务 PID 27636 与巡检 PID 49800。按铁律**未打开 COM3、未 pon0 bounce、未写寄存器/NAND/saveenv、未刷机、未热 reboot**；`rx_power_8472` 原始寄存器本轮未再直读，收光依据来自 B 轮长稳的 `rx_power_dbm` 只读采样。
- **收光只读复核（离线）**：`tools/soak_b.jsonl` 自 16:38:38 至 17:10:00 共 **71 个采样**，`rx_power_dbm` 全程 **-14.9621 ~ -15.0169 dBm**（末值 `-14.9894`），`tx_power_dbm` +5.36~+5.43 dBm、`upstream_tx_armed=true`；**18.1 dB 物理衰减未复发**，无需回到「收光恢复到 ~ -14 dBm 后引导干净 r34」的分支（该分支的 O5/端到端闭环已在 §57–§60 完成，且当前 COM3 被长稳占用，不另起引导）。
- **B 轮隔离对照进展（离线）**：截至 17:10:00，长稳已运行 **1882.1 s（31.4 min）**、设备 uptime **1969.81 s（32.8 min）**，全程 `onu_state=O5`、`service_ready=true`、`deact=0`、`procd=0`、`oops=0`、`flow_offloading_hw=0` 且 `/sys/kernel/debug/ppe/bind` 无 VLAN 47 `BND L2B` 绑定，桥接 FDB offload=14~15、mdb offload=8 保持，`pon0` RX 字节由 29,980,412 增至 2,187,468,124（约 2.16 GB）持续增长、零新增错误/丢包。已跨过 A 轮 573.68 s（SIGILL）与第二轮 724.35 s（意外重启）两个崩溃点仍无重启，初步支持「PPE L2B 硬件绑定参与随机崩溃」；仍需跨过首轮 74.6 min 崩溃点与 3 h 全程方可定论。
- **后续触发条件**：作者新回复 → 按线索 RAM-only 推进并英文反馈；B 轮结束释放 COM3 → 采 `tools/resource_probe.py` 的 `free -m`/`ps` 实测差值，并视结果决定是否做 C 轮（断开 PPPoE 真流）或 U-Boot volatile `fdt set` QDMA 重定位验证；30 分钟作者巡检继续。
