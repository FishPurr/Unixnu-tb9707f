# Build 115: lock-free timer row plus last-stage text

## Source evidence

Build 114 advanced past the prior UFS poll position (`UFSRET 0`, volumes published) but froze with
`tm 6144 vct 6d53c220 w3 n57271`, no `mr:` markers, and `drop e257 p880`. Two readings are possible:
the timer interrupt stopped arriving, or the interrupt still fires but its `tm` paint keeps losing the
shared panel lock (`p880` is 880 dropped pinned-row writes). A missing `mr:` line is also ambiguous:
the mountroot probes are pinned rows that can be dropped under the same lock contention.

## Experiment

`package/BootProgress.c` only, three changes:

1. `BOOT_PROGRESS_BUILD` bumped 109 -> 115 so a stale frame cannot be mistaken for this kernel.
2. `boot_progress_stage` copies the newest marker text into `stage_last` before any early return, so
   the heartbeat can print which marker was newest even when that line lost the panel lock.
3. `boot_progress_timer_tick` now paints row 7 through `pin_line_timer`, which does NOT take the
   shared `bp_lock`. Row 7 is owned exclusively by the heartbeat, and `clear_line`/`draw_text_at`
   touch only their own pixels with fixed geometry after bind, so the row stays safe without the lock.
   The row format is `tm <count> vct <vct> w<where> n<iters> s<stage_count> <stage_last>`.

No UFS, timer, or scheduler behavior changed: this build only strengthens observability to separate
"interrupt stopped" from "panel lock starved the heartbeat", and to reveal the newest stage even when
the log dropped the line.

## Host evidence

`bash /home/moe/dsh/build.sh` passed KERNEL OK / PAYLOAD OK / BOOTIMG OK / DONE. Image
`vm-artifacts/boot-u115.img`, SHA-256 `4fdf9d5361ee7e93c07e604bdcac1ee1601ff860c3ce7241779fb8cb6b0fccb4`.

## Device evidence

Flashed to boot_b on HA1NYKKB (current-slot b) with OKAY and rebooted. Hardware outcome pending.
Android slot a was not targeted.
