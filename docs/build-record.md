# Build record

What has actually been run for this board, in the order the porting guide gives, with the
outputs it produced. The build half is host evidence; the last section is what has run on
the tablet itself.

Host: Ubuntu 24.04 in a QEMU VM (5 vCPU, 8.5 GiB), toolchain from
`scripts/linux/setup-toolchain.py` at `/opt/unixnu-linux`. The build copy of the device
repository substitutes the two inputs that are still missing (userdata geometry and the boot
partition size) and renames the board so its output never mixes with this repository's; see
`docs/device-inputs.md` for what those two values must come from.

## Inputs

| Input | Value | Check |
| --- | --- | --- |
| IPSW | `iPad_Pro_HFR_17.7.11_21H461_Restore.ipsw`, 6835124840 bytes | sha256 `c84ad24b…a1451`, equal to the Apple CDN's own digest |
| kernelcache.decompressed | 46415872 bytes | sha256 `f18b4df865405f2a287b84977d7aca745e056d656d9fc9df1662970ce2969de7`, equal to the OS profile's pin |
| Trust cache bundle | 61356 bytes, entries 2478 + 76 | sha256 `7416ca4f8377146626bb284e2133c76bee6cb4e3ee0af5d648b186235a7323a7`, the first hash the OS profile allows |

The trust bundle is `scripts/bundle-ipsw-trust.py build/tb9707f.trustcache` over the two
unchanged IPSW members, `044-76040-038.dmg.trustcache` (StaticTrustCache) and
`044-76034-038.dmg.trustcache` (Cryptex1,SystemTrustCache).

## Stages

```sh
./unixnu defconfig tb9707f_defconfig -D <device>
./unixnu fetch -D <device>            # 62 patches resolve, soc pinned at 166235ec
./unixnu build kernel -D <device>
./unixnu build package -D <device>
./unixnu build firmware -D <device> --uefi ../uefi-tb9707f
./unixnu build payload -D <device> --unique-chip-id <hex> --trust-cache <bundle>
./unixnu bootimg -D <device> --uefi ../uefi-tb9707f --dtb <9707f.dtb> -o boot.img
```

| Stage | Result |
| --- | --- |
| kernel | `kernel.macho` 51318784 bytes, sha256 `9e3ca1920760feb49903ff6d2ab94befa9b030dfc771a82de7c66da1cfab17e4`, from 916 objects, Mach-O ARM64 execution, 31 prelinked roots |
| package | `UniXNU.efi` 95232, `UniXNUDxe.efi` 14336, `UniXNURamDiskDxe.efi` 15360 (AARCH64-DEBUG) |
| firmware | `SILICIUM_UEFI.fd` 3145728 bytes, exactly `FD_SIZE`; uncompressed `FVMAIN.Fv` 8982528 bytes; six modules embedded |
| payload | `payload.img` 94371840 bytes (90 MiB, sized to the 96 MiB boot partition), kernel + ADT from `dts/tb9707f.dts` + trust bundle |
| boot image | `boot.img` 96763904 bytes, sha256 `0454ddcd414bb7e58d8603a3f0f3276f92035d2ee5efb62bd08c63c43234fa1a`, header version 4 |

The boot image's own verifier unpacks it and compares every part with its input: the gzip
body round-trips to shim + firmware volume, the appended device tree matches byte for byte,
and the ramdisk equals the payload. An independent unpack of the same file gives the same
structure: header version 4, a 112-byte shim whose ARM64 header reads text_offset
`0x9fc00000` and image_size `0x300070` (= shim + firmware volume exactly), the 3145728-byte
firmware volume, the 827032-byte appended device tree, and the 94371840-byte FAT payload.

## On the tablet

The unit is connected over adb (root through Magisk) and its bootloader has been entered and
left several times. Nothing below writes anything except the one `boot_b` flash, which was
preceded by a dump of both boot partitions.

| Observation | Result |
| --- | --- |
| `/proc/device-tree/compatible` | `qcom,kona-mtp qcom,kona qcom,mtp` — kona, not the Xiaomi identity the properties claim |
| `qcom,msm-id` / `qcom,board-id` | `0x164 0x20001` / `0x2010008` — the board id the vendored `9707f.dts` carries |
| `/sys/devices/soc0` | `KONA`, family `Snapdragon`, soc_id 356 |
| `cpu7` max frequency | 3187200 kHz (Snapdragon 870, SM8250-AC); `cpu0` 1804800 kHz |
| `/proc/device-tree/memory/reg` | three banks: 0x80000000+0x39900000, 0xc0000000+0x140000000, 0x200000000+0x180000000 |
| `MemTotal` | 11936476 kB — the 12 GiB SKU, not the 8 GiB unit the vendored tree describes |
| `cont_splash_region` | 0x9c000000+0x2300000, as the vendored tree states |
| UFS device | Samsung KLUEG8UHDC-B0E1; boot partitions on LUN `sde`, userdata on `sda` |
| GPT of `sda` | 4096-byte blocks, userdata first_lba 2315048, last_lba 61933562 |
| `fastboot getvar` | `unlocked: yes`, `product: kona`, `current-slot: a`, `partition-size:boot_a/boot_b 0x6000000`, `partition-size:userdata 0x38DB4D3000` |

```text
boot_a stock  100663296 bytes  b3c6042975c772a05e1af5477f9a119ee828cd7f26c170e0610c2d22ebf8e521
boot_b stock  100663296 bytes  b3c6042975c772a05e1af5477f9a119ee828cd7f26c170e0610c2d22ebf8e521
```

Both dumps were taken through adb before the first write and are kept outside the device. The
two slots held identical content.

### `fastboot boot` is not implemented

```text
$ fastboot boot tb9707f-boot.img
Sending 'boot.img' (94496 KB)                        OKAY [  0.264s]
Booting                                              FAILED (remote: 'unknown command')
```

The image is transferred and the command is refused, so this bootloader has no
boot-from-RAM path. Bring-up has to flash a slot. That is why `docs/device-inputs.md` lists
`fastboot boot` as a prerequisite to check rather than assume.

### The flash that was performed

With `current-slot: a`, writing `boot_b` changes nothing about what the tablet boots, so the
image could be installed and verified with the running system untouched:

```text
$ fastboot flash boot_b tb9707f-boot.img
Sending 'boot_b' (94496 KB)                          OKAY [  0.227s]
Writing 'boot_b'                                     OKAY [  1.522s]

$ dd if=/dev/block/by-name/boot_b ... | head -c 96763904 | sha256sum
0454ddcd414bb7e58d8603a3f0f3276f92035d2ee5efb62bd08c63c43234fa1a
```

The readback matches the image byte for byte and the rest of the 96 MiB partition is zero.

### What has not been done

`fastboot --set-active=b` has not been run. It is the step that actually boots UniXNU, and
it cannot be confirmed without looking at the panel: the first stage's only log channel is
the firmware framebuffer, and no serial console is wired up. Recovery is
`fastboot --set-active=a`, since `boot_a` and the whole of Android are untouched.

## What the build cost, and why

Four defects stood between this repository and a build image. Each is recorded in
`porting.toml` where it belongs, but they are worth seeing together because every one of them
presents as a build failure rather than as a missing input:

1. **Patch order.** `zzz-boot-progress.patch` needs the block
   `patches/xnu/sheng-platform-power.patch` inserts, and no shared series lists that patch.
   `patches/xnu/series-pre-os` places it ahead of the OS series.
2. **DNS.** The VM's uplink resolver does not resolve `api.github.com`; the kernel step reads
   the DriverKit header listing from there and stops after the patch series. Pinned to
   `1.1.1.1` in `/etc/systemd/resolved.conf.d/`.
3. **EDK II compiler.** `CLANG_BIN` resolves through `PATH`, and the XNU toolchain's
   `CommandLineTools/usr/bin` holds the Darwin wrapper. With that directory first, EDK II
   compiles for `arm64e-apple-macos26.0` and rejects `-fptrauth-…`. The firmware step needs
   `PATH=/opt/unixnu-linux/bin:$PATH` only.
4. **Header version.** `unixnu bootimg`'s `verify()` parsed the Android header with the
   version 0 to 2 layout, so a correct version 4 image failed its own check. Fixed to read the
   version first.

Two more are properties of the platform rather than defects, and are recorded in
`README.UniXNU.md` in the firmware repository: `DiskIoDxe` and `FatDxe` must not be added to
9707fPkg (its own includes already embed them, and a duplicate GUID fails `GenFv`), and
BootShim's ARM64 `image_size` must cover the shim plus the volume.
