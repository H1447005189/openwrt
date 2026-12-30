# Reproducible bring-up and findings (desensitized)

## 1. RAM-only boot (stock U-Boot)
```
setenv ipaddr <host-ip>; setenv serverip <tftp-ip>
tftpboot 0x84a00000 kernel_raw_Image.bin
tftpboot 0x8f800000 fdt-1
booti 0x84a00000 - 0x8f800000
```
Never `saveenv`; never write NAND. mtd0 CRC `63aa6322` matches
`backup_xg_full_20261228/mtd0_bootloader.bin`.

## 2. Identity and O5 registration (UCI flow from OpenONU author comment 8208244274)
```
uci set pon.line0.serial_number='GPON003C2660'
uci commit pon
ponctl identity set --serial 47504f4e003c2660 --registration-id default
uci set pon.line0.loid='REDACTED_OPERATOR_LOID'
uci commit pon
/etc/init.d/airoha-pond reload
```
Note: `/etc/init.d/pon reload` is a no-op in r36; must reload `airoha-pond`.
+6.5 s -> O5, `authentication_status=1 accepted`, `service_ready=true`,
`tcont=1 / gem=2 / vlan_rule=1 / multicast_vlan=[3800]`.

## 3. SFU + bridge + IPTV hardware offload + PPPoE real traffic
```
uci set pon.line0.multicast_gem_rx='on'
uci set network.br-lan.igmp_snooping='1'
uci add_list network.br-lan.ports='pon0'
uci set firewall.@defaults[0].flow_offloading='1'
uci set firewall.@defaults[0].flow_offloading_hw='1'
uci set dhcp.lan.ignore='1'
/etc/init.d/airoha-pond reload
```
Verified: VLAN 47 PPPoE 4x `BND L2B` in `/sys/kernel/debug/ppe/bind`,
bridge FDB offload 14–16, MDB offload 8, `pon0` RX > 7.6 GB with zero
additional errors/drops, rx power -14.96..-15.03 dBm (18.1 dB attenuation fixed).

## 4. FDT/QDMA reserved-memory overlap (RAM-only layout)
Image `0x84a00000..0x89a3e007` (80.242 MiB) does NOT overlap FDT `0x8f800000..0x8f806cc4`,
but fully covers `qdma0-buf@87000000` (32 MiB) + 10.242 MiB of `qdma1-buf@89000000`
= 42.242 MiB. `atf@80000000` / `npu-binary@84000000` have zero overlap.
Fix: Image <= 38.0 MiB, or relocate QDMA buffers to `0x8c000000`/`0x8e000000`
via volatile `fdt set` in U-Boot (355 MiB free region before U-Boot relocation).

## 5. Stability A/B isolation
- A (flow_offloading_hw=1 + PPPoE L2B real traffic): three unexpected reboots at
  9.56 min (`Kernel panic - not syncing: Attempted to kill init! exitcode=0x00000004`
  = SIGILL kills PID 1 procd), 12.07 min, 74.6 min; earlier also
  `procd: Rebooting as procd has crashed` (SIGSEGV/SIGBUS + 2 s reboot).
- B (only `flow_offloading_hw=0`, SFU bridge + software flowtable + PPPoE still active):
  `ppe/bind` empty, O5/service_ready, rx -14.96..-15.03 dBm, deact/procd/oops=0,
  crossed 39 min without reboot (soak ongoing at publish time).

## 6. RAM footprint and SFU mode-switch chain
r36 raw Image 80.242 MiB, cpio initramfs 60.15 MiB (1,970 entries) resident in RAM;
Samba dependency chain 29.45 MiB, full removable set 38.82 MiB -> ~21.3 MiB initramfs,
which would also satisfy the <= 38.0 MiB QDMA avoidance window. Stock V1.4 uses
10 MiB kernel + 22 MiB squashfs (39 MiB unpacked, demand-paged).
Stock HGU/SFU switch: `sqfs_main_full/etc/uci-defaults/99_factory_mode` line 445
(`DEVICETYPE % 10 == 1` or `ponmgr gpon get onuType == "onu type: sfu"`),
SFU disables 24 init services vs HGU 6, plus TMgr `host_name` and `show_luci_menu`.
