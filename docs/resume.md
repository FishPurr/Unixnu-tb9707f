# Resume here

State at the pause on 2026-11-02. Everything below is on disk in the UTM VM and mirrored
to the host workspace; nothing is in memory only.

## Where everything is

| What | Host | VM |
| --- | --- | --- |
| Device repository | `UniXNU-tb9707f/` | `~/UniXNU-tb9707f` |
| Firmware fork | `uefi-tb9707f/` | `~/uefi-tb9707f` |
| UniXNU checkout | `unixnu-src/` (read-only copy of docs) | `~/UniXNU` |
| Built images | `out/` | `~/out/` |
| Stock partition dumps | `device-backup/` | `~/stock/` |
| IPSW | `ipsw/` | `~/UniXNU/refer/` |
| Toolchain | — | `/opt/unixnu-linux` |
| Build logs | — | `~/logs/` |

SSH to the VM: `ssh -i /tmp/unixnu_vm_key moe@192.168.64.2` (password `12345678`). The key
lives in `/tmp` and does **not** survive a host reboot; regenerate it and re-add the public
key to `~/.ssh/authorized_keys` with `expect` when that happens.

## The images

| File | Bytes | sha256 (first 16) | Layout |
| --- | --- | --- | --- |
| `out/tb9707f-boot.img` | 96763904 | `0454ddcd414bb7e5` | header **v4**, DTB appended in the kernel field — does not run on this bootloader |
| `out/tb9707f-boot-v2.img` | 97542144 | `83f04657af596e65` | header **v2**, every field matching stock, stock dtb section, 90 MiB payload |
| `out/tb9707f-diag-v2-noramdisk.img` | 3170304 | `bb5807a394f52bf6` | header **v2**, same fields, **no ramdisk** — isolates image size |

Inputs those images embed:

| Input | Bytes | sha256 (first 16) |
| --- | --- | --- |
| `kernel.macho` | 51318784 | `710601d3d7db9e73` |
| `payload.img` | 94371840 | `366400a225de96e5` |
| `SILICIUM_UEFI.fd` | 3145728 | `777937a996c03b1b` |
| `stock-dtb.bin` (stock dtb section) | 1606983 | `523cc498a6874393` |
| `kernel.gz` (gzip of shim + firmware volume) | 1553778 | `b588af97c295553a` |
| trust cache bundle | 61356 | `7416ca4f…` (the hash the OS profile allows) |

## Partition state on the tablet

| Partition | Holds | Written by |
| --- | --- | --- |
| `boot_a` | stock, sha256 `b3c6042975c772a05e1af5477f9a119ee828cd7f26c170e0610c2d22ebf8e521` | never |
| `boot_b` | the **v4** image — known not to run | this port |
| `recovery_a` | the **v2** image | this port |
| `recovery_b` | stock, sha256 `b97133035f80ee5d9e9589e0cde6f601f396f0454af0bf607fb5d560dc296146` | never |

`boot_a` and Android are intact, so the tablet always comes back.
All four stock dumps are good and verified against their device-side hashes, so every
partition this port touched can be put back exactly as it was:

```sh
fastboot flash boot_a     device-backup/boot_a-stock.img
fastboot flash boot_b     device-backup/boot_b-stock.img
fastboot flash recovery_a device-backup/recovery_a-stock.img
fastboot flash recovery_b device-backup/recovery_b-stock.img
```

## What is proven

The whole build chain, on the host: toolchain, kernel + prelink, package, firmware volume,
payload, boot image, each stage verified by the tool and the last one also by an independent
unpack. Details and hashes in [`build-record.md`](build-record.md).

On the tablet: the unit is kona with board id `0x2010008`, SM8250-AC at 3.19 GHz, ~11.9 GiB of
RAM, and every value this repository uses was read from it and cross-checked against the
bootloader. The image writes and reads back byte for byte.

What is **not** proven: that any image of ours runs. Nothing has yet reached the UniXNU menu.

## The next experiment

Two variables are still uncontrolled: the header version (now matched to stock) and the image
size (94 MiB payload against a stock 3.3 MiB ramdisk). Run them in this order, one flash each,
and watch the panel — it is the only observable.

```sh
# 0. Tablet in fastboot, and someone is watching the screen.
#    Keep boot_b as the slot under test so boot_a stays untouched.
fastboot flash boot_b tb9707f-diag-v2-noramdisk.img
fastboot --set-active=b
```

| Panel after `set-active=b` | Meaning | Next |
| --- | --- | --- |
| UniXNU menu, or anything other than recovery | the boot chain works and size was the blocker | repeat with `tb9707f-boot-v2.img` |
| recovery, then fastboot | a v2 image with no ramdisk still does not run | the problem is not size; compare against stock recovery byte for byte |
| dark and stays dark | the firmware may be running with no USB | hold power 10–20 s, then check if it re-enumerated |

Then the full image:

```sh
fastboot flash recovery_a tb9707f-boot-v2.img   # or boot_b, whichever slot is under test
fastboot --set-active=b
```

## Getting back to Android

The old `boot_b` content does not matter, so:

```sh
fastboot --set-active=a
```

If the unit is latched into recovery, the slot round trip clears it — measured, repeatedly:

```sh
fastboot --set-active=b && fastboot --set-active=a
fastboot reboot
```

If it is unresponsive, hold power 10–20 s. `fastboot boot` does not exist on this bootloader,
so nothing can be tried from RAM; a slot must be flashed.

## Gotchas that cost time already

| Symptom | Cause |
| --- | --- |
| `FAILED (remote: 'unknown command')` on `fastboot boot` | this bootloader has no boot-from-RAM; flash a slot |
| every normal boot goes to recovery | a failed boot latched the recovery route; re-select a slot |
| slot b only ever shows recovery | `boot_b` held the v4 image, which the bootloader will not run |
| `clang: error: unsupported option '-fptrauth-…'` in the firmware step | the XNU toolchain's `CommandLineTools/usr/bin` was first on `PATH`; EDK II needs `PATH=/opt/unixnu-linux/bin:$PATH` only |
| `No address associated with hostname` for `api.github.com` | the VM's uplink resolver; pinned to `1.1.1.1` in `/etc/systemd/resolved.conf.d/` |
| `GenFv … same file GUID` | `DiskIoDxe`/`FatDxe` must not be added to 9707fPkg; its own includes embed them |
| `ADT handoff requires one contiguous DRAM range` | `/memory` may name one range; the handoff is the 11 GiB above the firmware's bank |

## Rebuilding from scratch

```sh
cd ~/UniXNU
export PATH=/opt/unixnu-linux/bin:$PATH
./unixnu defconfig tb9707f_defconfig -D ../UniXNU-tb9707f
./unixnu build kernel  -D ../UniXNU-tb9707f
./unixnu build package -D ../UniXNU-tb9707f
./unixnu build firmware -D ../UniXNU-tb9707f --uefi ../uefi-tb9707f
./unixnu build payload -D ../UniXNU-tb9707f --unique-chip-id 0x1254d459 \
  --trust-cache build/tb9707f.trustcache
```

`unixnu bootimg` only produces header version 4 and appends the device tree to the kernel
field, which this bootloader does not accept. The two v2 images were packed directly with
Mu-Silicium's `Resources/Scripts/mkbootimg.py` using the fields measured from stock; see
`build-record.md`. Making that a first-class option in `unixnu bootimg` is open work.
