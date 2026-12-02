# Deadlock at IOService arbitration (builds 78-84)

Date: 2026-11-20.  Device: TB-9707F / SM8250.  Kernel: iPadOS 17.7.11 (21H461) DEVELOPMENT_ARM64_BCM2837.

## Conclusion (one line)
Boot deadlocks in the IOKit global arbitration mutex during service registration:
`IOService::registerService()` -> `IOService::callPlatformFunction()` -> `IORecursiveLockLock` -> `lck_mtx_lock` -> `lck_mtx_sleep_with_inheritor`.  All other CPUs idle.  Not slow, not a spin - a real deadlock.

## How it was found
Only observability is the UEFI GOP panel via boot_progress_irq() in sleh.c (virtual-timer heartbeat).
Build 82: heartbeat every 32 IRQs + all UFS notes throttled 1/256.  Hot PC fffffff007421614 =
  ml_set_interrupts_enabled_with_debug at the instruction right after `msr DAIFClr` (interrupt-enable
  point), plus fffffff007421620 (`msr DAIFSet`, disable point).  => kernel toggles interrupts around a
  slow region; timer is overdue at every re-enable.
Build 83: added LR/L2 dump reading [sp+0x18]/[sp+0x10] - WRONG offsets for lck_mtx_lock's frame
  (its LR is at [sp+0x28], fp at [sp+0x20]; [sp+0x18] is x19 = thread ptr).  Hot PC fffffff007296aa8
  = lck_mtx_lock entry.  fffffff6041469c0 was misread as PAC but is actually the thread pointer
  (TPIDR_EL1) in the 0xfffffff6 thread/zone region - this kernel does NOT use PAC.
Build 84: pass saved x29/x30 from saved state and walk [fp+8] (ABI).  Correct result:
  hot PC fffffff0078fc78 (IOService::callPlatformFunction), LR fffffff0078fc79c
  (IOService::lockForArbitration(bool)), L2 fffffff0078faa40 (IOService::registerService).
  Secondary: IRQ fffffff007421614 (ml_set_interrupts_enabled enable), L2 fffffff0072c23a0 (idle_thread).
  Also seen: fffffff0072bc608 thread_block_reason, fffffff0078fcb4c IOService::unlockForArbitration().

## lockForArbitration disassembly (the deadlock site, 0xfffffff0078fc79c)
  bl  _lck_mtx_lock                      (fast acquire)
  ... contended ->
  bl  _lck_mtx_sleep_with_inheritor      (sleep on turnstile, priority-inherit to holder)
  cmp w0, #0x2 ; b.ne ...
  bl  _lck_mtx_lock                      (re-acquire after wakeup)
Holder side wakes waiters via _wakeup_thread_with_inheritor.  Deadlock = holder never releases.

## Mechanism
lck_mtx_sleep_with_inheritor / wakeup_thread_with_inheritor are the turnstile priority-inheritance
mutex protocol (osfmk/kern/locks.c:1548/1642).  The IOKit arbitration lock (gIOArbitrationLock, a
recursive lock) is taken by IOService::registerService -> callPlatformFunction for PM-related work.
One thread holds it and blocks; another sleeps on it forever; remaining CPUs idle.

## Root-cause leads (unverified)
1. callPlatformFunction is a PM (power-management) platform function.  The port has NO PlatformExpert
   / AppleARMPlatform / AppleSMC feed (feeds only have xnu, IOStorageFamily, NativeUfs, mu_basecore,
   sm8250-common).  PM root domain registration may therefore never complete -> arbitration deadlock.
2. lck_mtx_sleep_with_inheritor relies on the deadline timer / turnstiles; build 82 showed the timer
   firing at every interrupt-enable (always overdue).  A broken deadline breaks the inheritance handoff.
3. NativeUfs polls (no IRQs) - if any read path blocks while the arbitration lock is held, it stalls.

## Next steps (pick one)
A. Dump gIOArbitrationLock owner (mutex ptr stored at 0xfffffff007b19888; state word at mutex+0x8,
   owner = [thread+0x518]) + the holder thread's wait state, to get the full deadlock cycle.
B. Wire up a PlatformExpert / PM root domain (or stub callPlatformFunction's PM branch) and see if
   registerService completes.
C. Verify the deadline timer is programmed (setPop -> CNTV_TVAL_EL0; timer_resync_deadlines) and
   timebase (CNTVCT_EL0) is monotonic on SM8250.

## Build record
82: heartbeat 1/32 + UFS throttle 1/256  (boot-u82.img 877c7476).
83: LR/L2 via [sp+0x18]/[sp+0x10] - wrong offsets  (boot-u83.img 0cc29831).
84: LR/L2 via saved x30 + [fp+8] frame walk  (boot-u84.img d71a84d8).  <- correct, this doc.
Boot args: -v keepsyms=1 native-ufs-root=1 native-ufs-stream=0xe0 native-ufs-stream2=0x4e0
  native-ufs-root-first=0x2235328 native-ufs-unverified-root=1 native-skip-amfi-sysctl=1 startup_debug=1
## CORRECTION (build 85, same session)
build 85 dumped TPIDR_EL1 (TP) + gIOArbitrationLock owner (OW=[mutex+8], mutex at 0xfffffff007b19888).
Result: OW is ALWAYS 0 => the IOKit arbitration lock is NOT held.  The build-84 'arbitration deadlock'
conclusion is WRONG (callPlatformFunction/lockForArbitration were transient, not the stall point).
TP shows 4 distinct thread/cpu values => multiple CPUs active then idle; reads complete (UFSRET).

REVISED root cause: the stall is at the dyld hw.* sysctls (hw.memsize / hw.cacheconfig), the last panel
events are N2O hw.memsize -> OID 6.24 then IRQs.  hw.cacheconfig calls ml_cpu_cache_sharing()
(osfmk/arm/machine_routines_common.c ~1360), which iterates ml_get_topology_info()->num_clusters/clusters[].
build 81 already sampled IRQ PC fffffff007421b14 = ml_cpu_cache_sharing.  The CPU topology (8-CPU ADT)
is NOT yet set up on this port => ml_get_topology_info() likely returns garbage => the sysctl hangs.

NEXT: wire up CPU topology (num_cpus/num_clusters/clusters[] from SM8250 DTS) - the '8-CPU ADT' item.
