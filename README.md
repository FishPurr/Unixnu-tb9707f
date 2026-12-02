# UniXNU-tb9707f

Device repository for the **Lenovo Legion Y700 (TB-9707F)** tablet, Qualcomm
**SM8250-AB** (Snapdragon 870 / kona), targeting **iPadOS 17.7.11 (21H461)**.

| Repository | Contents |
| --- | --- |
| [UniXNU](https://github.com/UniXNU/UniXNU) | Build tools, component catalog, ARM64 and OS profiles |
| [UniXNU-sm8250-common](https://github.com/FFT-infra/UniXNU-sm8250-common) | Shared SM8250 resources: DTSI, config fragment, XNU patches, A650 GMU kit |
| [Mu-Silicium](https://github.com/Project-Silicium/Mu-Silicium) | Upstream UEFI platform: ships `Platforms/Lenovo/9707fPkg`, `Resources/Configs/9707f.toml` and `Resources/DTBs/9707f.dtb` for this model |
| `uefi-tb9707f` | That checkout plus the UniXNU modules in its DSC and FDF (to be created) |

Porting record: [`porting.toml`](porting.toml) — the authoritative statement of what is
verified. Read <https://unixnu.com/porting/records> for its levels.

## State

**没token了，做不动了TvT**  
**Built and installed; not yet booted.** Every stage builds on the host and the boot image
is written to `boot_b`, verified byte for byte. The tablet still boots Android from slot
`a`; selecting slot `b` is the remaining step, and it needs someone watching the panel
because this bootloader has no `fastboot boot` and no serial console is wired up yet.
See [`docs/build-record.md`](docs/build-record.md).

Measured on the unit itself: `compatible` is `qcom,kona-mtp qcom,kona qcom,mtp`,
`qcom,msm-id` is `0x164 0x20001`, `qcom,board-id` is `0x2010008`, `cpu7`'s maximum
frequency is 3187200 kHz, the bootloader reports `product: kona` and `unlocked: yes`, and the
RAM is ~11.9 GiB across three banks. The unit answers `ro.product.device=sheng` and
`ro.product.model=24018RPACC` because it runs a modified ROM that presents a Xiaomi identity;
no value here is taken from a property a ROM can rewrite.

Values that upstream Mu-Silicium already answers for this model, because it vendors the
device tree and the platform package:

| Input | Value | Source |
| --- | --- | --- |
| DRAM | two banks, 0x80000000+0x3bb00000 and 0xc0000000+0x1c0000000 (8 GiB) | `Resources/DTBs/9707f.dts` |
| Splash reservation | 0x9c000000+0x2300000, label `cont_splash_region` | same |
| Firmware volume | base 0x9fc00000, size 0x300000 | `Resources/Configs/9707f.toml`, `MemoryMapLib.c` |
| Boot image | header_version 4, gzip, appended DTB | `Resources/Configs/9707f.toml` |
| SoC type | `SOC_TYPE = 2` (SM8250-AC) | `Platforms/Lenovo/9707fPkg/9707f.dsc` |
| Panel | Novatek NT36523 LCD, 1600x2560 via two DSI controllers at 800x2560 each, video mode, C-PHY, 120/60 Hz, clock 998900344 Hz | `Resources/DTBs/9707f.dts` |
| Backlight | `bl_ctrl_external`, levels 1..255; TE on TLMM 66, reset on TLMM 75 | same |
| Touch | Novatek NVT-ts on `qcom,spi-geni` at 0x880000 (QUPv3 wrapper 2), 15 MHz, IRQ TLMM 39, pen + WGP stylus declared | same |
| Wi-Fi | QCA6390 (ath11k), no catalog component | same |
| USB | DWC3 at 0xa600000 | stock kernel command line |
| Console | `ttyMSM0`, GENI UART at 0xa90000 | stock kernel command line |
| Boot state | the captured tree reports `verifiedbootstate=orange` (unlocked) | stock kernel command line |

Measured on the unit, and cross-checked against the bootloader:

| Input | Value | Confirmed by |
| --- | --- | --- |
| DRAM | three banks, ~11.9 GiB; handoff range 0xc0000000+0x2c0000000 (11 GiB) | `/proc/device-tree/memory/reg`, `MemTotal: 11936476 kB` |
| userdata | first_lba 2315048, last_lba 61933562, 4096-byte blocks | `partition-size:userdata 0x38DB4D3000` |
| boot partitions | 100663296 bytes each (96 MiB) | `partition-size:boot_a/boot_b 0x6000000` |
| Slots | `a` active; `boot_a` and `boot_b` held identical stock content | `current-slot: a`, partition dumps |
| Firmware state | `unlocked: yes`, `product: kona` | `fastboot getvar` |
| `fastboot boot` | **not implemented** — `FAILED (remote: 'unknown command')` | measured; bring-up must flash a slot |

See [`docs/device-inputs.md`](docs/device-inputs.md) for how each was read.

## Device specifications (vendor specification, not yet device-verified)

| Item | Value |
| --- | --- |
| Device | Lenovo Legion Y700, model TB-9707F |
| SoC | Snapdragon 870. Upstream's `9707fPkg` declares `SOC_TYPE = 2`, which that package documents as SM8250-AC; a unit reporting a different `ro.board.platform` needs a different `SOC_TYPE`. |
| CPU | 1x Cortex-A77 @ 3.2 GHz, 3x Cortex-A77 @ 2.42 GHz, 4x Cortex-A55 @ 1.8 GHz |
| GPU | Adreno 650 |
| Display | 8.8 inch LCD, 2560x1600, 120 Hz |
| Storage | UFS 3.1 |
| RAM | LPDDR5, SKU-dependent |
| Target OS | iPadOS 17.7.11, build 21H461, donor class `j120ap` |

## Prerequisites

- A UniXNU checkout beside this repository (`../UniXNU`), and `../uefi-tb9707f` for the
  firmware step.
- The donor IPSW components under `../UniXNU/out/ipsw/21H461/`, including
  `kernelcache.decompressed`. Set `UNIXNU_KERNELCACHE` to build without network access.
- A `fastboot`-capable host. The tablet's bootloader must accept `fastboot boot`.

## Build

Run from the UniXNU checkout:

```sh
./unixnu defconfig tb9707f_defconfig -D ../UniXNU-tb9707f
./unixnu fetch      -D ../UniXNU-tb9707f
./unixnu status --json -D ../UniXNU-tb9707f
./unixnu tree       -D ../UniXNU-tb9707f
./unixnu build kernel  -D ../UniXNU-tb9707f
./unixnu build package -D ../UniXNU-tb9707f
./unixnu build firmware -D ../UniXNU-tb9707f --uefi ../uefi-tb9707f
./unixnu build payload  -D ../UniXNU-tb9707f --unique-chip-id <hex> --trust-cache <bundle>
./unixnu bootimg -D ../UniXNU-tb9707f --uefi ../uefi-tb9707f --dtb <firmware.dtb> -o boot.img
```

Read [porting](https://unixnu.com/porting/) and the
[bring-up order](https://unixnu.com/porting/bring-up) before the first build.

## Layout

| Path | Contents |
| --- | --- |
| `board.toml` | Board selection, userdata geometry, payload and ADT inputs |
| `feeds.toml` | SoC source pin and board driver overrides |
| `dts/tb9707f.dts` | Board memory, reserved regions and enabled peripherals |
| `configs/tb9707f_defconfig` | Device kernel configuration |
| `patches/xnu/series` | Board XNU patches in application order |
| `porting.toml` | Porting record rendered by the documentation site |
| `package/` | Board packaging, appears as `kits/tb9707f` |
| `proprietary-files.txt` | Firmware inputs and hashes |

## License

BSD-2-Clause-Patent. See `LICENSE`.
