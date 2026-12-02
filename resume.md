# Resume here

Latest diagnostic iteration: see `bringup-kextbootstrap-20261115.md`. The kernel now boots past machine lockdown, PE_lockdown_iokit and vm_set_restrictions, and stops inside kperf_init_early at ml_wait_max_cpus because nothing on this board calls ml_set_max_cpus. Settling the CPU count (tb9707f-max-cpus.patch) has since fixed that: bsd_init now runs and reaches dlil_init, where kernel threads created after bsd_init are never scheduled; the scheduler tick counter stays 0 across a spin there, and a counter at the top of timer_intr also stays 0, so the timer interrupt is never delivered on this board. The cause is now known: the platform root the kernel sees is named J120AP (the firmware tree), not device-tree, so ArmDTPlatform never matches and no /arm-io, ArmCpu or GICv3 setup happens.

State on 2026-11-12. Everything below is on disk in the UTM VM and mirrored to the host
workspace; nothing is in memory only.

## Where everything is

| What | Host | VM |
| --- | --- | --- |
| Device repository | `UniXNU-tb9707f/` | `~/UniXNU-tb9707f` |
| Firmware fork | `uefi-tb9707f/` | `~/uefi-tb9707f` |
| UniXNU checkout | `unixnu-src/` | `~/UniXNU` |
| Resolved build tree | — | `~/UniXNU/out/tb9707f/ipados-17.7.11-21H461/tb9707f/tree` |
| Built images | `out/` | `~/UniXNU/out/` |
| Stock partition dumps | `device-backup/` | `~/stock/` |
| IPSW | `ipsw/` | `~/UniXNU/refer/` |
| Toolchain | — | `/opt/unixnu-linux` plus `/usr/bin/llvm-*` |
| Build logs | — | `~/logs/` |
| Reference device repo | — | `~/refer/UniXNU-sheng` |

SSH to the VM: `ssh -i /tmp/unixnu_vm_key moe@192.168.64.2` (password `12345678`). The key is
kept in the host workspace at `.ssh/vm_key`, so a host reboot only needs
`cp .ssh/vm_key /tmp/unixnu_vm_key && chmod 600 /tmp/unixnu_vm_key`.

The VM's own `.cache` is separate from the tree's: the tree's
`.cache/firmware` is a symlink to `~/UniXNU/.cache/firmware`, where
`target-volumes/044-76034-038.dmg` lives. `unixnu tree` keeps `build/` and `.cache/`, so
the symlink and the extracted member survive a tree rebuild.

## The two configurations

| Defconfig | What it is | State |
| --- | --- | --- |
| `configs/tb9707f_defconfig` | bring-up: DT platform, GIC, timer | builds and links; what the tablet has run |
| `configs/tb9707f_storage_defconfig` | UFS + owner-verified root + framebuffer text channel | stops at two qualification inputs, see below |

## What was proved in this session

1. **The owner-verified root input is buildable on Linux.** `scripts/build-verified-root-bundle.py`
   takes `044-76034-038.dmg` out of the IPSW, checks it against the size and digest the profile
   records (3303014400 bytes, 806400 blocks, `b4908cde…`), signs the block table with a
   3072-bit owner key and re-verifies every block through the kit's C parser. It then
   cross-builds `build/verified-root-xnu/libVerifiedRootProbe.a` (25862708 bytes), which is
   what the kernel's `XNU_VERIFIED_ROOT_PROBE` gate wants.
2. **The storage ABI audit runs to its last input.** `scripts/audit-storage-interface.py`
   compiles the public Darwin 23 `IOBlockStorageDevice` and confirms the 0x90 instance size,
   the 190-slot dispatch table and the 14 pure-virtual traps against the original kernelcache
   extents. `scripts/build-storage-candidate.py` supplies the candidate record it compares
   (`build/xnu-prelink/native-apfs-load-positive.{macho,json}`, 119 extents, 30 modules).
3. **Where storage stops.** The audit's final input is a live snapshot,
   `build/darwinboot-storage-native-metadata/gdb-stop.json`, captured with
   `scripts/qemu-entry/gdb-stop.py`. There is no `qemu-system-aarch64` in the VM and no
   sudo to install one.

## The next experiment, in order

1. **Capture the live storage metadata.** QEMU is now in the VM without root: the
   `qemu-system-arm` .deb is unpacked into `~/qemu` and four libraries it links
   (`libpmem`, `libslirp`, `liburing`, `libndctl`, plus `librdmacm1t64`/`libibverbs1`) into
   `~/qemu-libs`, so the emulator runs with

   ```sh
   export LD_LIBRARY_PATH=$HOME/qemu-libs/usr/lib/x86_64-linux-gnu
   ~/qemu/usr/bin/qemu-system-aarch64 --version   # QEMU emulator version 10.2.1
   ```

   The VM is x86_64, so the guest runs under TCG, which is slow but sufficient for a bounded
   breakpoint. Then:

   ```sh
   cd ~/UniXNU/out/tb9707f/ipados-17.7.11-21H461/tb9707f/tree
   python3 scripts/qemu-entry/make-dt.py --armvirt --armcpu --output build/qemu.adt
   python3 scripts/qemu-entry/gdb-stop.py --help      # stop point, registers, memory
   ```

   The native APFS scenario scripts are `scripts/qemu-entry/native-apfs-mount.inc` and
   `native-apfs-launchd.inc`; the report must land in
   `build/darwinboot-storage-native-metadata/gdb-stop.json`.
2. **Write the audit.** With the snapshot in place,
   `UNIXNU_SDKROOT=$PWD/.cache/fakeroot python3 scripts/audit-storage-interface.py` finishes and
   writes `build/storage-abi/interface-audit.json`.
3. **Bind the UFS transport.** `scripts/build-ufs-bindings.py` does not exist yet; model it on
   `scripts/build-virtio-mmio-bindings.py`, which reads the same audit, checks the concrete
   vtable slot by slot and emits `original-bindings.S` with `.set name, address` for every
   unresolved `IOBlockStorageDevice`/`IOMedia` import, then re-archives. Add it to
   `[kernel] archives` in `board.toml` before `component:ShengUfs`'s archive is linked.
   `_verified_root_policies`, `_verified_root_policy_count` and
   `_native_verified_block_root_authorized` come from the verified-root bundle and the
   storage policy archive, so the assembly step has to emit the `policies`/`policy_count`
   pair the ShengUfs fork references.
4. **Build the storage target.** `./unixnu defconfig tb9707f_storage_defconfig -D ../UniXNU-tb9707f`
   then `./unixnu build kernel`. The framebuffer text channel (`XNU_BOOT_PROGRESS`) arrives
   with this build, so the first boot that reaches it can be read on the panel.
5. **Then the image.** `./unixnu build package`, `./unixnu build firmware --uefi ../uefi-tb9707f`,
   `./unixnu build payload --unique-chip-id 0x1254d459 --trust-cache vm-artifacts/tb9707f.trustcache`,
   `./unixnu bootimg --uefi ../uefi-tb9707f --dtb <firmware.dtb>`.

## Latest artifacts (2026-11-12, after the crash and rebuild)

| File | Bytes | sha256 (first 16) |
| --- | --- | --- |
| `out/2026-11-12/tb9707f-boot-v2-20261112.img` | 96763904 | `86610d26920021c5` |
| `vm-artifacts/kernel-20261112.macho` | 51318784 | `34093aac5e3af5da` |
| `vm-artifacts/payload-20261112.img` | 94371840 | `5bd823fd6bc4dd23` |

The boot image is header v2 with the Mu-Silicium `9707f.dtb`; the stock dtb section
(`vm-artifacts/stock-dtb.bin`) is a concatenation of trees and `unixnu bootimg` refuses it
with "invalid compiled device tree". The prelink merged 30 components and 119 extents,
including `com.apple.iokit.IOStorageFamily` and `com.apple.filesystems.apfs`.

The host reboot truncated two objects and one `.cpo` in `build/xnu/ios-obj`; a build after a
crash must delete every zero-length file under that directory **and** restore the missing
`<object>.json` compile records, because the aggregate rules `sed` over them.

## Where the kernel stops (2026-11-12, measured)

The text channel links (`patches/xnu/tb9707f-boot-progress.patch` + `CONFIG_XNU_EXTRA_LD_ARCHIVES`),
but nothing paints: the kernel never reaches `video_console`. The entry probe answered it with
the stage-4 reset stub, one call site per boot, after the symbol names were fixed to the exact
`llvm-nm` spelling (`_arm_init`, `_PE_create_console`, `_serial_init`,
`_PE_consistent_debug_inherit` — the bare names are refused and the payload step does not fail,
so an unpatched kernel ships silently):

| reset after call #1 in `_arm_init` | device |
| --- | --- |
| `_PE_create_console` | no reset |
| `_serial_init` | no reset |
| `_PE_consistent_debug_inherit` | no reset |

Blue and magenta bands appear, so kernel entry with the MMU off and the pre-MMU point are real,
and then `arm_vm_init` never returns to `_arm_init`. An A/B image built from the kernel without
the text channel (`34093aac…`) paints the same two bands and stops in the same place, so the
text channel is not the cause, and a panic screen draws nothing, so it is not a rendered panic.

Next, in this order:

1. Check `(VM_MAX_KERNEL_ADDRESS - VM_MIN_KERNEL_ADDRESS) / 2` against the 11 GiB handoff and,
   if it is the gate, define `ARM_LARGE_MEMORY` from a board patch (the build passes
   `-UARM_LARGE_MEMORY`).
2. Bisect inside `arm_vm_init` with `entry_probe_reset_after` + `entry_probe_reset_in`, one
   call site per boot.
3. Keep `panic_screen` off while the stage-4 stub is in use: they share the zero padding.

The tablet is back on slot `a` (stock Android) with `boot_b` holding the last probe image.

## The kernel prints on the panel (2026-11-12, final state)

White text now reaches the splash window. The chain that got there:

1. `patches/xnu/tb9707f-boot-progress.patch` forces `XNU_BOOT_PROGRESS` on from
   `osfmk/kern/boot_progress.h`, and `CONFIG_XNU_EXTRA_LD_ARCHIVES` force-loads
   `build/boot-progress/libBootProgress.a`.
2. `package/BootProgress.c` guards `boot_progress_stage` and `glyph` on `bound`; without
   that, `arm_init`'s `boot_progress_stage("arm_vm_init returned")` took a data abort through a
   null framebuffer base right after the MMU came on.
3. `patches/xnu/tb9707f-early-bind.patch` binds the boot-args window right after
   `arm_vm_init` returns with `ml_io_map` (device-mapped, uncached). The physmap alias does not
   work: cacheable writes never reach the display.

The panel ends at `kprintf initialized`, which is the `kprintf` in `arm_init` immediately
before `PE_create_console()`. So the kernel runs `kernel_startup_initialize_upto(STARTUP_SUB_KPRINTF)`
and stops inside the video console initialization.

That was resolved: `PE_create_console()` first calls `check_for_panic_log()`, which under the
BCM2837 machine header maps `PLATFORM_PANIC_LOG_PADDR 0x3c0fc000` (a Pi address, below this
board's DRAM) and zeroes it, so the CPU took an external abort with no console to report it.
`CONFIG_XNU_DT_PANIC_REGION=y` takes the device-tree branch instead, the console initializes,
and the kernel now walks the whole `kernel_bootstrap_log` ladder.

That was resolved too. `CONFIG_XNU_CRYPTO_BOOTSTRAP="prelinked"` removes the source
corecrypto FIPS self-test that panicked with "FIPS Kernel POST Failed (-2074)" right after
`PE_init_iokit`. The kernel now walks the whole bootstrap phase list and the whole `bsd_init`
initializer sequence, and stops at `bsd_init: calling setconf` — inside `IOFindBSDRoot()`,
waiting for a block device to publish a BSD root. That is the boundary of a kernel with no
storage transport.

**The next milestone is storage**: `build/storage-abi/interface-audit.json` (which needs the
live metadata snapshot from the QEMU harness), then a bindings archive for `NativeUfsBlock`,
then `configs/tb9707f_storage_defconfig`. QEMU is already in the VM: `~/qemu/usr/bin/qemu-system-aarch64`
with `LD_LIBRARY_PATH=$HOME/qemu-libs/usr/lib/x86_64-linux-gnu`.

Current configuration: `kernel_args = ["-v"]`, no entry probe and no panic screen in the
payload. Working artifacts: `vm-artifacts/kernel-text-working-20261112.macho` and
`out/2026-11-12/tb9707f-boot-v2-devbind2-20261112.img` (the image that printed).

Three traps worth remembering, all of which cost boot cycles: the payload step keeps its exit
status when `patch-xnu-entry-probe.py` cannot resolve a symbol name; a failing
`./unixnu build kernel` followed by payload and boot-image steps ships the previous kernel; and a
kernel compile error can produce no `error:` line in the captured log at all.

## The QEMU harness, as far as it is prepared

The storage ABI audit needs a live snapshot the harness produces, and the harness pieces are now
in place except the boot itself:

```sh
export PATH=$HOME/qemu/usr/bin:$PATH
export LD_LIBRARY_PATH=$HOME/qemu-libs/usr/lib/x86_64-linux-gnu
qemu-system-aarch64 --version        # 10.2.1
# AAVMF code image, extracted from the qemu-efi-aarch64 .deb:
#   $HOME/qemu-efi/usr/share/qemu-efi-aarch64/QEMU_EFI.fd
#   $HOME/qemu-efi/usr/share/AAVMF/AAVMF_CODE.fd (+ vars)
```

`package/Scripts/qemu-run.py <esp> --firmware <QEMU_EFI.fd> --log <file>` boots an ESP under that
UEFI and drives the menu; `scripts/qemu-entry/gdb-stop.py <address> --esp <esp> --firmware <fd>
--kernel <kernel.macho> --read-memory ... --system-registers` is the stop-and-dump front end the
audit consumes. `make-dt.py --armvirt --armcpu ...` writes the QEMU device tree.

The freshly built EFI applications are at
`out/tb9707f/ipados-17.7.11-21H461/tb9707f/package/Build/Out/AARCH64-*/UniXNU.efi`
(and UniXNUDxe.efi, UniXNURamDiskDxe.efi, XnuTest.efi). What is still missing is an ESP that
boots **this kernel** under AAVMF: EFI/BOOT/BOOTAA64.EFI, the kernel image, a QEMU ADT and a
`unixnu.toml` entry, plus whatever loader path UniXNU uses for a kernel entry. That staging is
the remaining work before the audit can run.

## State at the end of 2026-11-14

The tree was left mid-repair. What happened and what to do first tomorrow:

1. A VM crash truncated files in `tree/build`; cleaning zero-length files is correct, but the
   follow-up "recreate the missing `<object>.json` records" step must not touch the whole tree —
   it created 2117 empty recipes, which then broke the archive steps. Those empty files are gone.
2. `./unixnu clean` + `defconfig` + `fetch` leaves the **corecrypto include tree incomplete**: the
   kernel build stops in `build/corecrypto-14.py` with
   `fatal error: 'corecrypto/ccrng.h' or 'corecrypto/cc_impl.h' file not found`. That script
   generates `build/corecrypto-2023/include`; the regeneration needs its input feed
   (`out/feeds/corecrypto-2023-*`) and its own header step, so inspect `build-corecrypto-14.py`
   before the next full build.
3. `scripts/build-verified-root-bundle.py` now builds its host library with `/usr/bin/cc`: `PATH`
   carries the iOS toolchain first, and that clang cannot see this system's libc headers.
4. The bundle script and the UFS bindings both read recorded compile recipes
   (`bd_init.o.json`, `IOPlatformExpert.cpo.json`). In a clean tree those do not exist until the
   kernel has compiled once, so a first build fails there and the retry loop's second attempt
   succeeds — that is expected, not damage.

Recommended restart:

```sh
cd ~/UniXNU
export PATH=/opt/unixnu-linux/bin:$PATH
./unixnu clean -D ../UniXNU-tb9707f
./unixnu defconfig tb9707f_defconfig -D ../UniXNU-tb9707f
./unixnu fetch -D ../UniXNU-tb9707f
./unixnu tree -D ../UniXNU-tb9707f
./unixnu build kernel -D ../UniXNU-tb9707f      # expect a first-pass failure, then rerun
```

## Continue here (2026-11-14 night)

A kernel build was left running in the VM (`~/logs/dev-single4.log`); it adds the
single-draw console patch. When it reports `KERNEL-OK`, the sequence to finish the UFS probe
reading is:

```sh
cd ~/UniXNU
export PATH=/opt/unixnu-linux/bin:$PATH
T=out/tb9707f/ipados-17.7.11-21H461/tb9707f/tree
rm -f $T/build/xnu-prelink/native-apfs-load-positive.*
python3 $T/scripts/build-storage-candidate.py out/tb9707f/ipados-17.7.11-21H461/tb9707f/kernel
python3 $T/scripts/build-ufs-bindings.py 0xfffffff006add1f8     # in $T
./unixnu build payload -D ../UniXNU-tb9707f --unique-chip-id 0x1254d459 --trust-cache build/tb9707f.trustcache
./unixnu bootimg -D ../UniXNU-tb9707f --uefi ../uefi-tb9707f --dtb ../uefi-tb9707f/Resources/DTBs/9707f.dtb
```

Then flash `boot_b`, `--set-active=b`, reboot, and read the `NativeUfs` probe-7 lines from the
panel. The kernel command line already carries `-v keepsyms=1 native-ufs-probe=7`.

Two things to remember about this configuration:

- The UFS window needs `CONFIG_XNU_NATIVE_UFS=y` **and** the bindings recipe in `[kernel] archives`
  (`build-ufs-bindings.py 0xfffffff006add1f8`); the IOMedia metaclass address is a device
  measurement and is stable across rebuilds like the block-storage one.
- `CONFIG_XNU_EXTRA_LD_ARCHIVES` must hold **both** archives in one value
  (`.../libBootProgress.a .../libVerifiedRootProbe.a`); two separate keys make the last one win
  and the other archive drops out of the link.

If the panel is still unreadable after the single-draw patch, the next suspect is `_cnputc` in
`serial_console.c`, which the OS patch also redirects.

## Getting the tablet back

`boot_a` and Android are untouched, so `fastboot --set-active=a` always returns the unit.
If it is latched into recovery the slot round trip clears it:

```sh
fastboot --set-active=b && fastboot --set-active=a && fastboot reboot
```

`fastboot boot` does not exist on this bootloader; a slot must be flashed. A stuck image is
cleared with a power cycle plus Vol-down.

## Gotchas that cost time already

| Symptom | Cause |
| --- | --- |
| `FAILED (remote: 'unknown command')` on `fastboot boot` | no boot-from-RAM; flash a slot |
| every normal boot goes to recovery | a failed boot latched the recovery route; re-select a slot |
| `clang: error: unsupported option '-fptrauth-…'` in the firmware step | XNU's `CommandLineTools/usr/bin` on `PATH`; EDK II needs `PATH=/opt/unixnu-linux/bin:$PATH` only |
| `No address associated with hostname` for `api.github.com` | pinned to `1.1.1.1` in `/etc/systemd/resolved.conf.d/` |
| `NativeVirtioBlock currently requires the qualified NativeAES/…` | `CONFIG_XNU_NATIVE_AES=1` needs `CONFIG_XNU_CRYPTO_BOOTSTRAP="prelinked"` |
| `The owner crypto probe requires the qualified original prelinked crypto provider` | same switch |
| `test -f "$VERIFIED_ROOT_ARCHIVE" failed` | `scripts/build-verified-root-bundle.py` has not run, or its policy inputs are missing |
| `gdb-stop.json` FileNotFoundError from the storage audit | the live snapshot step above |
| `multiple candidates for header` / `unsafe pointer arithmetic` in the probe object | two clang diagnoses; the bundle recipe turns both off for that object |
| `missing field 'kmg_type_hash' initializer` from the storage audit | clang is newer than the audit's `-Wno-` list; add `-Wno-missing-designated-field-initializers` |