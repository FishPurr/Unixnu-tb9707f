# Build record

What has actually been run for this board, in the order the porting guide gives, with the
outputs it produced. This is host evidence: no step below has run on a tablet.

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
| payload | `payload.img` 180 MiB, kernel + ADT from `dts/tb9707f.dts` + trust bundle |
| boot image | `boot.img` 191135744 bytes, sha256 `adb94d3e8e44f783236387f3a3091a27977a6c95b9ce0945dcd990bd56126194`, header version 4 |

The boot image's own verifier unpacks it and compares every part with its input: the gzip
body round-trips to shim + firmware volume, the appended device tree matches byte for byte,
and the ramdisk equals the payload.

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
