# Build 117: timer row shows ICC_IGRPEN1 and ICC_PMR

## Evidence leading here

Build 116 showed "tm 7680 vct 7e17cb1e cv 7e1ab8e7 ct 1" with tm frozen. cv (0x7e1ab8e7) is ABOVE
vct (0x7e17cb1e) and ct == 1, so the architectural timer is enabled and CNTV_CVAL was re-armed into
the future. A frozen tm under those two conditions means the interrupt is no longer being DELIVERED:
the fault moved from the timer/CVAL layer to the GIC delivery layer. This also rules out the earlier
timer_resync_deadlines deadline=0 hypothesis.

## Experiment

ArmCpu heartbeat now also samples ICC_IGRPEN1_EL1 and ICC_PMR_EL1 and passes them to
boot_progress_timer_tick. package/BootProgress.c prints:

  tm <count> vct <vct> cv <cval> ct <ctl> g <igrp1> p <pmr> s<stage> <text>

Interpretation at the freeze:
- g != 1  -> Group1 delivery is off (quiesce/halt path clears ICC_IGRPEN1_EL1).
- p < 0xff -> the priority mask hides the interrupt.
- g == 1 and p == 0xff -> the CPU interface is healthy; the fault is in the redistributor/distributor
  (PPI 27 enable was already confirmed as 0xffff | (1<<27)) or interrupt state is stuck active.

No timer, GIC, UFS, or scheduler behavior changed: observability only.

## Host evidence

bash /home/moe/dsh/build.sh passed KERNEL OK / PAYLOAD OK / BOOTIMG OK / DONE. Image
vm-artifacts/boot-u117.img, SHA-256
83dbde9f255a554d36a7f53e19eb8f7dba11c95ca2775c080e5c44b35c727663.

## Device evidence

Flashed to boot_b on HA1NYKKB (current-slot b) with OKAY and rebooted. Panel outcome pending; the
g and p fields at the freeze decide the next step. Android slot a was not targeted.
