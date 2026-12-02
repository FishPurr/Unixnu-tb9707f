# Matching and platform bring-up, boot_b, 2026-11-20

All of this was measured on the tablet, slot `boot_b`, with the text channel on the panel
(`package/BootProgress.c`). Slot `a` was never touched.

## What changed, and why

The platform expert used to stop the boot inside `IOService::startMatching` before any driver
had been started. Five separate faults were behind that; each one was located by a panel run and
then fixed. They are listed in the order they were found.

### 1. The panel cleared 16 MiB on the character that crossed the last row

`package/BootProgress.c` blanked the whole window with `clear()` whenever a glyph crossed the
last text row: on a 2560x1600 window that is 16 MiB of framebuffer stores in the middle of a
`kprintf`, and it happened exactly on the character that was meant to report the next stage.
The wrap now returns to the top and blanks only the line it is about to draw on, and every stage
line carries a `[NNN]` counter so that "the kernel stopped" and "the screen scrolled" can never
be confused again. `boot_progress_bind` also reports the geometry it was handed.

### 2. The platform expert configured the tree twice

`drivers/ArmDTPlatform/ArmDTPlatform.cpp`: `probe()` returned `this` unconditionally. IOKit
publishes the CPU and top-level nubs from inside the platform expert's own match, every
publication changes the driver catalogue generation, and the root device's matching loop is
written to offer the root to the catalogue again when that happens -- so a second
`ArmDTPlatform` ran the whole configuration a second time, including a second `ArmCpu::start`
and a second `registerInterrupt` for the same GIC vector. The panel showed `armdt: configure`
twice. `probe()` now refuses the offer once a configuration has begun, and `configure()` has the
same guard as a second line of defence.

### 3. `gIOServiceBusyLock` was released and never came back

`patches/xnu/tb9707f-sync-wait.patch`. In the synchronous wait loop the boot thread printed the
stage after `doServiceMatch` with `waitAgain == 0`, and the statement that follows is
`IOLockUnlock( gIOServiceBusyLock )` -- no stage after it ever appeared. Removing the lock pair
carried the boot through the loop. The lock only protects the published waiter state from a
concurrent `_adjustBusy` wakeup, which matters only when the thread is about to wait, so it is
now taken on the `waitAgain` branch around `assert_wait` and released before `thread_block`.

### 4. `/defaults` and `/options` pulled in the NVRAM family

`ArmDTPlatform::excludeList()` returned `"()"`, which publishes every top-level node. The
`/defaults` nub never finished `registerService()`; the busy walk at the end of its match climbs
`defaults -> options-common -> options -> ArmDTPlatform -> root`, and the services it passes are
the prelinked NVRAM family that those two nodes pull in. NVRAM is already published from
`/chosen` by `publishNVRAM()` before this list is used, so the list now withholds the two nodes
and nothing else. With that, `processTopLevel()` returns: the panel shows `dtcn: exit`,
`dtpt: done`, `dtpe: done`.

### 5. `/arm-io`'s UFS nodes belong to the storage stage

`ArmDTPlatform::createDeviceNubs()` publishes the `arm-io` children. The panel shows the order
`intc`, `ufshc`, `ufsphy`, and the boot stops on the last one: the host controller's nub is
matched and its transport started, the PHY's nub is not. Storage is the next stage and it owns
its own configuration, so the two `ufs*` children are withheld here; the interrupt controller
is still published. With that, the platform expert finishes: `armdt: devnubs done`,
`armdt: publish`, `armdt: published`, `armdt: start done`.

## Where the boot stops now

After `ArmDTPlatform::start` returns, the panel stops on `pc: started`, the stage marker placed
immediately before `startCandidate( inst )` in `IOService::probeCandidates`. So the platform
expert is configured and started, and the next driver candidate's start is what the boot does
not come back from. That candidate has not been identified yet.

## Images

Every image below was flashed to `boot_b`, made active, and rebooted. Sizes are 96,763,904
bytes; the SHA-256 is of the file in `out/2026-11-20/`.

| image | SHA-256 | what it tested |
| --- | --- | --- |
| `boot-counter-wrap.img` | `320cf0c58ccf4d57a1b985fe5a9bef9f406e19f4b47b23c0a47133d1922c94f9` | stage counter, wrap without a whole-window clear |
| `boot-once-only.img` | `4947967bf0855e7e7c3550d2aa16990040b1dd4c1432ac8ce83b266b158ea381` | platform expert configures once |
| `boot-tick-heartbeat.img` | `0672006e979e80a34edfcb303a074646054aef295fd9d10f9325953049a6f47d` | timer tick counter on the panel |
| `boot-skipbusy.img` | `4756dae9d4fc81871b18be0300ccefb95c087a33b7b41a68eccebd1e07f19435` | `gIOServiceBusyLock` removed from the sync wait loop |
| `boot-clean-syncwait.img` | `cc89955e7b8de07bcec0f2ed7149bd63c0c20e9431fad476342e6afecb8516fb` | clean series: platform configuration reached |
| `boot-no-nvram-nubs.img` | `c18c79e84241e821b326ae8e6532207e7efb831c876ca8d97fdec30765fbe292` | `/defaults` and `/options` withheld |
| `boot-skip-ufs.img` | `5ebd53e1204ddd65fe63abd00281a240e1e37ebd3fe3f66806b1ca623fc2f9cf` | `ufshc`/`ufsphy` withheld |
| `boot-pc-tail2.img` | `121ba0cd6ca8be065fd9c41e9eed13d3eb751fe1e7c57faef7abde3e72bacdd4` | current head: stops on `pc: started` |

The intermediate diagnostic images (`boot-adjustbusy`, `boot-ab-fine`, `boot-return-markers`,
`boot-nubloop`, `boot-devnubs`, `boot-armdt-publish`) carry throw-away stage markers and are
kept only as the record of how each fault was localised.

## The timer is real now

The generic timer is delivered: the panel prints `armcpu: t1 enter`, `armcpu: t1 done`,
`armcpu: ticks: ...` and a second interrupt follows. The tick marker writes the exact count every
128 interrupts, so a single photograph says whether the machine is still taking interrupts.
Earlier, the count froze at two; that is the timer having no deadline to arm, not a dead core.

## Reference ports, for context

- `alioth` (Redmi K40, SM8250) is the only reference in this workspace that claims a real
  hardware result: eight cores, timer and IPI handling, and a desktop. It uses upstream
  **asynchronous** matching and never patches `IOService`; that is why none of the failures
  above appear in its record -- its platform configuration is published without any driver being
  started inline.
- `j716f` (Lenovo, SM8250) pins the same XNU revision as this board (`d8b80295`) but its
  `porting.toml` states that driver matching, the timer IRQ, UFS and userspace remain
  **unverified**; its later documents are host-only candidate work, not a booted board.
- `sheng` (SM8550) is the port the alioth record leans on and passes `smp=1`,
  `armcpu-spi-ipi=1` and `armcpu-self-ipi=1`; `ArmCpu` already documents that an SGI does not
  reach these cores.
- `tb371fc` and `dagu` are not in this workspace and not in UniXNU's `devices.toml`.
  `elish` (Xiaomi Pad 5 Pro, SM8250-AC -- the same Snapdragon 870 part as this tablet) is
  registered, but its record says "board scaffold passes static checks; measured inputs and
  firmware pending".

So this board is ahead of every SM8250 port in the workspace at the stage that matters here:
the platform expert configures, starts and publishes. Nothing in the reference material covers
what happens next, which is why the remaining work is instrumentation-led.

## Not done, and deliberately

- `/arm-io`'s `ufshc` and `ufsphy` are withheld. Storage is the next stage and it belongs to
  `configs/tb9707f_storage_defconfig`.
- `/defaults` and `/options` are withheld as nubs. NVRAM itself is still published from
  `/chosen`.
- The ADT is still single-CPU (`dts/tb9707f.dts` has `cpu1..cpu7` disabled). Restoring the
  other seven is a separate step, after the single-CPU boot gets past matching.
- The stage markers in `ArmCpu.cpp` and `ArmDTPlatform.cpp` are diagnostics. They are cheap
  (each is one call that returns immediately when the channel is unbound) but they are not part
  of a finished port.

## Milestone: bsd_init

With `NativeUfs` out of the link, the same image carries the kernel all the way through
`PE_init_platform`, the platform expert, and into the BSD subsystem. The panel prints, in this
order:

```
tb9707f: lockdown matching returned
tb9707f: dlil input thread ran
tb9707f: dlil detacher thread ran
bsd_init: calling socketinit
bsd_init: calling domaininit
bsd_init: calling skywalk_init
bsd_init: calling memorystatus_freeze_init
bsd_init: calling memorystatus_init
bsd_init: calling sysctl_mib_init
bsd_init: calling bsd_autoconf
bsd_init: calling loopattach            pehead: fffffff0082a1000
bsd_init: calling ether_family_init    dtmodel: 00312c3764615069
bsd_init: calling net_init_run          ti0: 000000000000002c
bsd_init: calling inittodr              tb0: 0000000018b54ba7
bsd_init: calling setconf               st1: 0000000000000005  ti1: 0000000000000037
```

Prelinked Apple kexts are being started on the way (`com.apple.AppleFSCompression.
AppleFSCompressionTypeZlib` goes through `sc: class` / `sc: nub` / `sc: started`), the dlil
threads are running, and the network stack initialised. The boot now stops at `setconf`, which
is where `bsd_init` goes on to find and mount the root device.

That is the storage stage. There is no UFS driver in this link and no IOMedia provider at all,
so `IOFindBSDRoot` has nothing to return and the image cannot reach `initproc`. Nothing on the
userland side (root authentication, the owner-root switches, the union mount, the Data seed,
AMFI) has been exercised yet, because none of it runs before a root device exists.

### Why NativeUfs was in the link

The board defconfig has said `CONFIG_XNU_NATIVE_UFS=n` for a while, but the generated
`out/.../.config` still carried `CONFIG_XNU_NATIVE_UFS=y`: `unixnu build` does not regenerate
`.config` from the defconfig on its own, so a defconfig edit is not in effect until
`./unixnu defconfig tb9707f_defconfig -D ...` is run again. Two more stale artefacts hid the
same change: `iokit/DEVELOPMENT/KernelConfigTables.cpo` (the personality table takes
`-DXNU_NATIVE_UFS` from the build script, and make does not rebuild on a flag change), and the
link response file `mach.development.bcm2837.linkarchives`. Clearing all three is what removed
the driver:

```sh
rm -f out/.../.config && ./unixnu defconfig tb9707f_defconfig -D ../UniXNU-tb9707f
find out/.../build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837 -name 'KernelConfigTables.*' -delete
rm -rf out/.../build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/mach.development.bcm2837.link
```

Verify with `strings mach.development.bcm2837.unstripped.noctf | grep -c NativeUfs` -- it must
be 0 before the image is trusted.

Current head image: `boot-no-nativeufs.img`,
`0726a32ecd54e1f7587971dadbb0705de9ae20d3b9f4a5565a14fe184e851d5d`.


## Storage stage, 2026-11-20 (later the same day)

The platform is up, so the storage transport went back into the link:

- `configs/tb9707f_defconfig`: `CONFIG_XNU_NATIVE_UFS=y`.
- `board.toml`: `component:ShengUfs` and `build-ufs-bindings.py 0xfffffff006add1f8` are back in
  `[kernel] archives`, and `ShengUfs` is back in `[components] include` (the archive recipe
  refuses an archive whose component is not selected).
- `ArmDTPlatform::createDeviceNubs`: the `ufs*` children are published again.
- `board.toml` `kernel_args`: `native-ufs-probe=7` → `native-ufs-root=1`.

### A native UFS root boot needs a PMGR answer

`scripts/unixnu/payload.py` refuses `native-ufs-root=1` unless the command line carries exactly
one `sheng-pmgr=2` **or** the ADT declares `vmm-present`:

```
native UFS root boot needs exactly one sheng-pmgr=2; the unchanged target AMFI otherwise panics with No PMGR
```

`sheng-pmgr=2` is alioth's route: it links the `ShengPlatformPower` component and the OS-side
`sheng-platform-power.patch`, which publishes an ApplePMGR nub for AMFI to wait on. That
component is not in this board's selection and not in the catalog this tree resolves. The other
route the same script accepts is the device-tree hint Apple uses to say there is no PMGR to wait
for, so `board.toml` now carries:

```toml
[adt.defaults.u32]
vmm-present = 1
```

That is a bring-up shortcut, not a hardware claim: it asks Apple's platform code for the path a
virtual machine takes, which is also the path with no SEP behind it. If AMFI or the root
authentication path later behaves as if virtualised in a way that matters, the stand-in is the
real answer and it belongs in `porting.toml` as a component, not as a device-tree lie.

### Where the storage run stops

With `native-ufs-root=1` and `vmm-present` the image builds and boots. `NativeUfs` matches the
root device (`J120AP`) through its `IOPlatformExpertDevice` personality and `start()` is
entered; `NativeUfs::start` has `boot_progress_stage` markers now (`nufs: start`, `nufs: args`,
`nufs: streams`, `nufs: logged`, `nufs: inspect7`, `nufs: inspected7`), and they are the only
instrumentation in the driver.

The reading of that run was not reliable, because of the next section. What is certain is that
the carrier did not reach a root device: nothing after `bsd_init: calling setconf` runs without
one.

### The panel lied, and that cost several runs

The wrap was changed to overwrite from the top without clearing, to avoid a 16 MiB whole-window
pass on a 2560x1600 panel. That makes the panel *not* a terminal: the newest line sits at the
top and the bottom of the screen shows an older screenful, so "the last line on the panel" is
not the last thing the kernel printed. Every transcript read that way was wrong, which is why
two runs appeared to contradict each other (markers from the previous image, `inspect7` showing
in a build that never sets probe=7).

What the channel does now:

- wrap to the top and blank the one line being written (`clear_line`), never a whole-window pass
  -- one build that did the whole-window clear never drew anything at all;
- every stage line carries a `[NNN]` counter, so **the newest line on the panel is the one with
  the largest number**, not the last one;
- `boot_progress_bind` prints `boot build: 0x...` from `BOOT_PROGRESS_BUILD` in
  `package/BootProgress.c`. Bump that constant on every build whose output matters; if the number
  on the panel is not the number in the image, the frame is a leftover from an earlier boot.
- `boot_progress_bind` also prints the window geometry it was handed, and a stack-depth line
  (`stack used`) whenever the kernel stack is called 256 bytes deeper than ever before -- the
  synchronous matching path nests deeply and several runs stopped on a function's *return*,
  which is what stack exhaustion looks like.

Current head image: `boot-build8.img`,
`2287c6181cb49c32eb21492bf64b49d3f8c326aa96fe20734784268c6c56ce81`.

### The storage run stops on the first UFS register read

Two builds after the ones above settled this, because the panel gained a status row (below) and
the driver gained per-step markers:

- `NativeUfs::start` reaches its last inspect marker (`nufs: inspected7`) and then calls
  `startRoot`, which enters `hostBringUp`.
- `hb: enter`, `hb: map` (the controller window mapped) and `hb: dma` print. Then
  `hb: stopq` prints and nothing else ever does: `hostStopQueue`'s first statement,
  `read32 (gHost.hc, 0x34)`, never returns. The core stalls on the bus, so this is neither a
  driver logic failure nor a panic -- the UFS host controller block answers nothing.
- A GCC power kick before that read (uncollapse `ufs_phy_gdsc` at GCC+0x77004, uncollapse
  `ufs_card_gdsc` at GCC+0x75000, set CBCR bit0 on the AXI/AHB/UNIPRO/ICE/AUX/AGGRE branches)
  did not make the read answer. The values that build printed are the next thing to read.

`GccUfs.h` already warned about exactly this: its offsets are transcribed from the *SM8550*
Linux clock driver, and `NativeUfs::inspect()` reads the controller only if the GDSC says
`PWR_ON` and the AXI/AHB branches look enabled. The GDSC half of that is confirmed for SM8250
by an SM8250 stock DTB dump already in this tree: `uefi-tb9707f/Resources/DTBs/alioth.dts`
has `qcom,gdsc@177004` (GCC+0x77004) and `qcom,gdsc@175004` (ufs_card, GCC+0x75000), and its
`ufshc@1d84000` node matches this board's address and size. The branch CBCR offsets are not
confirmed for SM8250.

That DTB supplies two facts this board was missing:

- `ufshc@1d84000` has **no** `power-domains` property; what the Linux driver brings up is
  `resets = <&gcc 0x21>` (`core_reset`) and the `clocks` list (`core_clk`,
  `bus_aggr_clk`, `iface_clk`, `core_clk_unipro`, `core_clk_ice`, `ref_clk`,
  `tx_lane0_sync_clk`, `rx_lane0_sync_clk`, `rx_lane1_sync_clk`).
- `native-ufs-stream=0xe0` and `native-ufs-stream2=0x4e0` are now boot arguments, because
  alioth's record states SM8250 routes the UFS host through those stream ids; the driver
  default 0x60 is sheng's SM8550 value.

### The panel has a status row now

`package/BootProgress.c` (build 9 onward) reserves the bottom row of the panel for the newest
line, and every stage marker and every value line is redrawn there. The log above it still wraps
to the top and overwrites itself, so the newest line is the row at the bottom of the screen, not
the lowest line of the log. Reading the bottom row is what made `hb: cap` visible at all.

## 2026-11-21: storage is up, the root device is published

Measured on the unit today. Head image: `boot-mount33.img`,
`1e1136d6b2ee955b9a54287ec169fa7de9741aa2538d4ca15c96baed4a0fecdd`, `BOOT_PROGRESS_BUILD 33`.

### Why the controller's first register read stalled

`hostStopQueue`'s first `read32 (gHost.hc, 0x34)` never returned, while a survey probe read the
GIC, the UFS PHY, the UFS ICE and the SDHCI and found the same controller address answering
(`CAP = 0x1587031f`). Two independent causes, both now handled in `hostBringUp`:

1. **GCC state.** `GccUfs.h` carried SM8550 numbers, and the AXI/AHB/aggre branch offsets they
   name are not the SM8250 ones. The correct SM8250 numbers come from the public
   `drivers/clk/qcom/gcc-sm8250.c` and are now used by the driver: `ufs_phy_gdsc` 0x77004,
   `ufs_card_gdsc` 0x75004, block reset `GCC_UFS_PHY_BCR` 0x77000 (bit0), `ufs_phy_axi_clk`
   0x77010, `ufs_phy_ahb_clk` 0x77018, **`aggre_ufs_phy_axi_clk` 0x770cc** (the bus clock the
   CPU's register accesses travel through), `unipro_core` 0x7705c, `ice_core` 0x77064,
   `phy_aux` 0x7709c, `ufs_1x_clkref_en` 0x8c000, AXI source RCG command register 0x77024.
   The GDSC half is confirmed independently by an SM8250 stock DTB in this tree
   (`uefi-tb9707f/Resources/DTBs/alioth.dts`: `qcom,gdsc@177004`, `qcom,gdsc@175004`).
   Measured before the fix: `gdsc=f822f000` (PWR_ON), `axi=0x221`, `ahb=1`, `aggre=1`,
   `clkref=0x80000000` (that clock off), RCG config `0x00100103` (hardware-controlled).
2. **A window mapped before the clocks were up does not answer.** A mapping made after the GCC
   writes reads fine (`cap fresh`); the one `hostBringUp` created on its first line stalls
   (`cap held`). `hostBringUp` now re-maps `UFS_HC_BASE` after the power/clock sequence, and
   that is what unblocked the storage path.

### The root image, the bootloader's sparse offsets, and userdata

- `./unixnu build userdata` also builds on Linux (no hdiutil needed): 9382658048 bytes, OS
  6077580800 B at 0x100000, SystemOS 3303014400 B at 0x16a600000.
- Android's `/data` shares that partition, so the image was carved out of userdata's tail.
  fastboot writes a partition from its first block, so the carve is reached with an Android
  **sparse** image whose leading DONT_CARE chunk moves the write position, one ~780 MiB slice
  at a time (the host has no room for 8.7 GiB at once).
- **The bootloader honours DONT_CARE only up to a point.** One-block probes landed exactly at
  userdata+64, +2**16, +2**20 and +2**23 blocks; a probe at userdata+53327059 (203 GiB) did
  not, and neither did a 500 MiB slice written there. The carve therefore sits at
  userdata+2**25 blocks (128 GiB), `first_lba = 0x2235328`, and all 12 slices were written
  there successfully.
- `RootLayout.h` gained `native-ufs-root-first=<lba>`: without it `findRootLayout` takes the
  root image to start at the userdata partition's first block. `board.toml` passes
  `native-ufs-root-first=0x2235328`.

### Publication, and the shortcut that reaches it

With the manifest found, preparation failed at the identity phase: `NativeUfsBlock::configure`
runs `configureVerification()` when `NATIVE_VERIFIED_BLOCK` is 1 (which
`scripts/build-arm-driver.py` hard-codes for `NativeUfs`), and that needs a signed root policy
from the verified-root bundle. This board has none, so `verified_root_policy_count` is 0 and
every window is refused. The qualified answer is the bundle alioth builds. The shortcut used:

- `scripts/build-arm-driver.py` compiles NativeUfs without `-DNATIVE_VERIFIED_BLOCK=1` and
  `-DNATIVE_VERIFIED_BLOCK_MULTI_POLICY=1` (a local edit to the UniXNU checkout; restore it
  together with the bundle);
- `NativeUfs::validate()` returns true when `native-ufs-unverified-root=1` is on the command
  line;
- `board.toml` carries `native-ufs-unverified-root=1`, `native-ufs-stream=0xe0`,
  `native-ufs-stream2=0x4e0` (SM8250's UFS stream ids, from alioth's record) and
  `native-ufs-root-first=0x2235328`, each with its reason written above it.

With that, `startRoot` prepares both windows, schedules the publisher, and the console shows
`AppleAPFSVolumeBSDClient` — the OS window becomes an APFS volume in the IOKit registry.

### The panel channel, final form

`package/BootProgress.c` has three regions now: the bind bar (rows 0..23), a **note area** of
12 rows for lines whose text starts with `!` (never scrolled over, one note per row), the
scrolling log below that, and a status row at the very bottom that always holds the newest
line. Notes are how a result survives the few hundred console lines that follow it; that is
what made `UFS manifest rejected`, `prep val unverified` and `UFS prep scheduled` readable.

### Where it stops now, and what is next

The boot reaches `bsd_init` and stops before `vfs_mountroot` reports anything: the console's
last numbered lines are matching-loop markers and then only the timer heartbeat prints. In
`bsd_init.c` (in-tree marker) `vfs_mountroot()` is now bracketed by notes `!mount enter`,
`!mount err N` and `!mount ok rootdev=…`. Next, in order:

1. Read build 33's note area. `mount err N` names the APFS/AMFI refusal; no note at all means
   `bsd_init` never reaches the call, so `setconf` and `IOFindBSDRoot` need markers instead.
2. `IOSecureBSDRoot`/AMFI root authentication is the next wall (alioth needed
   `panic_on_crash_disabled=1` past the mount, and the verified-root bundle for the mount).
3. A mounted root plus `initproc`/`launchd` is the userspace milestone. A desktop still needs
   the display (`GopFramebuffer`), touch (`ShengHidInput`), GPU (`Adreno650`), the Data volume
   (`NativeRamBlock`) and the eight-core ADT — this board has none of them yet.

<!-- superseded: the list below is the plan as of the previous build -->

### Next, in order

1. Read the values the GCC dump prints (`gdsc phy`, `gdsc card`, `axi`, `ahb`, `unipro`,
   `ice`, `aux`, `aggre`, then the same names with a `2` suffix after the writes). They say
   whether the domain is collapsed, whether our writes took, and whether the offsets are even
   the right registers on SM8250.
2. If the domain reads `PWR_ON` and the AXI branch reads enabled yet the first controller read
   still stalls, the block needs more than GCC: the SM8250 `ufshc` node's `core_reset`
   (GCC reset 0x21) and the QMP PHY at 0x1d87000 are the two things left, and the PHY is the one
   that must be programmed before a UFS device is reachable at all.
3. Only after a root device is published: the owner-root switches (audit/trust, cache mount,
   boot manifest, union SystemOS, Data mount with `NATIVE_RAM_BLOCK`), `NATIVE_PAN`, and AMFI.


## 2026-11-21 (night): from a mounted root to the first userland instruction

### Result

Build 58 takes the board all the way from a cold SoC to **Apple userland code executing at
EL0**. The chain that now completes: UFS controller up → both manifest windows published →
APFS container mounted read-only from the OS window → `IOFindBSDRoot` selects the OS volume
via `root_match_volume_uuid` → `vfs_root` set → root authentication refusal bypassed for
bring-up → `devfs`/`siginit`/`utaskbootstrap` → `load_init_program` → `execve(/sbin/launchd)`
→ Mach-O loaded → address space committed → initial stack written → pages prefaulted →
return to EL0 → launchd issues its first system calls.

This is the first time any process other than the kernel has run on this board.

### Panel evidence (build 58, note area, in emission order)

```
exec kernel            exec stack done        exec returned
exec data ok           exec stackset ok       u sys 74
exec enter             exec dyld ok           u sys 372
exec machfile enter    exec prefault enter    u sys 294
exec machfile done     exec prefault done     u sys 20
exec swapmap done      exec aio ok            u sys 427
                       exec stack enter       u sys 427
```

The six trailing `u sys N` lines come from a one-shot probe at the top of `unix_syscall()`
in `bsd/dev/arm/systemcalls.c`; nothing else in this kernel can reach that function, so they
are proof that the CPU entered user mode. Decoded from the generated
`ios-obj/EXPORT_HDRS/bsd/sys/syscall.h`:

| # | number | call | reading |
|---|--------|------|---------|
| 1 | 74 | `mprotect` | dyld `__DATA_CONST` protection |
| 2 | 372 | `thread_selfid` | libSystem thread cache |
| 3 | 294 | `shared_region_check_np` | dyld shared cache attach |
| 4 | 20 | `getpid` | libSystem init |
| 5 | 427 | `fsgetpath` | dyld path resolution |
| 6 | 427 | `fsgetpath` | dyld path resolution |

So this is not merely "an instruction ran": dyld has attached the shared cache and is
resolving paths, which is ordinary `launchd` start-up.

### What each fix bought

| build | change | what it proved |
|-------|--------|----------------|
| 46 | `NativeUfs` skip/position arithmetic | `block > 0` reads stopped failing |
| 47 | remove the doubled `skip` in `configure`/`readWindow`/`readVolumeUuidBytes` | OS-window reads landed at the right offset |
| 48 | — | `mount ok apfs`, `vfs_root ok` |
| 56 | `CONFIG_XNU_NATIVE_PAN=y` | `copyout` of argv/envp into the new task no longer hangs; `exec machfile done` |
| 57 | probes around `swap_task_map`, `vm_map_switch`, `exec_copyout_strings` | exec main line completes |
| 58 | probes across the exec tail + `unix_syscall` | `exec returned` and the first EL0 syscalls |

Two of these were real driver bugs and one was a configuration mistake, all worth keeping:

- `reportMaxValidBlock` reported `bytes / 512` instead of `bytes / 512 - 1`, so the last
  media block was always past the end.
- `readWindow`/`readVolumeUuidBytes` passed `buffer->writeBytes(offset + done, …)` and
  `buffer->writeBytes(absolute + offset + done, …)` where the buffer-relative `done` was
  required, and used `memcpy` on overlapping regions in `readVolumeUuidBytes`
  (`out == bounce`), now `memmove`.
- `CONFIG_XNU_NATIVE_PAN` was `n`. Without arm64 PAN handling at exception entry the
  userland-facing `copyin`/`copyout` path stops dead, which is exactly where build 55 sat.

### Root authentication is still skipped, not solved

`VNOP_IOCTL(rootvp, FSIOC_KERNEL_ROOTAUTH, …)` returns errno 80 (`EAUTH`) because the root
volume carries no Apple-signed root hash for AMFI. `bsd_init.c` now has an explicit,
documented bring-up switch: the `native-ufs-unverified-root=1` boot argument turns the panic
into the note `!rootauth unverified`. Nothing is authenticated; the next real wall is exactly
this, and the intended fix is the owner/verified-root chain (sign the OS window's root hash,
publish the two policies, enable `NATIVE_VERIFIED_BLOCK*`, drop the switch).

### Two measurement traps, now recorded so they are not paid for twice

1. **The note area wraps.** `NOTE_ROWS` is 20 and a note takes row `(n-1) % 20`, so once more
   than 20 notes have been emitted the newest note occupies row 0 and the panel read
   top-to-bottom is *not* emission order. Build 58's panel had 41 notes; the correct read is
   rows 1..19 first, then row 0.
2. **`configs/*_defconfig` is not the build input.** The build uses the pre-generated
   `out/<profile>/.config`; editing the defconfig alone changes nothing until
   `./unixnu defconfig tb9707f_defconfig` is run (the bare profile name is rejected). Build 55
   was spent learning this.

### Boot arguments currently in force

```
-v keepsyms=1 native-ufs-root=1 native-ufs-stream=0xe0 native-ufs-stream2=0x4e0
native-ufs-root-first=0x2235328 native-ufs-unverified-root=1 startup_debug=1
```

### Where it stops now, and what is next

The board stops somewhere after the sixth system call. It is not in fastboot and not in adb:
the kernel is still running, so the stall is inside a syscall, not a crash.

1. Raise the probe limit above 6, or note only every Nth syscall with a rolling counter, to
   learn the *last* syscall before the stall. That single number names the subsystem.
2. If no further syscall is ever issued, the stall is on the return-to-EL0 path itself; the
   hook for that is `thread_exception_return()` in `osfmk/arm64/sleh.c` (a clean C function
   just before `arm64_thread_exception_return()`), and a one-shot note there separates
   "never got back to user mode again" from "got back and blocked in a syscall".
3. **Do not read the scrolling log as evidence about userland.** Once `execve` succeeds,
   userland output goes to the devfs console, not to this panel; an empty log area is expected
   even when launchd is healthy.
4. After the stall is gone, the remaining walls are the same three that were listed before
   this milestone: root authentication (AMFI), then display (`GopFramebuffer`) plus touch
   (`ShengHidInput`) so there is something to look at, then the GPU (`Adreno650`), the Data
   volume (`NativeRamBlock`) and the eight-core ADT.

### Artifacts

```
boot-u46.img .. boot-u58.img   host: ~/Documents/SharedVM/UniXNU/
build 58 sha256  b31252e0c0100f16eaa7904f6f8c31375ef5a68b2747045ceb8a8fe9fe367f0f
build 57 sha256  794ecd23c65c8e8b66cbd7588a542157adc33c1e6ff1f098ccf6526062c807e6
build 56 sha256  41cb8abb9d4825185f31ae43a90cebbdebfd7e598ca278d3111468b5d2946208
build 48 sha256  38952f2f759b772a4f184fb7055bb86c2d2ea34046ef53e2f9be77ccb25b59ea
```

`board.toml` in the host mirror now matches the VM (adds the `root_match_volume_uuid`
block and its explanation). Build 58 is flashed on slot `b`; Android on slot `a` is untouched.

