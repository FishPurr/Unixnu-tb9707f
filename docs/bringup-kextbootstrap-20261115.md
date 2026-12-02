# Kext bootstrap diagnostic iteration — 2026-11-15

## Hardware evidence (previous images)

- `tb9707f-boot-startuptrace2-20261115.img`: user transcribed `16 0xfffffff0092915b8(0)`. VM llvm-nm resolved the address to `_lockdown_mode_init` at offset zero in that build. This identifies a displayed entry, not proof that it stalled.
- `tb9707f-boot-posttable-20261115.img`: user selected none of the post-table markers. No exact stall location established.
- No evidence establishes stale framebuffer text as the cause of earlier observations. Full-window clear is an experiment, not a validated fix.

## Current source and build

- Console source was replaced from the older host copy during the previous turn; it now clears the whole reported window, draws a white 240x24 block and starts text at y=24. It no longer carries the VM RGB/witness layout.
- `tb9707f-startup-markers.patch` marks return from kext bootstrap cleanup, return from machine lockdown and IOKit matching boundaries. It no longer includes per-entry startup or lockdown_mode markers.
- `tb9707f-kextbootstrap-markers.patch` marks completion of the initial OSKextLog, KLD cleanup and prelink symtab cleanup. The entered marker is AFTER OSKextLog, not at function entry.
- First attempt failed: OSKext.cpp reported undeclared `boot_progress_active` at all three new checks. No image from that failed attempt was flashed.
- Removed the three checks, retaining direct printf calls. Reversed the old applied patch in xnu-work, then verified the replacement with git apply --check (success). Corrected build restarted through /home/moe/run-prep-build.sh.
- Still a no-ShengUfs control with native UFS configuration enabled; not complete UFS isolation.

## Corrected build and hardware result

- Corrected build completed KERNEL OK / PAYLOAD OK / BOOTIMG OK / DONE.
- Saved `out/2026-11-15/tb9707f-boot-kextmarkers-20261115.img`, kernel .macho, kernel .json and build log on host. Boot SHA256: `4292e4036b11cf53c3f5aa88b82a1fe08f318a54a45bf71f56b85dfa4c409ad7`.
- fastboot HA1NYKKB: boot_b write OKAY, set-active=b OKAY, reboot OKAY. Android slot a not written.
- User transcribed: `mac_policy_initmach wnguard_policy_init dtrace_early_init trust_cache_init OSKextRemoveKextBootstrap machine_lockdown kernel_do_post - done PE_lockdown_iokit`. No new printf marker reported.
- Source inspection: kernel_bootstrap_log directly calls boot_progress_stage at startup.c:225. Thus existing stage labels do not depend on the printf path used by the new markers. Missing printf output is not evidence that cleanup failed. Next use direct boot_progress_stage markers around/inside PE_lockdown_iokit with the proper header declaration.

## Startup frontier found inside kperf

Four boot_b iterations with direct-framebuffer stage markers moved the frontier past what
earlier images reported as a stall:

1. `tb9707f-boot-stagemarkers-20261115.img` (SHA256 92f2403b...): all post-table markers
   appeared, including `PE_lockdown_iokit returned` and `lockdown matching returned`. The
   earlier "stops at PE_lockdown_iokit" reading came from printf-based markers that never
   reached the panel; it was not a hang there.
2. `tb9707f-boot-bsdmarkers-20261115.img` (45d1f3c2...): `vm restrictions set` appeared,
   `bsd_init` did not.
3. `tb9707f-boot-kperfmarkers-20261115.img` (5d77a98d...): `kperf entered` appeared,
   `kperf done` did not.
4. `tb9707f-boot-maxcpusmarkers-20261115.img` (8a338fd1...): `ml_wait_max_cpus` appeared,
   `max cpus settled` did not.

`kperf_init_early()` (osfmk/kperf/kperf.c:77) begins with `ml_wait_max_cpus()`, which sleeps
until `max_cpus_initialized == MAX_CPUS_SET`
(osfmk/arm/machine_routines_common.c:1286). In this tree the only callers of
`ml_set_max_cpus()` are `iokit/Kernel/IOCPU.cpp:586` and
`iokit/Kernel/arm/AppleARMSMP.cpp:170`. AppleARMSMP needs Apple's SMC/DT topology, and IOCPU
publishes from interrupt sources; neither runs on a non-Apple SM8250 device tree, so nothing
ever sets the flag and the boot sleeps forever.

The shared SoC support's SMP work (`native-smp-secondary.patch`,
`native-smp-type-clusters.patch`) raises `MAX_CPUS` to 8 and changes MPIDR decoding, but no
tier of it publishes the CPU count to osfmk.

Next: make the SM8250 platform settle the count. Either have the platform's CPU start path
call `ml_set_max_cpus()` once enumeration finishes, or provide the interrupt-source/CPU
publisher IOCPU expects. That is also the honest prerequisite for describing this board as
multi-core: today nothing on the kernel side knows how many CPUs exist.

## Build iteration speed

Each diagnostic patch change used to delete and re-clone `.cache/xnu-work`
(`scripts/unixnu/patches.py`), which re-downloaded 26 Apple headers and rebuilt ~691 of 888
objects. Two fixes are now in place and verified in the log:

- `scripts/unixnu/patches.py` reuses the work tree when only the patch set changed: it resets
  tracked files, removes files that patches introduce, and replays the series. The log shows
  `kernel: reapply patches to XNU` instead of `kernel: prepare XNU`.
- `scripts/prepare-xnu-source.py` caches each header blob under
  `.cache/sources/xnu-blobs/` and retries three times, so a re-clone needs no network.

## CPU count fixed: the boot reaches bsd_init

`tb9707f-max-cpus.patch` calls `ml_set_max_cpus(machine_info.max_cpus)` once
`PE_lockdown_iokit()` returns, with the reason recorded in the patch: nothing on a non-Apple
platform reports CPUs to the kernel. On boot_b HA1NYKKB the panel then showed, in order,
`ml_wait_max_cpus`, `max cpus settled`, `kperf done`, `bsd_init`. The image is
`out/2026-11-15/tb9707f-boot-maxcpusfix-20261115.img`, SHA256 12c9d82676f9bb47009e7240b2eed05b49340f65c49c51fe8aef902ee383b6a7.

`bsd_init` then walks the existing stage prints: enter, dev_kmem_init, kauth_init,
process_name, ... vfsinit, mbinit, audit_init, ... dlil_init.

## New frontier: kernel threads created after bsd_init never run

`tb9707f-net-markers.patch` marks `dlil_init`. Boot
`out/2026-11-15/tb9707f-boot-dlilmarkers-20261115.img` (6a39216b7ad229ba53214e44c1621c43c6a79aca37ccfc960ad922ae5bb43979)
showed `calling dlil_init`, `dlil input thread created` and `dlil waiting for threads`, but
neither `dlil input thread ran` nor `dlil detacher thread ran`.

`dlil_init` (bsd/net/dlil.c) creates its input thread with `dlil_create_input_thread` and the
detacher with `kernel_thread_start`, then sleeps on `dlil_pending_thread_cnt` until each has
been scheduled once; each thread decrements the count from its own body. A missing
thread-entry marker therefore says the created threads are never scheduled, not that
networking code failed. The next step is to instrument scheduling itself (thread start path and
processor counts) rather than any further BSD subsystem.

## Scheduler tick does not advance during the dlil wait

`out/2026-11-15/tb9707f-boot-tickprobe-20261115.img`
(c4b98df82b474ad37a3ed19f87633dfe2aa2d644f10c8d8c3bbaa269654c0690) prints four values from
`dlil_init` across a bounded spin: `tb0`/`tb1` from `mach_absolute_time()` and `st0`/`st1`
from the `sched_tick` counter.

- The timebase advances. That only shows the architected counter is running: `mach_absolute_time`
  reads a free-running register and does not prove an interrupt arrived.
- `st0` and `st1` are both 0. `sched_tick` is advanced only by the scheduler maintenance path
  driven from the timer interrupt (osfmk/kern/sched_prim.c:6914), so during that interval the
  scheduler was not being serviced.

That is consistent with the missing `dlil input thread ran`/`dlil detacher thread ran` markers:
created kernel threads never reach their bodies. It does not by itself separate "the timer
interrupt is not delivered" from "it is delivered but the scheduler maintenance path is skipped";
instrumenting `timer_intr` (osfmk/arm/arm_timer.c:67) with a one-shot counter is the next probe.

Interaction to keep in mind: `tb9707f-max-cpus.patch` makes the kernel believe the topology's
eight CPUs exist while only one is started. That is what unblocked `ml_wait_max_cpus`, but any
per-CPU structure or scheduler state sized from `machine_info.max_cpus` while only one processor
runs is a candidate explanation and has not been ruled out.

## The timer interrupt is never delivered

`tb9707f-timer-probe.patch` increments `tb9707f_timer_intrs` at the top of `timer_intr`
(osfmk/arm/arm_timer.c:67), and the dlil probe prints it as `ti0`/`ti1` across the bounded spin.
On `out/2026-11-15/tb9707f-boot-isrprobe-20261115.img`
(9887dc9f5b8b1ddb88dc856cbfe8cd00d02981fba40e3a663c12003f0088bd31) both reads are 0.

So the earlier `st0`/`st1` result was not "interrupt delivered but maintenance skipped": the
timer ISR never runs at all. That accounts for the created kernel threads never being scheduled,
and it is a platform wiring gap rather than a scheduler or networking defect.

The tree has no GIC driver in osfmk/pexpert beyond `pe_fiq.c`; on Apple hardware the interrupt
controller and timer routing are driven by kexts (AppleARMGIC and friends), which is the same class
of gap as the missing CPU publisher fixed by `tb9707f-max-cpus.patch`. Wiring the generic timer
interrupt on this board is the next substantive task.

## Recovery note: the VM reboot corrupted build state

A VM reboot during a build left 124 zero-byte compile records under
`tree/build/xnu/ios-obj`, which made the ArmDTPlatform archive step fail with a JSONDecodeError,
and left `.cache/xnu-work` with patches partially applied (`duplicate member 'reserved10'`).
Removing the zero-byte records and their objects, then deleting `.cache/xnu-work` so the driver
re-clones and re-applies the series, restored a working build; the header blob cache meant no
network access was needed.

## XNU is given the firmware device tree, not the generated ADT

A probe in `StartIOKitMatching()` packs the first eight bytes of `gRootNub->getName()`
little-endian and reports the total length. Boot
`out/2026-11-15/tb9707f-boot-rootbytes-20261115.img`
(104d311fd9d3a9fd8f117bfae1c8124275fbb2b1270186654511669a73043a63) reports
`rootname = 000050413032314a` and `rootlen = 6`: the root node is named **J120AP**, the
Mu-Silicium firmware DTB codename, not `device-tree`.

Consequences, all consistent with the probes that came before:

- `ArmDTPlatform` matches only a platform root named `device-tree` (its own source states it),
  so it never configures, and `armdt_platform_configured`, `armdt_platform_cpu_count` and
  `armdt_platform_device_count` all stay 0.
- Without that platform expert there is no `/arm-io`, so `ArmCpu` never matches (its probe
  wants `device_type = "cpu"` nodes and it maps `/arm-io/intc`), `armcpu_gic_ready` stays 0,
  nothing programs GICv3, and `timer_intr` is never entered - the measured `ti0 == ti1 == 0`.
- The chain from GIC to scheduler tick to the starved `dlil` worker threads follows from there.

`scripts/unixnu/devicetree.py` already builds the Apple-format tree with root `device-tree`,
`cpus`, `arm-io` (from `unixnu,adt-name` exports), `defaults` and `options`, and the payload
records an `adt_sha256`, so the gap is the path that hands that ADT to XNU rather than the
firmware tree.

## j716f reference comparison

The same-brand, same-SoC port `UniXNU-j716f` is the reference here. Its payload step uses a
dedicated `scripts/make-j716f-adt.py`, and that tool builds its root as `node('device-tree', ...)`
(make-j716f-adt.py:98). Our schema-2 generator in `scripts/unixnu/devicetree.py` also ends with
`return node('device-tree', root_properties, children)`, so the generator side is not the
difference. j716f also differs in boot arguments (`cpus=1`, `serial=0`) and in supplying
`dram_base`/`dram_size`/`psci_method`/`root_match_volume_uuid` to its ADT tool.

DarwinBoot reads `<kernel path>.adt` from the payload volume and passes it in
`Args->DeviceTree` (drivers/DarwinBoot/DarwinBootPkg/Driver/DarwinBoot.c:751), validating it with
`AdtNode` first, so the hand-off path exists and rejects malformed trees rather than silently
substituting the firmware one.

## Open item: which tree XNU really receives

A probe that read `PE_state.deviceTreeHead` as a raw FDT header reported `dtmagic = 6` and
`dtsize = 0x7000000`, which is not an FDT header (expected `d00dfeed`). That makes the raw
pointer interpretation wrong on this kernel - most likely the field I read is not the tree base,
or the structure is not laid out as assumed - so the question "does XNU get the ADT or the
firmware tree" is answered only to the extent that `gRootNub->getName()` is `J120AP`
(rootname 000050413032314a, rootlen 6).

The next probe should use the kernel's own accessor (`SecureDT` / `DTGetProperty`) rather than
raw pointer arithmetic, and should report the root node's `compatible` or `model` so the answer
cannot be confused with a name taken from elsewhere.

## The ADT reaches the kernel after all

Two probes settle the earlier confusion:

- `SecureDTLookupEntry` finds `/arm-io`, `/defaults`, `/options` and `/chosen` in the tree the
  kernel is using, so the kernel is **not** running on the firmware tree
  (`tb9707f-boot-dtlookup-20261115.img`, b8a8a5081502103b651d098da0eff77806dfa53f7d812dcd1b028b7691997298).
- The root node's `name` property decodes to `device-t` with length 12, i.e. `device-tree`
  (`tb9707f-boot-dtrootname-20261115.img`, a3ff94eedad4d1c2304394c504fef6064b1cc3b0548b7529144586da5d11e7f2).

So DarwinBoot and the generated ADT are fine. The raw `PE_state.deviceTreeHead` reading in the
previous iteration was the faulty measurement, not the hand-off.

## What still fails: the platform expert is never probed

- `armdt_platform_configured` stays 0, and stage markers compiled into
  `ArmDTPlatform::configure` never print at all
  (`tb9707f-boot-armdtstages-20261115.img`, 3f6bcac3440f04faf7ce53b9e6411a812a0c913fa9100b36eafd60bad35ba359).
  configure() has entry, structure, NVRAM, base-configure and nub markers; none appeared, so the
  driver is never matched, not failing late.
- `gRootNub->getName()` is `J120AP` while the device-tree root is `device-tree`. The kernel
  personality requires `IONameMatch = 'device-tree'` for ArmDTPlatform, so the platform root
  service is named from somewhere other than the ADT root node and the match fails.

Next: find what sets the platform root service name to `J120AP` (boot arguments, machine name or
an IODeviceTree root built from a second tree) and make it agree with the ADT root, or relax the
personality. A patch that relaxes the personality must be generated against the fully patched tree,
because the ArmCpu/ArmDTPlatform entries are themselves added by an earlier patch in the series and
are absent from the pristine source.

## Current frontier: two device trees in the kernel

Measured on `out/2026-11-15/tb9707f-boot-iokdt-20261115.img`
(e13cd984945aa4d8e5eea9f3902c02e0249ff2994aad9c7c0eaf22d5593e3e68):

- `SecureDT` answers `/arm-io`, `/defaults`, `/options`, `/chosen` and reports the root
  `name` property as `device-tree` (12 bytes with NUL).
- `InitIOKit(dtTop)` was handed `0xfffffff009b89000` and the root service ends up named
  `J120AP` (`iokroot = 000050413032314a`).

So the kernel holds a tree whose root is `device-tree` and platform-shaped, while the IOKit root
service built from `InitIOKit`'s pointer is named `J120AP`. The ArmDTPlatform personality
requires `IONameMatch = 'device-tree'`, so it never probes and its configure() stage markers never
print. The firmware DTB (`uefi-tb9707f/Resources/DTBs/9707f.dtb`) contains neither `J120AP` nor
`arm-io`, so the name does not come from that file.

Next probe (in flight): print `PE_state.deviceTreeHead` next to the captured `iokdt`, plus the DT
root `name` and `model` captured at InitIOKit time. If the two pointers match, the name is set
somewhere other than the tree and the fix is in IOKit/PE; if they differ, the kernel is booting on
two trees and IOKit must be pointed at the ADT.

## Engineering notes: durability and iteration cost

- Helper scripts live in `/home/moe/dsh/` (`build.sh` runs kernel, payload and bootimg), not in
  `/tmp`: two VM reboots destroyed `/tmp` state. SSH uses the workspace key
  `UniXNU/.ssh/vm_key` and `.ssh/known_hosts_vm`.
- A VM reboot mid-build leaves zero-byte compile records and a partially patched `.cache/xnu-work`;
  deleting the zero-byte records plus `.cache/xnu-work` restores a working build, and the header
  blob cache means no network is needed.

## Next

Require KERNEL OK, PAYLOAD OK and BOOTIMG OK before copying. Preserve kernel.macho, kernel.json, source patches, build logs and SHA256 alongside the boot image. Flash boot_b only, set active b, reboot; do not touch Android slot a. Collect actual marker observations through ask_user_question.
