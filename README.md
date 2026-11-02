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

**Scaffold, resolve-verified.** `unixnu defconfig`, `unixnu fetch` and `unixnu status`
complete against this repository, the board DTS compiles against the SM8250 DTSI, and
`scripts/porting-record.py check` reports 13 structured areas. Nothing has run on the
tablet and no image has been built.

What is already answered without touching the device, because upstream Mu-Silicium
vendors this model's own device tree and firmware platform:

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

Still required from the tablet, and guarded by `scripts/check-tb9707f.py`:
the `userdata` GPT geometry, the `boot` partition size, and confirmation of the RAM SKU
and the SoC variant. See [`docs/device-inputs.md`](docs/device-inputs.md).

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
