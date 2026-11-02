# Device agent guide

This repository owns the board DTS, peripheral wiring, component selections,
firmware inputs, partition layout, and packaging for the Lenovo Legion Y700
(TB-9707F, SM8250-AB).

## Read first

| Task | Required reading |
| --- | --- |
| Every port | [Porting](https://unixnu.com/porting/), [device repository](https://unixnu.com/porting/device-repository), [component catalog](https://unixnu.com/reference/components), UniXNU `components.toml` |
| This board | [`porting.toml`](porting.toml) and [record levels](https://unixnu.com/porting/records) |
| Hardware | [Device tree](https://unixnu.com/porting/device-tree), [matching](https://unixnu.com/drivers/device-tree-matching), `UniXNU-sm8250-common` README, AGENTS, `soc.toml` and `dts/sm8250.dtsi` |
| Component | Its site page, README, catalog build command, dependencies and source |
| Kernel | [Source and patches](https://unixnu.com/xnu/source-and-patches), [patch reference](https://unixnu.com/xnu/patch-reference), selected OS profile |
| Images | [Prelink](https://unixnu.com/concepts/prelink), [payload](https://unixnu.com/concepts/payload), [UEFI](https://unixnu.com/porting/uefi-firmware) |
| Verification | [Building](https://unixnu.com/building), [bring-up](https://unixnu.com/porting/bring-up) |

## Work

Replace every `REQUIRED_` value and every zero range with a value carrying a source:
the tablet's own stock DTB, its GPT, its firmware partition, or a measurement on the
device. Never carry an address over from another board because it "looks the same" —
record the input file it came from in the `porting.toml` area it feeds.

Run from UniXNU, replacing the device path and defconfig:

```sh
./unixnu defconfig tb9707f_defconfig -D ../UniXNU-tb9707f
./unixnu fetch -D ../UniXNU-tb9707f
./unixnu status --json -D ../UniXNU-tb9707f
./unixnu tree -D ../UniXNU-tb9707f
./unixnu build kernel
./unixnu build package
./unixnu build firmware --uefi ../uefi-tb9707f
./unixnu build payload --unique-chip-id <hex> --trust-cache <bundle>
./unixnu bootimg --uefi ../uefi-tb9707f --dtb <firmware.dtb>
```

For a Mu-Silicium initrd payload, include `UniXNURamDiskDxe`, DiskIoDxe and FAT
support in the firmware DSC and FDF. Follow
[required firmware integration](https://unixnu.com/porting/uefi-firmware#required-integration).

Record commands, revisions, output paths, results, and unresolved inputs. Report
hardware boot, storage, display, input, and GPU results separately.

## Porting record

`porting.toml` is authoritative. Update each affected area's findings or evidence with
its code change. Keep source, host and device evidence separate and bound to their
tested revision.
