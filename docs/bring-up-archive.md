# Bring-up archive: timer delivery stall at UFS publication

本文件是 Lenovo Legion Y700 (TB-9707F) 移植 bring-up 的阶段性归档，固化 build 113-117 的
证据链与结论，并记录 build 118 的未完成方向。权威记录仍是 porting.toml。

## 目标与当前状态

目标：iPadOS 17.7.11 启动到 GUI。当前进度：内核启动、UFS 卷发布完成，停在 UFS 卷发布之后、
mountroot 之前，根因定位到「定时器中断投递停止」。尚未进入 GUI，也未进入 mountroot。

## 已刷入镜像（只刷 boot_b，boot_a 未动）

| build | 镜像 SHA-256（前缀） | 状态 |
| --- | --- | --- |
| 114 | b67ababb | UFS delay 改 busy spin，UFS 读越过，停 UFS pub OS 后 |
| 115 | 4fdf9d53 | 无锁定时器行，证明中断停止 |
| 116 | 93627bd9 | tm 行加 cv/ct，证明 timer 使能且 CVAL 在未来 |
| 117 | 83dbde9f | tm 行加 g/p，证明 Group1 使能，PMR=f0（见下） |

## 证据链

### build 113（改 busy spin 前）
面板 `tm 11648 vct 3b165bc9 w4 n11485`。w4 = 卡在 UFS 轮询的 delay 路径。

### build 114（UFS delay 改 mach_absolute_time busy spin）
面板 `rd 139 ck 139 st d unlock tm 6144 vct 6d53c220 w3 n57271`，并显示
`UFSRET 0`、`UFS pub OS #17`、`armcpu: cval 0000000027131dd9`。
- UFS 读越过（rd=ck，st unlock），停 UFS 卷发布之后。
- cval(0x27131dd9) < vct(0x6d53c220)：当时 CVAL 停在过去（后证实这是早期采样，非冻结点）。
- 无 mr 标记：未进 mountroot。

### build 115（无锁定时器行 + stage_last）
面板 `tm 7680 vct 737e8c04 w3 n63277 s279 !UFS pub OS`，用户确认十秒后 tm 不更新。
- 无锁行（pin_line_timer 不抢 bp_lock）证明：tm 冻结 = 定时器中断真的停止，不是面板锁饿死。
- s279 = 最后阶段是 !UFS pub OS。

### build 116（tm 行加 cv/ct）
面板 `tm 7680 vct 7e17cb1e cv 7e1ab8e7 ct 1 w3 n63360 s279`。
- ct=1：CNTV_CTL 使能、未屏蔽。
- cv(0x7e1ab8e7) > vct(0x7e17cb1e)：CNTV_CVAL 正确装载到未来（约 +0x2edc9 ticks）。
- 结论：架构定时器正常、CVAL 重装正常，问题移到 GIC 投递层；排除 timer_resync_deadlines
  deadline=0 假设。

### build 117（tm 行加 g/p）
面板 `tm 7680 vct 77a7e763 cv 77aad528 ct 1 g 1 p f0 s279 !UFS pub OS`。
- g=1：ICC_IGRPEN1_EL1 = 1，Group1 投递使能。
- p=f0：ICC_PMR_EL1 读回 0xf0。注意：4 位优先级实现的 GIC 写 0xff 读回就是 0xf0（低 4 位
  恒 0），因此 p=f0 不代表 PMR 被降下来，很可能是「不屏蔽」的正常回读，不构成屏蔽证据。
- cv>vct 且 ct=1 且 g=1 但 tm 冻结：中断在 CPU 接口之后、更深层停止投递。

## 当前根因结论

定时器中断在 tm=7680（stage 279 = !UFS pub OS）后停止投递。已确认正常的部分：
CNTV_CTL（使能）、CNTV_CVAL（重装到未来）、ICC_IGRPEN1_EL1（Group1 使能）、
ICC_PMR_EL1（f0 很可能=不屏蔽）。因此故障在剩余候选之一：

1. PPI 27（timer）优先级 >= PMR（若 PPI 复位优先级被 GIC 置为 0xff 且 4 位 PMR=0xf0 屏蔽
   >=0xf0，则被静默屏蔽）。但 timer 曾工作到 7680，说明优先级起初正常，除非运行中被改。
2. 中断 active 状态卡住（EOI/deactivate 失败），导致后续同 INTID 不再投递。
3. boot 线程进入屏蔽 IRQ（DAIF.I）的 spin/等待，CPU 侧不再响应 pending 中断。
4. redistributor/distributor 层 PPI 27 使能或状态被清。

## 已排除的假设

- UFS 轮询的 IODelay(2) 睡眠（build 114 busy spin 后 UFS 读越过）。
- 面板锁饿死导致 tm 不更新（build 115 无锁行证明中断真的停止）。
- timer_resync_deadlines deadline=0 / CVAL 未重装（build 116 cv>vct 证明重装正常）。
- timer 被 quiesce/halt 屏蔽（build 116 ct=1 排除 CNTV_CTL 屏蔽；build 117 g=1 排除 IGRPEN1
  屏蔽）。

## build 118 未完成方向（WIP，未构建）

本地 /tmp 的 ArmCpu.cpp 有半成品改动，且存在编译错误（引用已删除的 tmr_cval），未同步到
VM，VM 仍处于干净的 build 117。方向：

1. enableGic 里为 SGI/PPI 帧显式写优先级 0xa0（候选修复：若 PPI 27 优先级异常则归一到
   与 SPI 一致的 0xa0）。
2. heartbeat 采样改为 (vct, ctl, pmr, daif, prio[27], pend[27])，用于区分 DAIF 屏蔽、
   优先级、pending 状态。
3. 待修：删除 boot_progress_value("armcpu: cval", tmr_cval) 残留引用；BootProgress.c 的
   timer_tick 签名需从 6 参数扩到 7 参数并更新 tm 行格式。

## 关键文件

- docs/build-114-ufs-poll-spin.md / build-115-timer-stage.md / build-116-timer-ctl.md /
  build-117-gic-mask.md：逐 build 记录。
- scripts/apply-ufs-poll-spin.py：UFS delay busy-spin 应用脚本（build 114 起）。
- docs/build114-source/*.patch：build 114 的未提交组件差异快照。
- package/BootProgress.c：面板诊断实现（无锁定时器行、tm 行字段）。
- VM 权威记录 /home/moe/UniXNU-tb9707f/porting.toml。

## 下一步

完成 build 118（修编译错误 + 同步 BootProgress.c 签名 + 构建 + 刷 boot_b），用 prio[27] 与
pend[27] 区分「优先级屏蔽」与「active 卡住 / CPU 侧屏蔽」。
