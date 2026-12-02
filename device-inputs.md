# Device inputs to extract from the TB-9707F

**Status: done.** Every input this page asks for has been read from the unit and is in
`board.toml` and `dts/tb9707f.dts`; the results are tabulated in
[`build-record.md`](build-record.md#on-the-tablet). The page is kept as the procedure,
because the numbers below are what a second unit, or this one after a ROM change, has to be
re-read against.

Every value in `board.toml` and `dts/tb9707f.dts` that is a `REQUIRED_` token or a
zero has to come from this tablet. This page is the extraction list: what to run, what it
produces, and which file it replaces.

Nothing here may be copied from another board. The published SM8250 ports disagree with
each other on the DRAM base, the splash region and the partition geometry, so a copied
value produces a silent failure at handoff rather than an error.

## 0. Prerequisites the tablet must satisfy

| Requirement | How to check |
| --- | --- |
| Bootloader unlocked | `fastboot getvar all` reports `unlocked: yes`, or the boot screen says so. Lenovo issues an unlock file per device; without it nothing else here matters. |
| `fastboot boot` accepted | Measured on this unit: **not implemented**. `fastboot boot` transfers the image (`Sending 'boot.img' … OKAY`) and then answers `FAILED (remote: 'unknown command')`, so bring-up has to flash a slot. Keep `boot_a` untouched and use `boot_b`. |
| Root shell on stock Android | `adb shell su -c id` prints `uid=0`. Needed for `dd` and for `/proc/device-tree`. |
| A host with adb + fastboot | `platform-tools`. |

## 1. Identity (feeds `porting.toml` area `configuration`)

```sh
adb shell 'getprop | grep -E "ro\.product\.(device|name|model)|ro\.board\.platform|ro\.boot\.(hardware|slot_suffix|verifiedbootstate)|ro\.build\.fingerprint"'
adb shell 'cat /proc/cpuinfo | head -40'
fastboot getvar all
```

Record: codename, platform string, the enabled-core list, the SoC revision, and the
bootloader version. The `fastboot getvar all` output also gives the partition sizes that
section 4 needs.

## 2. Device tree — the single most useful input

Android exposes the live FDT. Pull both forms; the binary is authoritative and the
`/proc/device-tree` tree is easier to read.

```sh
adb shell su -c 'cat /sys/firmware/fdt' > stock-fdt.dtb
adb shell su -c 'tar -C /proc -cf - device-tree' > device-tree.tar
dtc -I dtb -O dts stock-fdt.dtb -o stock-fdt.dts    # on the build host
```

From `stock-fdt.dts` come, in this order of importance:

| Node | Replaces | Notes |
| --- | --- | --- |
| `/memory` | `dts/tb9707f.dts` `memory@...` | Bank base, count and size. Also sets `payload.dram_size` and `payload.adt.owned_memory_size`. |
| `/reserved-memory/*` | `splash_region@...` | The ABL's splash region must be exact: too small drops a live region, too large withholds memory. |
| `/cpus/cpu@*` | cluster assignment | Confirms which cores are enabled and the Gold/Silver split. |
| `/soc@0/ufshc@*`, `/soc@0/phy@*` | reference only | The SoC DTSI already carries the SM8250 ranges; this confirms nothing was moved. |
| `/soc@0/i2c@*` or `spi@*` touch node | `porting.toml` area `input` | Part number, bus, interrupt and reset GPIOs. |
| `/soc@0/dsi@*` or `mdss` panel node | `porting.toml` area `display` | Resolution, timings, backlight path. |
| `/soc@0/gpu@*`, `/soc@0/gmu@*` | `porting.toml` area `gpu` | Confirms the A650 register blocks were not moved. |

## 3. Memory map and reservations as the running system sees them

```sh
adb shell su -c 'cat /proc/iomem'
adb shell su -c 'cat /proc/meminfo | head -5'
adb shell su -c 'cat /sys/kernel/debug/memblock/reserved 2>/dev/null'
```

`/proc/iomem` names the firmware-reserved ranges that `/reserved-memory` does not mention.
Keep the output verbatim as evidence; it is the cross-check for section 2.

## 4. Partition geometry and boot partition size

```sh
adb shell su -c 'ls -l /dev/block/by-name/'
adb shell su -c 'cat /proc/partitions'
adb shell su -c 'blockdev --getsize64 /dev/block/by-name/boot_a'
adb shell su -c 'blockdev --getsize64 /dev/block/by-name/userdata'
```

The GPT itself, with LBAs, comes from the first 34 sectors of the disk:

```sh
adb shell su -c 'dd if=/dev/block/sda of=/data/local/tmp/gpt.bin bs=512 count=34'
adb pull /data/local/tmp/gpt.bin
sgdisk --print gpt.bin      # on the build host
```

| Value wanted | Replaces |
| --- | --- |
| `userdata` first LBA | `[userdata] first_lba` |
| `userdata` last LBA | `[userdata] last_lba` |
| logical block size of that entry | `[userdata] lba_bytes` |
| `boot_a` size | `[payload] size_mib` (leave 10% headroom; the builder refuses above 95%) |

If `/dev/block/sda` is not the disk that holds `userdata` on this unit, use the path
`ls -l /dev/block/by-name/userdata` resolves to and its whole-disk parent.

## 5. Storage controller facts (feeds area `storage`)

```sh
adb shell su -c 'cat /sys/class/scsi_device/*/device/model'
adb shell su -c 'for d in /sys/block/sd*; do echo "$d $(cat $d/size) "$(cat $d/device/model 2>/dev/null)""; done'
adb shell su -c 'cat /proc/partitions'
```

This gives the LUN count and each LUN's block count — the values an SM8250 UFS driver fork
must reproduce, together with the stream configuration the vendor firmware leaves behind.

## 6. Firmware blobs (feed `proprietary-files.txt`)

```sh
adb shell su -c 'ls -l /vendor/firmware/ 2>/dev/null'
adb shell su -c 'ls -l /vendor/firmware_mnt/image/ 2>/dev/null'
adb shell su -c 'find /vendor -name "a650*" -o -name "*zap*" 2>/dev/null'
```

Expected, for the GPU stage: `a650_gmu.bin`, `a650_sqe.fw`, and the ZAP shader
(`a615_zap.mdt` plus its `b0x` segments). Copy them out with hashes:

```sh
adb pull /vendor/firmware_mnt/image/a650_gmu.bin
shasum -a 256 a650_gmu.bin       # becomes a \`path|sha256\` line in proprietary-files.txt
```

## 7. Display and touch identification (areas `display`, `input`)

```sh
adb shell su -c 'dmesg | grep -iE "panel|dsi|touch|focaltech|novatek|goodix|synaptics"'
adb shell su -c 'ls /sys/class/input/'
adb shell su -c 'cat /sys/class/graphics/fb0/modes 2>/dev/null'
adb shell su -c 'wm size; wm density'
```

## 8. Log channels available (area `diagnostics`)

```sh
adb shell su -c 'ls -l /dev/ttyMSM* 2>/dev/null; ls -l /dev/ttyGS* 2>/dev/null'
adb shell 'getprop | grep -iE "console|serial"'
```

A tablet with no exposed UART has to rely on the board package's on-panel diagnostic page
(`boot-progress=3`, read by `package/BootProgress.c`) plus a persistent log, exactly as the
published SM8250 ports did. Both live in the board package, which this repository has not
written yet, so neither is available to the first stage.

The stock command line already names `console=ttyMSM0,115200n8` with
`earlycon=msm_geni_serial,0xa90000`, so a GENI UART exists on the SoC side; whether this
tablet brings it out on a connector is the open question.

## 9. Deliverable

Put the extracted files in one directory and hand over either the files or the following
summary. Every item maps to a line that will change in this repository.

```text
identity:      codename / platform / SoC revision / bootloader version / unlocked?
stock-fdt.dts: /memory banks + /reserved-memory list
gpt.txt:       userdata first_lba last_lba lba_bytes, boot_a size
iomem.txt:     /proc/iomem verbatim
ufs.txt:       LUN count and block counts
firmware:      a650_gmu.bin, a650_sqe.fw, zap shader, Wi-Fi board data
touch:         part number, bus, irq/reset gpio
panel:         resolution, timings, backlight path
logs:          available console devices
```
