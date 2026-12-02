# Build 116: timer row shows CNTV_CVAL and CNTV_CTL

## Evidence leading here

Build 115 made the timer row lock-free (pin_line_timer, no shared bp_lock). The device panel
showed "tm 7680 vct 737e8c04 w3 n63277 s279 !UFS pub OS" and the user confirmed tm stopped
changing after ten seconds. Because the row no longer contends for the panel lock, a frozen tm
is now direct evidence that the timer interrupt stopped being delivered, not that the heartbeat was
starved. The last stage was "!UFS pub OS" (stage 279) and no mr: markers appeared, so the stop is
after UFS volume publication and before mountroot.

Build 114 additionally showed "armcpu: cval 0000000027131dd9" while "vct 6d53c220": the compare
value (0x27131dd9) is below the counter (0x6d53c220), i.e. CNTV_CVAL was left in the past and was
never re-armed.

## Experiment

ArmCpu.cpp samples CNTV_CTL_EL0 in the same heartbeat that already sampled CNTVCT and
CNTV_CVAL, and passes all four to boot_progress_timer_tick. package/BootProgress.c:

1. BOOT_PROGRESS_BUILD 115 -> 116.
2. boot_progress_timer_tick now takes (count, vct, cval, ctl) and the row prints
   "tm <count> vct <vct> cv <cval> ct <ctl> w<where> n<iters> s<stage> <text>".
3. stage_last copy moved after the "message == NULL || !bound" guard (fixes a potential NULL
   dereference introduced in build 115).

Interpretation at the freeze: ct != 1 means the timer was masked or disabled (e.g. quiesce/halt
path); cv < vct means CNTV_CVAL was left in the past and never re-armed; ct == 1 and
cv > vct with a frozen tm would instead point at GIC delivery, not the architectural timer
itself.

No timer, UFS, or scheduler behavior changed: observability only.

## Host evidence

bash /home/moe/dsh/build.sh passed KERNEL OK / PAYLOAD OK / BOOTIMG OK / DONE. Image
vm-artifacts/boot-u116.img, SHA-256
93627bd9690b688723a0f02b06f1d53329e6a8fc90fd70e0219e077ef59d8dac.

## Device evidence

Flashed to boot_b on HA1NYKKB (current-slot b) with OKAY and rebooted. Panel outcome pending;
the cv and ct fields at the freeze decide the next step. Android slot a was not targeted.
