# Build record

## Latest diagnostic iteration (2026-11-15)

See `bringup-kextbootstrap-20261115.md` for the current patches, compiler failure and correction, and prior hardware observations. No stall inside OSKextRemoveKextBootstrap has yet been established.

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
## 2026-11-12: the owner-verified root input, and where storage actually stops

The storage stage did not fail on the UFS driver. It failed on the two qualification inputs
that sit between the driver and the linker, and both of them turned out to be reachable from
this Linux build host except for one capture that needs QEMU.

### The SystemOS policy and the probe archive

`scripts/build-xnu-4k-baseline.sh` refuses `XNU_BOOT_PROGRESS` without
`XNU_NATIVE_UFS=1` and `XNU_OWNER_ROOT_AUDIT=1`, and `XNU_VERIFIED_ROOT_PROBE=1` in turn
requires `build/verified-root-xnu/libVerifiedRootProbe.a`. Upstream produces that archive in
two steps: `scripts/build-owner-os-policy.py` signs a volume on macOS through `hdiutil`,
`diskutil` and `/dev/rdiskN`, and `scripts/build-verified-root-probe.py` cross-builds the
archive around the result.

Neither step needs a Mac for this board. The SystemOS member of the selected IPSW,
`044-76034-038.dmg`, is 3303014400 bytes, exactly 806400 blocks of 4096, and its SHA-256 is
`b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f` — the digest the probe
recipe records, so this IPSW is the one the profile was qualified against. Its APFS volume
UUID is `8846FE78-2910-4297-AF97-D59BB6F8FC16`, read from the volume superblock at block 4543.
`kits/VerifiedRoot/tools/manifest.py` signs the block table with a 3072-bit owner key, and
`kits/VerifiedRoot/src/verified_root.c` with `tests/openssl_provider.c` builds a host library
that re-reads all 806400 blocks through the same parser the kernel uses.

`scripts/build-verified-root-bundle.py` is that recipe. It writes
`build/verified-root-systemos/` and then cross-builds `build/verified-root-xnu/libVerifiedRootProbe.a`
(25862708 bytes) with two deltas from the upstream probe script, both recorded in its
docstring: the recorded `bsd_init.o` command line passes `-I build/xnu/ios-obj/EXPORT_HDRS/libsa`
before anything has exported that directory, and it turns `-Wunsafe-buffer-usage` and
`-Wshadow-header` into errors for freestanding kit code.

### The storage ABI audit

Linking `libShengUfs.a` then failed on the original-ABI names the prelinked kernel does not
export: `__ZN7IOMedia9metaClassE`, `__ZNK20IOBlockStorageDevice11getPropertyEPK8OSSymbol`,
`__ZTV20IOBlockStorageDevice`, plus `_verified_root_policies` and
`_native_verified_block_root_authorized`. Those are what a bindings archive supplies, and the
bindings come from `build/storage-abi/interface-audit.json`.

`scripts/audit-storage-interface.py` runs on Linux with three substitutions: `UNIXNU_SDKROOT`
pointing at the tree's `fakeroot` (the `xcrun` shim resolves `-show-sdk-path` from it),
`dwarfdump` resolving to `llvm-dwarfdump`, and `-Wno-missing-designated-field-initializers`
because this clang reports new missing-field diagnostics in XNU's own headers. With those it
compiles the public Darwin 23 `IOBlockStorageDevice.cpp` and confirms the facts the bindings
depend on: the 0x90 instance size, the 190-slot dispatch table and the 14
`___cxa_pure_virtual` traps, all matching the original kernelcache extents.

It then asks for `build/darwinboot-storage-native-metadata/gdb-stop.json`: a live snapshot of
the running kernel's storage metadata, captured with `scripts/qemu-entry/gdb-stop.py` in the
native APFS scenario. That is the one input this environment cannot produce — there is no
`qemu-system-aarch64` on the build host and no sudo to install one.

`scripts/build-storage-candidate.py` prepares the other input the audit reads,
`build/xnu-prelink/native-apfs-load-positive.{macho,json}`, from this board's own prelink
output: 119 extents over 30 modules including `com.apple.iokit.IOStorageFamily` and
`com.apple.filesystems.apfs`, with the per-module `__TEXT_EXEC` digests the audit compares.

### Where the defconfigs stand

`configs/tb9707f_defconfig` is the bring-up target that links today. The storage target moved
to `configs/tb9707f_storage_defconfig`, which carries the switches, the two remaining inputs
and the reason for each, so the intent is in the repository rather than in a log.
## 2026-11-12 (later): the text channel links, and the kernel really does stop in arm_vm_init

### The text channel is now a board artifact

`patches/xnu/tb9707f-boot-progress.patch` forces `XNU_BOOT_PROGRESS` on from
`osfmk/kern/boot_progress.h`, after the kernel build has already passed
`-DXNU_BOOT_PROGRESS=0`, and `CONFIG_XNU_EXTRA_LD_ARCHIVES` force-loads
`build/boot-progress/libBootProgress.a` so the `boot_progress_*` calls resolve. The kernel
links with 13 `boot_progress` symbols and `video_console.o` references
`boot_progress_active`, `boot_progress_bind` and `boot_progress_putc`. None of it paints yet,
because the kernel never reaches `video_console`.

The archive recipe needs `video_console.o.json` from a previous build of the same tree (it
reuses that recorded command line), and the payload step needs the entry probe's symbol names
exactly as `llvm-nm` prints them: `_arm_init`, `_PE_create_console`, `_serial_init`,
`_PE_consistent_debug_inherit`. `arm_init` and `PE_create_console` are refused with
"No symbol ... in the kernel", and because the payload step still exits successfully the image
looks fine while carrying an unpatched kernel — a silent result that cost two boot cycles here.

### Where the kernel stops

With the probe actually installed, the four questions and their answers:

| Question (stage-4 reset after call #1 in `_arm_init`) | Device |
| --- | --- |
| `_PE_create_console` | did not reset |
| `_serial_init` | did not reset |
| `_PE_consistent_debug_inherit` | did not reset |

So the kernel paints the blue and magenta bands — kernel entry with the MMU off, and the point
just before the MMU is enabled — and then never returns to `_arm_init`. The stop is inside
`arm_vm_init`.

Two things this corrects in the earlier record: the claimed "reset after `_arm_vm_init`"
cannot stand, because that probe was installed with a symbol name the tool does not resolve;
and the stop is not caused by the text channel — an A/B image built from the kernel without
that patch (`34093aac…`) paints the same two bands and stops in the same place.

A panic screen on the same image draws nothing, so the stop is not a `panic()` that the screen
can render. The first candidates to test next, in order:

1. `#if !defined(ARM_LARGE_MEMORY)` in `arm_vm_init.c` panics with "Unsupported memory
   configuration" when `mem_size` exceeds half the kernel VA window; this build passes
   `LARGE_MEMORY_DEFINE=-UARM_LARGE_MEMORY` and the board hands over 11 GiB. Defining
   `ARM_LARGE_MEMORY` from a board patch is the cheap experiment, but check the window size
   first: `(VM_MAX_KERNEL_ADDRESS - VM_MIN_KERNEL_ADDRESS) / 2` may well be larger than 11 GiB.
2. The physmap window that `arm_vm_init` builds from `args->memSize`/`physBase` against the
   11 GiB owned range and the 16 MiB video window it also maps.
3. Bisect inside `arm_vm_init` the same way, one call site per boot.

### The payload probe keys

`[payload]` takes `panic_screen`, `entry_probe_reset_delay`, `entry_probe_reset_after`,
`entry_probe_reset_in`, `entry_probe_reset_occurrence` and `entry_probe_reset_before`.
`entry_probe_reset_after` + `entry_probe_reset_in` select the stage-4 stub, and
`panic_screen` shares the same zero padding, so a run uses one or the other.
## 2026-11-12 (final): the kernel prints on the panel

The text channel works. Three changes were needed, and each one was invisible until the
previous one was fixed.

1. **The channel had to be turned on from the board.** `patches/xnu/tb9707f-boot-progress.patch`
   forces `XNU_BOOT_PROGRESS` in `osfmk/kern/boot_progress.h` (the build passes
   `-DXNU_BOOT_PROGRESS=0`), and `CONFIG_XNU_EXTRA_LD_ARCHIVES` force-loads
   `build/boot-progress/libBootProgress.a`.
2. **Every entry point had to be guarded on `bound`.** `arm_init` calls
   `boot_progress_stage("arm_vm_init returned")` a few instructions after the MMU is enabled,
   long before any framebuffer is bound. `boot_progress_stage` and `glyph` wrote through a null
   base, so the kernel took a data abort there. With that guard the kernel gets past
   `arm_vm_init`, past `PE_consistent_debug_inherit`, and reaches `serial_init` (all three
   confirmed with the stage-4 reset stub one call site per boot).
3. **The bind has to happen before `PE_create_console` and be device-mapped.**
   `patches/xnu/tb9707f-early-bind.patch` binds the boot-args window right after
   `arm_vm_init` returns, using `ml_io_map` — the same call pexpert uses for the GIC and the
   timer. `ml_io_map` returns `vm_offset_t`, not `void *`; the first attempt did not compile
   and, because the payload and boot-image steps still succeed against the previous kernel, two
   flashed images looked like "still no text" while carrying code that was never built. A
   cacheable physmap alias of the same pages is not enough: the writes stay in cache and the
   display never sees them.

Result on the panel: white text on the splash window, ending at `kprintf initialized`. That is
the `kprintf` in `arm_init` immediately before `PE_create_console()`, so the kernel now runs
through `kernel_startup_initialize_upto(STARTUP_SUB_KPRINTF)` and stops inside the video
console initialization. Next: bisect `PE_create_console` → `PE_initialize_console` →
`initialize_screen`, then the kernel has its console and `-v` output reaches the panel.

Board state that produced this: `kernel_args = ["-v"]`, no entry probe and no panic screen in
the payload, kernel sha256 `285cac73c5001999e386de0e03b1a0371907a69fb79d48a849b2e57a6620d9aa` at
the last successful early-bind build. The working kernel is kept at
`vm-artifacts/kernel-text-working-20261112.macho` and the image that printed at
`out/2026-11-12/tb9707f-boot-v2-devbind2-20261112.img`.

### Build traps that cost boot cycles here

| Trap | Effect |
| --- | --- |
| The payload step keeps its exit status when `patch-xnu-entry-probe.py` cannot resolve a symbol name | the image ships an unpatched kernel and looks like a result |
| `./unixnu build kernel ``|| exit`` in a retry loop, kernel fails, payload and bootimg still run | identical symptom: the previous kernel ships |
| A C compile error inside the kernel build produces no `error:` line in the captured log | the recipe fails silently; compile the object by hand from its `.o.json` to see why |
| `arm_init.o` left over from an older source | the new code never links; delete the object and its record |
## 2026-11-12 (cont.): the console comes up, and the kernel reaches thread daemon init

One more silent abort stood between "text works" and "the console exists":

`PE_create_console()` starts with `check_for_panic_log()`, and pexpert's **BCM2837** machine
header — the one this build selects — defines `PLATFORM_PANIC_LOG_PADDR 0x3c0fc000`. That is a
Raspberry Pi address; this board's DRAM starts at `0x80000000`. The no-DT branch of that check
maps the address with `ml_io_map_wcomb` and then `bzero`s it, so the write lands in memory the
board does not have, the CPU takes an external abort, and nothing can report it — the panel just
stopped after `tb9707f: create console`.

`CONFIG_XNU_DT_PANIC_REGION=y` (what sheng sets) selects the device-tree branch instead, which
returns quietly when `/pram` is absent. With it the console initializes and the kernel walks the
whole `kernel_bootstrap_log` ladder.

Frontier now: the last line is `thread_daemon_init`, i.e. the kernel printed that phase and is
inside `thread_daemon_init()` in `osfmk/kern/thread.c`, which creates three real kernel threads
through `mpsc_daemon_queue_init_with_thread` (thread-stack, thread-exception,
thread-backtrace). The next question is which part of kernel thread creation stops: candidates
are `kernel_thread_start` itself, `machine_thread_create`, and the exception/FP state setup it
performs.

Working artifacts for this state: `vm-artifacts/kernel-dtpanic-20261112.macho` and
`out/2026-11-12/tb9707f-boot-v2-dtpanic-20261112.img`.

### Two more markers worth keeping

`patches/xnu/tb9707f-early-bind.patch` now also drops `boot_progress_stage("tb9707f: create
console")` before `PE_create_console()` and `("tb9707f: console created")` after it, which is
what localised this to a single call, and it marks the boot-args video base **and**
`PE_state.video.v_baseAddr` with the b0 bit — `PE_init_platform` copies the address into
`PE_state.video` before `arm_vm_init` runs, so marking only the boot args changed nothing that
`initialize_screen` reads.
## 2026-11-12 (cont.): the kernel boots into bsd_init and waits for a root device

Two more switches stood between "console" and an OS:

1. `CONFIG_XNU_CRYPTO_BOOTSTRAP="prelinked"`. With `"source"` the kernel bootstraps the
   compiled corecrypto and runs its FIPS power-on self-test, which fails on this board:
   `panic(cpu 0 ...): "FIPS Kernel POST Failed (-2074)!" @corecrypto_kext.c:552`, right after
   `PE_init_iokit`. The prelinked provider omits only the source-provider entry in
   `prng_random.o` so the original prelinked corecrypto initialises instead — the
   configuration sheng and marble run.
2. Nothing else. The kernel then walked the whole bootstrap-thread phase list (the
   `tb9707f:` done markers from `patches/xnu/tb9707f-trace-startup.patch` confirm
   thread_daemon, thread_call, thread_bind, mapping_adjust and clock_service all returned),
   `kdp_init`, `bootprofile_init`, `sysctl`, and `PE_init_iokit`.

The panel then shows the entire `bsd_init` initializer sequence — `IOKitInitializeTime`,
`vfsinit`, `abinit`, `kqueue_init`, `eventhandler_init`, `aio_init`, `socketinit`,
`domaininit`, `memorystatus_init`, `bsd_autoconf`, `loopattach`, `ether_family_init`,
`net_init_run`, `inittodr` — and stops at:

```
bsd_init: calling setconf
```

`setconf()` calls `IOFindBSDRoot()` and nothing after it prints, so the kernel is waiting for a
block device to publish a BSD root. That is the honest boundary of the bring-up configuration:
this kernel has no storage transport, so no BSD root ever appears.

**Next milestone is the storage stage**: the UFS transport plus the owner-verified root, which
needs `build/storage-abi/interface-audit.json` (and therefore the live metadata snapshot
captured with the QEMU harness) and a bindings archive for `NativeUfsBlock`. QEMU itself is no
longer missing — `qemu-system-aarch64` 10.2.1 is unpacked at `~/qemu` with its libraries in
`~/qemu-libs`.

Working artifacts for this state:
`vm-artifacts/kernel-prelinked-20261112.macho`,
`out/2026-11-12/tb9707f-boot-v2-prelinked-20261112.img`. The kernel now prints; every line below
`bsd_init: calling setconf` in a later image is progress, not a new fault.
## 2026-11-12 (cont.): the storage ABI audit's addresses, and two dead ends on the way to them

The audit needs a live observation of the block-storage metaclass and the translation registers.
Two routes were tried; both are recorded here so the next session does not repeat them.

### What did work

`scripts/audit-storage-addresses.py` is a copy of `scripts/audit-storage-interface.py` with one
added flag, `--emit-addresses PATH`, that stops before reading the live snapshot and writes the
addresses the audit would read. Run from the resolved tree with `UNIXNU_SDKROOT=$PWD/.cache/fakeroot`,
`dwarfdump` resolving to `llvm-dwarfdump` and `-Wno-missing-designated-field-initializers` added
to its reference compile, it prints, for the candidate built from this kernel:

```text
meta         0xfffffff006add1d0    IOBlockStorageDevice::gMetaClass
service_meta 0xfffffff007ac94f8    IOService::gMetaClass
vtable       0xfffffff005cb44c0    190 slots, 176 matched
```

`meta` and `vtable` were identical across four separate kernel builds; `service_meta` moved once
when IOService's placement changed. The audit's own checks (0x90 class size, 190 slots, 176
kernel bindings, 14 pure-virtual traps) all pass; only the live snapshot is missing.

`scripts/build-storage-candidate.py` remains the way to freeze a candidate from a kernel:
`python3 scripts/build-storage-candidate.py <out>/<device>/<profile>/<config>/kernel`.

### Dead end 1: the probe in arm_init

Binding the window happens right after `arm_vm_init`, but the IOStorageFamily `__DATA_CONST`
extent is **not mapped yet** at that point: reading it faulted in `vm_fault_internal` and the
recursive fault panicked with "Invalid kernel stack pointer". Moving the same probe after
`PE_init_iokit` in `kernel_bootstrap_thread` is where it has to live.

### Dead end 2: PE_parse_boot_argn does not parse hex

Passing the addresses as `tbvmeta=fffffff006add1d0` yielded `0x006666600613730` and a data
abort on the resulting pointer: `PE_parse_boot_argn` turned `fffffff0` into `0x066666`. Passing
32-bit halves produced the same class of garbage. The addresses have to be written into the
source, not the command line.

### QEMU route, as far as it got

The AAVMF path needs no root to prepare: `qemu-system-aarch64` 10.2.1, `QEMU_EFI.fd`/`AAVMF_*_*.fd`
from the `qemu-efi-aarch64` deb and the three missing libraries are unpacked under `~/`. A staged
ESP exists at `~/qemu-esp` (UniXNU.efi, DarwinBoot.efi from the firmware build, the kernel, a
`make-dt.py --armvirt --armcpu` device tree and a `unixnu.toml` with a `type = "xnu"` entry).

Two QEMU details cost time and are worth keeping: `-nic none` is required (QEMU's default NIC
pulls the missing `efi-virtio.rom`), and the AAVMF pair must be the 64 MiB
`AAVMF_CODE.no-secboot.fd` plus a 64 MiB vars copy — the 2 MiB `QEMU_EFI.fd` does not fit the
`virt` flash slots. With that the firmware prints its banner and then goes silent for many
minutes under TCG, so the next question is whether BDS ever reaches the ESP and whether the
shell `startup.nsh` (`load DarwinBoot.efi` then `UniXNU.efi`) runs at all.

`type = "xnu"` entries need `gUniXNULoaderProtocolGuid` from DarwinBoot, and UniXNU says so
explicitly: "xnu: no loader protocol installed; UniXNU does not provide one".
## 2026-11-14: the storage ABI audit passes on hardware

The audit needed one live observation of the original block-storage metaclass plus the
translation registers. This board has no debugger, so the values came from the kernel's own text
channel and were typed back; the audit ran on them and passed every check:

```text
PASS: 190 ordinary iOS storage slots; 176 kernel bindings (162 inherited + 14 pure virtual)
Live original block/service sizes 0x90/0x88 and native 4K.
```

Panel values, read immediately before `bsd_init` calls `setconf()`:

| Field | Value |
| --- | --- |
| meta | `0xfffffff006add1d0` |
| svc (IOService metaclass) | `0xfffffff007ac94f8` |
| superclass link at meta+16 | `0xfffffff007ac94f8` |
| class size at meta+32 | `0x90` |
| class size at svc+32 | `0x88` |
| TCR_EL1 | `0x22a51a251a` (TG0 and TG1 both 4 KiB) |
| SCTLR_EL1 | `0x03454593d` (MMU on) |
| TTBR0_EL1 / TTBR1_EL1 | `0xc40b4000` / `0xc40b5000` |

### What the probe had to learn

**The metaclass is only constructed when the prelinked kext starts.** At `PE_init_iokit` the same
addresses read `link = 0`, `classSize = 0` — and so does the candidate image itself, whose
`__DATA_CONST` holds the pre-construction blob. The probe has to run after IOKit has started
services, which is why it sits between `kernel_bootstrap_thread`'s `PE_init_iokit` and
`bsd_init`'s `setconf()`, and the candidate image cannot fill those fields by itself.

**The console has to be frozen after the dump.** `package/BootProgress.c` now has
`boot_progress_freeze()`; without it the `bsd_init` lines that follow rewrapped the panel and
erased the values that had just been printed.

**Addresses in the source, not on the command line.** `PE_parse_boot_argn` does not parse hex —
it turned `fffffff0` into `0x666666` and the resulting dereference faulted.

### The three scripts this produced

| Script | Function |
| --- | --- |
| `scripts/audit-storage-addresses.py` | the storage audit with `--emit-addresses`: prints `meta`, `service_meta`, `vtable` for a candidate |
| `scripts/write-live-snapshot.py` | builds `build/darwinboot-storage-native-metadata/gdb-stop.json` from the panel values plus the candidate, and records which field came from where |
| `scripts/emit-metaclass-offsets.py` | derives `compiled_metaclass_offsets` from `OSMetaClass.cpo` DWARF, the one key the storage audit reads out of the AES record |

`build/storage-abi/interface-audit.json` is written for candidate `30f63177…`: 190 slots, 176
bindings, 14 pure-virtual traps, `live_native_4k = true`, live instance sizes
`0x90`/`0x88`.

**Next**: the bindings archive for `NativeUfsBlock`, modelled on
`scripts/build-virtio-mmio-bindings.py`, which reads this audit and resolves the driver's
unresolved `IOBlockStorageDevice`/`IOMedia` imports to the recorded original addresses. That is
what has been keeping `libShengUfs.a` from linking, and therefore
`configs/tb9707f_storage_defconfig` from building.
### IOMedia::metaClass, where the search stands

```
iomedia:  0000000000000000      (both extents scanned, no hit)
iomwhere: 0000000000000000
```

The self-check line confirms the reading method is right: the known IOBlockStorageDevice
metaclass's className pointer is non-zero and points at a name, and its class size reads 0x90.
So the layout (superClassLink 16, className 24, classSize 32) is correct and the metaclass objects
are reachable — the IOMedia object simply is not inside IOStorageFamily's `__DATA`
(`0xfffffff006add000 + 0x3b1`) or `__DATA_CONST` (`0xfffffff005cb3200 + 0x5c10`) in this image.

Next ideas, in order:

1. Scan the whole prelinked kext data window rather than one module's extents. The plan lists every
   module's extents, so a probe can walk them all; the earlier unbounded attempt faulted only
   because it read past a mapped extent, not because the idea is wrong.
2. Look for IOMedia the way the audit found IOBlockStorageDevice: locate `IOMedia`'s vtable through
   a method that the storage module calls, then read its metaclass getter.
3. Treat the symbol as optional: the UFS transport needs `__ZN7IOMedia9metaClassE` only for the
   calls that construct IOMedia children. The owner-root path needs `_native_verified_block_root_authorized`
   as well, which ShengUfs does not implement at all — so the storage configuration needs a decision
   about which transport provides the owner-root glue before the IOMedia symbol becomes the blocker.
## 2026-11-14 (cont.): no block transport links without the same bindings

Trying to reach a root device **without** the UFS transport, on the reasoning that the UFS
driver was the thing blocking:

1. **`md`**, XNU's memory disk: not in this kernel. There is no `md` source in the iOS XNU tree
   and no `md_*` symbol, so `rd=md0` has nothing to attach.
2. **RamBlock** (`CONFIG_XNU_NATIVE_RAM_BLOCK=y`): its gate is reachable — `NATIVE_AES` needs the
   prelinked provider (which the board now uses) and, with no AES audit record present, the AES
   bindings recipe falls back to the recorded `scripts/data/native-aes-original-bindings.S`. The
   kernel build then fails in the link for the same reason the UFS build did:

   ```text
   __ZN14NativeRamBlock11attachStoreEv in libRamBlock.a(NativeRamBlock.o)
   __ZN14NativeRamBlock4stopEP9IOService in libRamBlock.a(NativeRamBlock.o)
   ```

   `NativeRamBlock` is an `IOBlockStorageDevice` subclass too, so it needs exactly the bindings
   `NativeUfsBlock` needs — and the one symbol that cannot be resolved from the audit or the
   prelink report is `__ZN7IOMedia9metaClassE`.

So every block transport in this UniXNU revision — UFS, RamBlock, VirtioMmioBlock — lands on the
same original-ABI binding step, and the storage configuration stays gated on it.

### Where the IOMedia symbol has to come from

Facts established on the device and in the image:

| Attempt | Result |
| --- | --- |
| scan IOStorageFamily `__DATA` for className "IOMedia" | no hit |
| scan IOStorageFamily `__DATA` and `__DATA_CONST` | no hit |
| scan all 58 kext `__DATA`/`__DATA_CONST` extents (offsets from `meta`) | no hit |
| known metaclass self-check | className pointer non-zero, classSize 0x90 — the reading method is right |
| image scan for a pointer to the "IOMedia" cstring | none: the field is zero until the class is constructed |

The plan reports only four segment kinds per module (`__TEXT`, `__TEXT_EXEC`, `__DATA`,
`__DATA_CONST`), so the extents were all covered. What has not been tried is decoding
`IOMedia`'s metaclass getter out of the storage module's `__TEXT_EXEC` the way the audit decodes
`IOBlockStorageDevice`'s, which needs an anchor into `IOMedia`'s own vtable.

The board configuration is restored to the printing state (`CONFIG_XNU_NATIVE_AES=n`,
no RamBlock), and `porting.toml` still passes its 13-area check.
## 2026-11-14 (cont.): the UFS transport links, and its probe runs

**The storage transport is in the kernel.** Getting there closed the question that had blocked
every block driver in this revision.

### The IOMedia metaclass, found

The audit covers IOBlockStorageDevice, not IOMedia, and IOMedia::metaClass is exported by
neither image. Reading the storage module's `__TEXT_EXEC` for metaclass getters
(ADRP x0,#page; ADD x0,x0,#off; RET) and classifying each target by its *inheritance structure*
found it on hardware:

| target | structure | size |
| --- | --- | --- |
| `0xfffffff006add1d0` | superclass is IOService (tag 6) | `0x90` — IOBlockStorageDevice |
| `0xfffffff006add360` | superclass is IOService | `0xc0` — IOStorage |
| `0xfffffff006add1f8` | superclass's superclass is IOService (tag 5) | `0x158` — **IOMedia** |

Class-name comparison cannot identify them: the className field reads zero on the live object as
well as in the image, because it is written by the constructor. Inheritance is the signal that
survives.

`scripts/build-ufs-bindings.py <io-media-metaclass>` reads the audit for the block-storage
addresses, takes the IOMedia metaclass as a device measurement, binds all twelve unresolved
imports into `original-bindings.S`, and re-archives `build/sheng-ufs/libShengUfs.a`:

```text
PASS: libShengUfs.a bound with 12 original addresses (IOMedia meta 0xfffffff006add1f8)
```

### What the link then needed

```text
_verified_root_key, _verified_root_policies, _verified_root_policy_count, _vr_open,
_vr_verify_block, _vr_xnu_crypto   from NativeUfsBlock
```

The transport reads through the verified-block path, so the VerifiedRoot kit objects and the
policy bundle have to be linked even with `CONFIG_XNU_VERIFIED_ROOT_PROBE=n`.
`scripts/build-verified-root-bundle.py` now emits the bundle form the transport references, and
both archives travel in a single `CONFIG_XNU_EXTRA_LD_ARCHIVES` value — two separate keys in the
defconfig means the last one wins and the other archive leaves the link:

```text
CONFIG_XNU_EXTRA_LD_ARCHIVES="{tree}/build/boot-progress/libBootProgress.a {tree}/build/verified-root-xnu/libVerifiedRootProbe.a"
```

The kernel links with the UFS transport for the first time: `vm-artifacts/kernel-ufs2-20261114.macho`.

### The driver says nothing without a probe

NativeUfs.cpp is explicit — "no MMIO is touched unless a probe or an explicitly selected root
route is present" — so a plain boot prints nothing from the driver. With `native-ufs-probe=7`
(the two-SID stream survey) the driver runs, but the panel became unreadable: the OS patch
redirects both `PE_kputc` and `vcputc` to `boot_progress_putc`, so every character is drawn
twice and the text overlaps.

**Next**: make the console draw once — keep the `vcputc` redirect and drop the `PE_kputc` one, or
give the two paths separate cursors — then read what probe 7 reports about this board's UFS
controller and SID mappings.
