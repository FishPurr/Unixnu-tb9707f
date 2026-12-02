# Build 114: UFS polling without scheduler sleep

## Source evidence

Build 113 froze with the user-reported panel `tm 11648 vct 3b165bc9 w4 n11485`. This is a sampled breadcrumb, not proof of the exact stopped PC. Panel lock contention can preserve stale text. CNTVCT sampled in the timer renderer cannot independently prove clock progress.

XNU `osfmk/kern/clock.c` `_clock_delay_until_deadline_with_leeway` can call `assert_wait_deadline` and `thread_block` for IODelay(2). `timer_intr` explicitly resets rtcPop to EndOfAllTime before resync; equal-deadline suppression alone is not an established cause.

## Experiment

Only HardwareTransferPort::delay changes: convert 2us to an absolute deadline and spin on mach_absolute_time with ARM YIELD. Interrupt enable state is unchanged. The command timeout, fatal error handling and DMA quarantine remain unchanged. This avoids scheduler sleep inside the polling delay, but does not establish a global timer fix.

Persistent applicator: `scripts/apply-ufs-poll-spin.py`. Run explicitly after feed resolution, before kernel build:

```sh
python3 /home/moe/UniXNU-tb9707f/scripts/apply-ufs-poll-spin.py /home/moe/UniXNU/out/feeds/NativeUfs-alioth-18c9aaf4/RootCommands.h
bash /home/moe/dsh/build.sh
```

The helper accepts upstream or build-113 breadcrumb delay, refuses unknown implementations, and is idempotent. It is NOT automatically registered in the feed build. Exact uncommitted component diffs are archived at docs/build114-source/NativeUfs-ab540590-build114.patch and docs/build114-source/ArmCpu-93a5030c-build114.patch, based on pinned commits ab5405905a1892da03a9a53e0fa3dcd255d04055 and 93a5030c5d983d0ef90f0fca93879d6e36ad1ba8. VM reverse-apply checks passed against both working trees. These snapshots include bring-up markers unrelated to the delay experiment.

## Host evidence

VM Python syntax validation, application to the build-113 snapshot and idempotent rerun passed. Mac system Python is an unavailable Xcode stub; tests were run in the Ubuntu VM instead. Full kernel, payload and boot image build passed: KERNEL OK, PAYLOAD OK, BOOTIMG OK, DONE. Image: vm-artifacts/boot-u114.img. SHA-256: b67ababbbc35e04a3a778d0b0bf96f7acd0d2f8e9f7c40855d843b971934af0c.

## Device evidence

Flashed image SHA-256 b67ababbbc35e04a3a778d0b0bf96f7acd0d2f8e9f7c40855d843b971934af0c to boot_b on device HA1NYKKB after fastboot reported current-slot b. `fastboot flash boot_b` and `fastboot reboot` both returned OKAY on 2026-11-29. User supplied post-reboot panel: rd 139 02245c05+00000002, ck 139 00000000, st d unlock, tm 6144 vct 6d53c220 w3 n57271, followed by UFS vol ready, UFS pub OS #17, UFSRET 0, and ArmCpu markers through armcpu: cval 0000000027131dd9. User confirmed no panel update after waiting. This shows root UFS publication/return advanced past the prior poll position; it does NOT prove APFS mountroot completed or GUI booted. Since panel rows freeze, tm/vct are last sampled values, not proof CNTVCT stopped. drop e257 p880 means missing pinned mountroot text remains inconclusive under lock contention. No GUI, input or GPU result is claimed. Android slot a was not targeted.
