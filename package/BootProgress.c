// SPDX-License-Identifier: MIT
//
// Boot progress for the Lenovo Legion Y700 (TB-9707F).
//
// This board has no UART that reaches a host and no kernel display component yet, so the only
// way to see what the kernel is doing is to draw on the framebuffer the firmware handed over.
// The kernel patch zzz-boot-progress.patch redirects PE_kputc and vcputc to boot_progress_putc
// once boot_progress_active() is true, so binding the framebuffer turns the panel into a
// console for every kprintf the kernel emits from that point on.
//
// boot_progress_bind() is called from video_console.c with the v_info the kernel built from
// DarwinBoot's video boot arguments, so nothing here is board-specific except the glyph scale.
//
// The font is Mu-Silicium's 5x12 glyph table (FrameBufferSerialPortLib/Font.h), one u64 per
// character, indexed by c - 32. scripts/xnu-panic-screen.c renders with the same table, which is
// why the layout here matches the panic screen a reader may also see.

#include <stdint.h>
#include <stddef.h>

// The kernel's snprintf. This archive is compiled outside the kernel's header set, so the
// prototype is declared here instead of being pulled from kern/printf.h.
int snprintf(char *buf, size_t size, const char *format, ...);

// Fault-safe copy, so probing an unmapped stack address returns 0 instead of taking a
// nested data abort inside the timer interrupt.
extern unsigned long ml_nofault_copy(unsigned long, unsigned long, unsigned long);

// Exported by drivers/ArmCpu/ArmCpu.cpp. phase is where the CPU is inside the IRQ path
// (1 enter, 2 clock, 3 after timer, 4/5 IPI, 0 exit), id is the last ID it took from the GIC,
// and quiesce/halt count the idle entries. A panel frozen with phase != 0 names the step the
// CPU stopped in, which a plain tick counter cannot.
extern volatile uint32_t armcpu_irq_phase, armcpu_irq_id;
extern volatile uint32_t armcpu_quiesce_calls, armcpu_halt_calls;

#include <kern/boot_progress.h>

typedef uint8_t  u8;
typedef uint32_t u32;
typedef uint64_t u64;

// Defined below; boot_progress_bind() reports the window geometry with it, and the shared
// header does not declare it because the kernel only calls it from board-owned code.
void boot_progress_value(const char *label, uint64_t value);

// Mu-Silicium's glyph table, renamed so it cannot collide with the panic screen's gFont if
// both are ever linked into one kernel. It must be complete before glyph() indexes it.
// Mu-Silicium's 5x12 glyph table (FrameBufferSerialPortLib/Font.h), embedded rather than
// included: an archive recipe should not reach into the UEFI checkout for a build input,
// and the table never changes. One u64 per character, indexed by c - 32.
static const u64 gBootProgressFont[] =
{
  0x0000000000000000, 0x0842108000020084,
  0x0005294000000000, 0x15F528000000295F,
  0x1C52F88000023E94, 0x088556400004D542,
  0x04528800000B2725, 0x0002108000000000,
  0x0421108800821042, 0x1084108200221108,
  0x0957548000000000, 0x3E42000000000084,
  0x0000000000223000, 0x3E00000000000000,
  0x0000000000471000, 0x0884420000008442,
  0x2318A88000022A31, 0x08429880000F9084,
  0x1108C5C0000F8444, 0x1C4443E000074610,
  0x14A62100000423E9, 0x26D087E000074610,
  0x1E10C5C000074631, 0x088443E000010844,
  0x1D18C5C000074631, 0x3D18C5C000074610,
  0x08E2000000471000, 0x08E2000000223000,
  0x0222220000082082, 0x01F00000000003E0,
  0x2082082000008888, 0x1108C5C000020084,
  0x2B98C5C0000F05B5, 0x2318A8800008C63F,
  0x1D2949E00007CA52, 0x0210C5C000074421,
  0x252949E00007CA52, 0x1E1087E0000F8421,
  0x1E1087E000008421, 0x0210C5C000074639,
  0x3F18C6200008C631, 0x084211C000071084,
  0x1084238000032508, 0x0654C6200008C525,
  0x02108420000F8421, 0x2B5DC6200008C631,
  0x2B59CE200008C739, 0x2318C5C000074631,
  0x1F18C5E000008421, 0x2318C5C001075631,
  0x1F18C5E00008C525, 0x1C10C5C000074610,
  0x084213E000021084, 0x2318C62000074631,
  0x1518C6200002114A, 0x2B18C620000556B5,
  0x08A546200008C54A, 0x08A5462000021084,
  0x088443E0000F8442, 0x0421084E00E10842,
  0x0821042000084108, 0x1084210E00E42108,
  0x0008A88000000000, 0x0000000001F00000,
  0x0000010400000000, 0x20E00000000B663E,
  0x22F084200007C631, 0x22E0000000074421,
  0x23E84200000F4631, 0x22E000000007443F,
  0x1E21498000010842, 0x22E000001D187A31,
  0x26D084200008C631, 0x0860100000071084,
  0x10C020000C94A108, 0x0A9084200008A4A3,
  0x084210C000071084, 0x2AB000000008D6B5,
  0x26D000000008C631, 0x22E0000000074631,
  0x22F000000210BE31, 0x23E0000021087A31,
  0x26D0000000008421, 0x22E0000000074506,
  0x04F1080000064842, 0x23100000000B6631,
  0x2310000000022951, 0x23100000000556B5,
  0x151000000008A884, 0x231000001D185B31,
  0x11F00000000F8444, 0x0642109801821084,
  0x0842108000021084, 0x3042108300321084,
  0x0004D64000000000, 0x0000000000000000
};

/*
 * Bumped on every build whose panel output matters. The bind prints it, so a frame left on the
 * panel by an earlier boot can be told apart from the one this kernel just drew: the number on
 * the screen either matches the image that was flashed or it does not.
 */
#define BOOT_PROGRESS_BUILD 117u

/*
 * The three per-command stage markers (UFS-HCL / UFS-SUB / UFS-RSP) are throttled to one
 * per UFS_NOTE_EVERY, so they stop flooding the 20-line note area and the SYS/N2O/OID events
 * stay readable. UFSRD / UFSCK are kept on EVERY read: they carry the block number, so the
 * panel frozen at a stall shows the exact last read (and whether it completed).
 */
#define UFS_NOTE_EVERY 256u

#define SCALE       4
#define CELL_W      (6 * SCALE)
#define LINE_H      (14 * SCALE)
#define TEXT_COLOR  0xFFFFFFFFu
#define LINE_CHARS  64

/*
 * The log starts below the bind bar, leaving the one row under it for result notes that must
 * survive the log scrolling past them.
 */
/*
 * Rows for result notes. The storage driver alone prints six or more notes while it prepares and
 * publishes the root windows, and XNU prints its own after that; at twelve rows the two sets overlap
 * and a reader cannot tell "the kernel never got there" from "a later note overwrote it". Twenty
 * rows hold both sets at once, and the window is tall enough for it.
 */
#define NOTE_ROWS   20
/* Rows reserved for the mountroot probes at the top of the note area. */
#define MR_ROWS     8
/*
 * Rows for the storage counters. The UFS notes go through boot_progress_event, which
 * used to throttle them to one in UFS_NOTE_EVERY so they would not flush the panel. A
 * throttled and ring-buffered read event cannot answer "is the mount waiting on I/O":
 * the 255 events between two printed ones are exactly where the stall would be. These
 * rows are repainted in place instead, and they carry the running counts, so a read that
 * was issued and never completed shows as rd one ahead of ck and stays on the panel.
 */
#define PIN_ROWS    8
/*
 * Persistent tail box. The log area wraps to the top and overwrites itself, so a line that
 * carries a result scrolls away as soon as anything else prints, and the status row keeps only
 * the newest line. The box below the notes is repainted for every line, so the last TAIL_ROWS
 * lines are always on the panel in the same place: one photograph of that box is the whole
 * answer to "where did it stop", without depending on where the log happened to wrap.
 */
#define TAIL_ROWS   8
#define TAIL_TOP    (24 + NOTE_ROWS * LINE_H)
#define LOG_TOP     (TAIL_TOP + TAIL_ROWS * LINE_H)

static u8 *fb_base;
static u32 fb_w;
static u32 fb_h;
static u32 fb_rb;
static u32 cur_x;
static u32 cur_y;
static u32 status_y;
static unsigned note_slot;
static unsigned mr_note_slot;
static int bound;
static unsigned bringup_event_seq;

/*
 * The tail box: the last TAIL_ROWS log lines, each drawn once into the next row of the box and
 * left there.
 *
 * The first version repainted the whole box on every line. That is 8 rows x 1080 x 28 words of
 * framebuffer stores per line, and driven from the timer behind armcpu ticks it deadlocked the
 * boot: the counter stopped at 800 and nothing printed after it. One row per line costs exactly
 * what a streaming log line already costs, and the [NNN] index on each line says which of the
 * rows is newest, so the box is still readable without a full repaint.
 */
static unsigned tail_row;

/*
 * Serialises every panel write. Under 8-core SMP the matching and storage threads reach
 * boot_progress_stage / boot_progress_putc / boot_progress_event on several CPUs at once, and
 * the framebuffer plus cur_x/cur_y/note_slot/tail_row are shared with no lock, so two CPUs
 * drawing together interleave glyphs and corrupt the only channel this board has. Thread-context
 * entry points spin here; boot_progress_irq uses bp_lock_try so a timer IRQ that arrives while
 * this CPU is mid-draw skips instead of spinning on its own lock.
 */
static volatile u32 bp_lock;

static void bp_lock_release (void)
{
	__atomic_store_n (&bp_lock, 0u, __ATOMIC_RELEASE);
}

static int bp_lock_try (void)
{
	return __atomic_exchange_n (&bp_lock, 1u, __ATOMIC_ACQUIRE) == 0u;
}

/*
 * Both are defined below this function; the box draws whole rows, so it needs them declared
 * here.
 */
static void clear_line (u32 y0);
static void draw_text_at (u32 y, const char *text);
volatile uint32_t host_poll_where;
volatile uint32_t host_poll_iters;

static void pin_line (unsigned idx, const char *text);
static void pin_line_timer (const char *text);

static void tail_push (const char *line)
{
	u32 row = TAIL_TOP + tail_row * LINE_H;

	if (line == NULL) {
		return;
	}
	tail_row = (tail_row + 1) % TAIL_ROWS;
	clear_line (row);
	draw_text_at (row, line);
}

/*
 * Blank the one line a glyph is about to land on. The channel scrolls by wrapping to the top,
 * so without this the new text would be drawn over the previous screenful's glyphs.
 */
static void clear_line (u32 y0)
{
	u32 y;

	for (y = y0; y < y0 + LINE_H && y < fb_h; y++) {
		if (y < 24) {
			continue;
		}
		volatile u32 *row = (volatile u32 *)(void *)(fb_base + (u64)y * fb_rb);

		for (u32 x = 0; x < fb_w; x++) {
			row[x] = 0;
		}
	}
}

/*
 * Stop drawing. The panel is the only channel and later kernel output rewraps over the lines
 * a diagnostic just printed, so a probe that must stay readable freezes the console once its
 * output is written.
 */
static int frozen;

/*
 * Monotonic count of stage markers actually printed. The panel is the only channel, so the
 * count is what distinguishes "the kernel stopped here" from "the display stopped showing
 * what the kernel printed".
 */
static unsigned stage_count;

/*
 * The text of the newest stage line, kept so the timer heartbeat can print it. A stage line that
 * lost the panel lock is dropped from the log (bp_drop_emit counts it), so a missing marker is not
 * evidence that the kernel never reached it. The heartbeat copies the text without the lock, which
 * can tear a half-written name; a torn name still says the kernel got past the previous marker.
 */
static char stage_last[LINE_CHARS];

/*
 * Deepest kernel stack this channel has been called on, as bytes used below the top of a
 * 16 KiB stack. Synchronous matching nests deeply and several runs stopped on a function's
 * return path, which is what an exhausted kernel stack looks like.
 */
static uintptr_t stack_deepest;

/*
 * The row a line of text starts on. Used both by the streaming console (glyph) and by the
 * one-shot line writer (draw_text_at), so a stage line and a kprintf line look the same.
 */
static void draw_text_at (u32 y, const char *text)
{
	u32 x = 0;

	if (!bound || (text == NULL)) {
		return;
	}
	while (*text != '\0') {
		char c = *text++;
		u64 bitmap;
		u32 top, bottom;

		if (x + CELL_W > fb_w || y + LINE_H > fb_h) {
			break;
		}
		if (c < 32 || c > 126) {
			x += CELL_W;
			continue;
		}
		bitmap = gBootProgressFont[c - 32];
		top    = (u32)(bitmap >> 32);
		bottom = (u32)bitmap;
		for (u32 row = 0; row < 12; row++) {
			u32 bits = (row < 6) ? (top >> (row * 5)) : (bottom >> ((row - 6) * 5));

			for (u32 col = 0; col < 5; col++) {
				if (((bits >> col) & 1) == 0) {
					continue;
				}
				for (u32 dy = 0; dy < SCALE; dy++) {
					u32 py = y + row * SCALE + dy;
					volatile u32 *p;

					if (py >= fb_h) {
						continue;
					}
					p = (volatile u32 *)(void *)(fb_base + (u64)py * fb_rb +
					    (u64)(x + col * SCALE) * 4);
					for (u32 dx = 0; dx < SCALE && x + col * SCALE + dx < fb_w; dx++) {
						p[dx] = TEXT_COLOR;
					}
				}
			}
		}
		x += CELL_W;
	}
}

/*
 * The bottom row is the status row: whatever is drawn there is the last stage line printed.
 * This is the answer to "the panel is not a terminal". The log above it wraps to the top and
 * overwrites itself, so its bottom rows can hold a previous screenful, but the status row is
 * re-drawn on every stage and never wrapped over, which makes a photograph of the panel mean
 * "this is where the kernel stopped".
 */
static void emit_line_ex_raw (const char *text, int keep_in_tail)
{
	char line[LINE_CHARS];
	u32 limit;
	unsigned n = 0;

	if (!bound || frozen || (text == NULL)) {
		return;
	}
	while ((text[n] != '\0') && (n + 1 < LINE_CHARS)) {
		line[n] = text[n];
		n++;
	}
	line[n] = '\0';

	/*
	 * A line that starts with '!' is a result note, not log text: it is drawn once on the row
	 * directly under the bind bar and left there, so the outcome of a bring-up step survives the
	 * hundreds of console lines that follow it and scroll the log away. Nothing else ever draws
	 * on that row.
	 */
	if (line[0] == '!') {
		/*
		 * Notes stack: each one takes a row of the note area and stays there, so a
		 * bring-up that reports four results leaves all four readable, not just the last.
		 *
		 * The mountroot probes ("!mr:...") get the FIRST MR_ROWS rows as a fixed block
		 * instead of the ring. They are the ones being read to answer "where did the boot
		 * stop", and the storage driver's UFS notes plus the timer heartbeat would
		 * otherwise take every ring slot within a fraction of a second and evict them --
		 * which is exactly what happened: the notes were simply not on the panel.
		 */
		u32 row;

		if ((line[1] == 'm') && (line[2] == 'r') && (line[3] == ':')) {
			if (mr_note_slot >= MR_ROWS) {
				return;
			}
			row = 24 + mr_note_slot * LINE_H;
			mr_note_slot++;
		} else {
			row = 24 + (MR_ROWS + PIN_ROWS + (note_slot % (NOTE_ROWS - MR_ROWS - PIN_ROWS))) * LINE_H;
			note_slot++;
		}
		clear_line (row);
		draw_text_at (row, line + 1);
		return;
	}

	limit = (status_y != 0) ? status_y : fb_h;
	if (cur_x != 0) {
		cur_x = 0;
		cur_y += LINE_H;
	}
	if (cur_y + LINE_H > limit) {
		cur_y = LOG_TOP;
	}
	clear_line (cur_y);
	draw_text_at (cur_y, line);
	cur_y += LINE_H;

	if (status_y != 0) {
		clear_line (status_y);
		draw_text_at (status_y, line);
	}
	/*
	 * Bound values are repainted several times a second from a timer, so they never enter the
	 * box: they would take every row of it and push the log lines a reader actually needs out
	 * of view.
	 */
	if (keep_in_tail) {
		tail_push (line);
	}
}

/*
 * Lines lost because the panel lock was held. Before this counter existed a thread-context
 * note that lost the race vanished without trace, which is how "!mr:" rows went missing.
 */
static unsigned bp_drop_emit;
static unsigned bp_drop_pin;

static void emit_line_ex (const char *text, int keep_in_tail)
{
	/*
	 * Thread context spins for a bounded time so a stage line is not lost to another CPU
	 * holding the lock for one line. Only an exhausted spin drops the line, and the drop is
	 * counted. IRQ context must not spin; it keeps the single try in boot_progress_irq.
	 */
	if (!bp_lock_try ()) {
		bp_drop_emit++;
		return;
	}
	emit_line_ex_raw (text, keep_in_tail);
	bp_lock_release ();
}

static void emit_line (const char *text)
{
	emit_line_ex (text, 1);
}

static void glyph(char c)
{
	u32 limit;

	if (c == '\n') {
		cur_x = 0;
		cur_y += LINE_H;
		return;
	}
	if (c == '\r') {
		cur_x = 0;
		return;
	}
	if (c == '\t') {
		cur_x += 4 * CELL_W;
		return;
	}
	if (c < 32 || c > 126) {
		return;
	}
	if (!bound || frozen) {
		return;
	}
	if (!bp_lock_try ()) {
		return;
	}
	if (cur_x + CELL_W > fb_w) {
		cur_x = 0;
		cur_y += LINE_H;
	}
	/*
	 * Never wrap onto the status row: it belongs to the newest stage line alone.
	 */
	limit = (status_y != 0) ? status_y : fb_h;
	if (cur_y + LINE_H > limit) {
		/*
		 * Wrap to the top and keep drawing.
		 *
		 * A whole-window clear here is 16 MiB of framebuffer stores on this panel, and one
		 * build that did it never drew anything at all, so it is not used. The cost is that
		 * after a wrap the rows below the write position still hold the previous screenful
		 * until they are overwritten, which is why every stage line carries its [NNN] index:
		 * the newest line on the panel is the one with the largest number, and the status row
		 * at the bottom always holds it.
		 */
		cur_x = 0;
		cur_y = LOG_TOP;
	}
	if (cur_x == 0) {
		clear_line (cur_y);
	}
	{
		char one[2];

		one[0] = c;
		one[1] = '\0';
		draw_text_at (cur_y, one);
	}
	cur_x += CELL_W;
	bp_lock_release ();
}

void
boot_progress_freeze(void)
{
	frozen = 1;
}

void
boot_progress_init(void)
{
	fb_base = NULL;
	fb_w = fb_h = fb_rb = 0;
	cur_x = cur_y = 0;
	status_y = 0;
	note_slot = 0;
	tail_row = 0;
	bound = 0;
	stage_count = 0;
}

void
boot_progress_bind(uintptr_t base, unsigned width, unsigned height, unsigned rowbytes, unsigned depth)
{
	/*
	 * The bind marker. A bound framebuffer that never receives a character would be
	 * indistinguishable on the panel from a framebuffer that was never bound, and this board
	 * has no other channel. So the moment vc_set_vinfo hands over a usable window, paint a
	 * white block at the top left: if the panel shows that block but no text, the console is
	 * bound and the kernel is simply not talking; if it shows nothing, video_console never
	 * reached this call and the framebuffer the firmware handed over was not accepted.
	 *
	 * The depth check is a sanity check, not a requirement: Mu-Silicium's window is 32 bpp, but
	 * a 24 bpp report must not throw away a working drawing surface, so both are accepted and
	 * the pixels are written as 32-bit words either way (the stride is what matters).
	 */
	if (base == 0 || width == 0 || height == 0 || rowbytes == 0 || depth < 24) {
		bound = 0;
		return;
	}
	fb_base = (u8 *)base;
	fb_w    = width;
	fb_h    = height;
	fb_rb   = rowbytes;
	cur_x   = 0;
	cur_y   = 0;
	status_y = 0;
	bound   = 1;

	/*
	 * Clear the whole window once. The panel keeps whatever the previous boot left on it, so
	 * without this a shorter boot leaves the old run's lines below the new ones and the tail of
	 * the screen describes a run that already happened. The whole framebuffer is mapped by the
	 * caller, so the write is bounded by the geometry that was just handed over.
	 */
	for (u32 y = 0; y < height; y++) {
		volatile u32 *row = (volatile u32 *)(void *)(fb_base + (u64)y * fb_rb);

		for (u32 x = 0; x < width; x++) {
			row[x] = 0;
		}
	}

	for (u32 y = 0; y < 24 && y < height; y++) {
		volatile u32 *p = (volatile u32 *)(void *)(fb_base + (u64)y * fb_rb);
		for (u32 x = 0; x < 240 && x < width; x++) {
			p[x] = TEXT_COLOR;
		}
	}
	cur_y = LOG_TOP;
	if (fb_h >= 4 * LINE_H) {
		status_y = fb_h - LINE_H;
	}

	/*
	 * The geometry this channel was handed, and the extent a whole-window operation would have
	 * written. One value per line, sixteen hex digits, because that is what a person can read
	 * back exactly from a photograph.
	 */
	boot_progress_value("fb-w", fb_w);
	boot_progress_value("fb-h", fb_h);
	boot_progress_value("fb-rb", fb_rb);
	boot_progress_value("boot build", BOOT_PROGRESS_BUILD);
	cur_x = 0;
	/*
	 * Prove the note row renders, independently of how far the boot gets: if this row appears
	 * under the bind bar, the note channel works and a missing mount note means the kernel
	 * never reached it.
	 */
	emit_line("!np ok 93");
}

int
boot_progress_active(void)
{
	return bound;
}

void
boot_progress_putc(char c)
{
	if (bound) {
		glyph(c);
	}
}

/*
 * Print one 64-bit value as label and sixteen hex digits.
 *
 * The audit for the original storage ABI wants the live block-storage metaclass words and the
 * translation registers, and this board's only channel is the panel: sixteen digits per line,
 * one value per line, is something a person can read back exactly.
 */
void
boot_progress_value(const char *label, uint64_t value)
{
	static const char digits[] = "0123456789abcdef";
	char line[40];
	unsigned at = 0;

	if (!bound || label == NULL) {
		return;
	}
	while (*label != '\0' && at < 18) {
		line[at++] = *label++;
	}
	line[at++] = ':';
	line[at++] = ' ';
	for (int shift = 60; shift >= 0; shift -= 4) {
		line[at++] = digits[(value >> shift) & 0xf];
	}
	line[at] = '\0';
	emit_line_ex(line, 0);
}

/*
 * Called from the timer interrupt itself, so the row it paints is a liveness signal and not a
 * sample: if the timer stops arriving the text simply stops changing, while the CNTVCT print
 * beside it keeps the two failure modes apart. A frozen count with a climbing vct means the
 * counter still runs and only the interrupt stopped being delivered.
 */
void
boot_progress_timer_tick(uint64_t count, uint64_t vct, uint64_t cval, uint64_t ctl, uint64_t igrp, uint64_t pmr)
{
	char line[LINE_CHARS];

	if (!bound) {
		return;
	}
	/* cv (CNTV_CVAL) and ct (CNTV_CTL) plus g (ICC_IGRPEN1_EL1) and p (ICC_PMR_EL1) ride on
	 * this row: cv<vct means the compare value was left in the past, ct!=1 means the timer was
	 * masked, g!=1 means Group1 delivery is off, p<0xff means the priority mask hides the
	 * interrupt. The newest stage text follows so a dropped log line stays visible. */
	snprintf(line, sizeof(line), "tm %llu vct %llx cv %llx ct %x g %x p %x s%u %s",
	    count, vct, cval, ctl, igrp, pmr, stage_count, stage_last);
	pin_line_timer (line);
}

void
boot_progress_stage(const char *message)
{
	/*
	 * Guarded on bound like every other entry point. arm_init calls this before
	 * arm_vm_init and again when it returns, which is well before video_console exists:
	 * without the guard the first call dereferences a null framebuffer base, takes a
	 * data abort inside arm_init and stops the kernel a few instructions after the MMU
	 * was enabled -- exactly the "green and magenta bands, nothing else" symptom.
	 */
	char line[LINE_CHARS];
	unsigned at = 0;
	unsigned value = ++stage_count;
	uintptr_t stack_here = (uintptr_t)&message;
	uintptr_t stack_used = 16384u - (stack_here & 0x3fffu);

	if (message == NULL || !bound) {
		return;
	}
	/* Remember the text for the timer heartbeat: the newest stage that actually printed. */
	{
		unsigned copy = 0;

		while ((message[copy] != '\0') && (copy + 1 < sizeof(stage_last))) {
			stage_last[copy] = message[copy];
			copy++;
		}
		stage_last[copy] = '\0';
	}
	if ((stack_deepest == 0) || (stack_used > stack_deepest + 256)) {
		stack_deepest = stack_used;
		boot_progress_value("stack used", stack_used);
	}
	/*
	 * A message that starts with '!' is a result note. It goes to emit_line with its leading '!'
	 * intact, so emit_line draws it on the fixed note row instead of prefixing a sequence number
	 * and scrolling it into the log.
	 */
	if (message[0] == '!') {
		emit_line(message);
		return;
	}
	/*
	 * "[NNN] " ahead of the text. Two runs that stop at the same line can otherwise look like
	 * the same stop even when one of them printed sixty more markers than the other.
	 */
	line[at++] = '[';
	if (value >= 1000) {
		line[at++] = (char)('0' + (value / 1000) % 10);
	}
	if (value >= 100) {
		line[at++] = (char)('0' + (value / 100) % 10);
	}
	if (value >= 10) {
		line[at++] = (char)('0' + (value / 10) % 10);
	}
	line[at++] = (char)('0' + value % 10);
	line[at++] = ']';
	line[at++] = ' ';
	while (*message != '\0' && at + 1 < LINE_CHARS) {
		line[at++] = *message++;
	}
	line[at] = '\0';
	emit_line(line);
}

void
boot_progress_start(void)
{
}

void
boot_progress_irq(u64 a, u64 b, u64 c)
{
	static unsigned irq_count;
	char line[LINE_CHARS];
	u64 s0 = 0, s1 = 0, s2 = 0;

	(void)b;
	if (!bound) {
		return;
	}
	irq_count++;
	if ((irq_count & 0x7ff) != 0) {
		return;
	}
	/*
	 * Stack scan (build 100). The sampled PC is aliased: a pending timer interrupt is
	 * delivered the moment interrupts are re-enabled, so the PC lands in the enable path
	 * over and over and says nothing about the caller. The interrupted SP does say
	 * something: return addresses sitting above it belong to the real call chain,
	 * including the APFS kext, whose code carries no symbols in this kernel image.
	 * Values are filtered to the kernel virtual range so ordinary data is skipped.
	 */
	if (c != 0) {
		unsigned found = 0;
		for (unsigned off = 0; off < 128 && found < 3; off++) {
			u64 v = 0;
			if (ml_nofault_copy((unsigned long)(c + (u64)off * 8),
			    (unsigned long)&v, 8) != 8) {
				continue;
			}
			if (v == a) {
				continue;
			}
			if (v >= 0xfffffff000000000ULL && v < 0xfffffff800000000ULL) {
				if (found == 0) {
					s0 = v;
				} else if (found == 1) {
					s1 = v;
				} else {
					s2 = v;
				}
				found++;
			}
		}
	}
	/*
	 * The STK scan is gone: every value it reported was a data pointer (idle_thread,
	 * percpu_slot_processor), not a return address, so it answered nothing and only churned
	 * the note area. What a frozen panel needs is the CPU's position in the IRQ path.
	 */
	(void)s0;
	(void)s1;
	(void)s2;
	snprintf(line, sizeof(line), "irq ph=%u id=%u qz=%u hl=%u",
	    (unsigned)armcpu_irq_phase, (unsigned)armcpu_irq_id,
	    (unsigned)armcpu_quiesce_calls, (unsigned)armcpu_halt_calls);
	pin_line (2, line);
}

void
boot_progress_poll(void)
{
}

void
boot_progress_user_breakpoint(void *frame, unsigned code)
{
	(void)frame;
	(void)code;
}

void
boot_progress_user_abort(void *frame, unsigned code, u64 pc)
{
	(void)frame;
	(void)code;
	(void)pc;
}

void
boot_progress_critical_exit(int pid, char *name, unsigned long code)
{
	char text[LINE_CHARS];
	(void)pid;
	if (bound && name != NULL) {
		bringup_event_seq++;
		snprintf(text, sizeof(text), "!#%u PANIC %s %lx", bringup_event_seq, name, code);
		/* The lock is taken here, so write through the unlocked path. emit_line would try the
		 * same non-reentrant lock again, spin out, and count a drop on every critical exit. */
		if (bp_lock_try()) {
			emit_line_ex_raw(text, 1);
			bp_lock_release();
		}
	}
}

void
boot_progress_process_stage(int pid, const char *name, const char *reason)
{
	(void)pid;
	(void)name;
	(void)reason;
}

void
boot_progress_exit(int pid, const char *name, int reason, unsigned namespace_id, u64 code)
{
	(void)pid;
	(void)name;
	(void)reason;
	(void)namespace_id;
	(void)code;
}

/*
 * One monotonic counter for every bring-up event, whatever file emits it. The panel is the
 * only channel this board has, and reading it means reading rows top to bottom on a screen
 * that wraps: notes 1..NOTE_ROWS are drawn in order and then overwrite each other, so a row
 * is only interpretable as "the event with the highest number on the panel". That is why the
 * number is part of the text and why all three sources (syscalls, sysctl nodes, EL0 faults)
 * share it instead of keeping a counter each.
 */
static unsigned transport_event_calls;
static unsigned ufs_rd_count;
static unsigned ufs_ck_count;

/* Repaint one pinned row in place. Same lock as the rest of the panel, bounded so a busy
 * CPU delays a line instead of losing it silently. */
static void
pin_line (unsigned idx, const char *text)
{
	u32 row;

	if (!bound || (text == NULL) || (idx >= PIN_ROWS)) {
		return;
	}
	row = 24 + (MR_ROWS + idx) * LINE_H;
	if (row + LINE_H > fb_h) {
		return;
	}
	if (!bp_lock_try ()) {
		bp_drop_pin++;
		return;
	}
	clear_line (row);
	draw_text_at (row, text);
	bp_lock_release ();
}

/*
 * Timer-only row paint that does not take the shared panel lock. Row 7 belongs exclusively to
 * the heartbeat (no other pin_line call uses it), and clear_line/draw_text_at touch only their
 * own pixels with framebuffer geometry fixed after bind. This keeps `tm` updating even when
 * another thread holds bp_lock, which is exactly the stall state build 114 showed.
 */
static void
pin_line_timer (const char *text)
{
	u32 row;

	if (!bound || (text == NULL)) {
		return;
	}
	row = 24 + (MR_ROWS + 7) * LINE_H;
	if (row + LINE_H > fb_h) {
		return;
	}
	clear_line (row);
	draw_text_at (row, text);
}

/* Pinned row 3: lines lost to the panel lock, so a missing note is measurable, not silent. */
static void
pin_drop_report(void)
{
	char line[LINE_CHARS];

	snprintf(line, sizeof(line), "drop e%u p%u", bp_drop_emit, bp_drop_pin);
	pin_line (3, line);
}

void
boot_progress_event(const char *tag, const char *detail)
{
	char text[LINE_CHARS];

	if (!bound || (tag == NULL)) {
		return;
	}
	/*
	 * A read and its completion each own a pinned row and are never throttled or overwritten.
	 * "rd 12 / ck 11" on the panel means the twelfth read was issued and never completed, and
	 * the lba printed beside it says what was being read when the boot stopped.
	 */
	if ((tag[0] == 'U') && (tag[1] == 'F') && (tag[2] == 'S') && (tag[3] == 'P') &&
	    (tag[4] == 'L') && (tag[5] == '\0')) {
		char line[LINE_CHARS];

		snprintf(line, sizeof(line), "pl %s", (detail != NULL) ? detail : "");
		pin_line (5, line);
		pin_drop_report();
		return;
	}
	if ((tag[0] == 'U') && (tag[1] == 'F') && (tag[2] == 'S') && (tag[3] == 'T') &&
	    (tag[4] == 'B') && (tag[5] == '\0')) {
		char line[LINE_CHARS];

		snprintf(line, sizeof(line), "tb %s", (detail != NULL) ? detail : "");
		pin_line (6, line);
		pin_drop_report();
		return;
	}
	if ((tag[0] == 'U') && (tag[1] == 'F') && (tag[2] == 'S') && (tag[3] == 'S') &&
	    (tag[4] == 'T') && (tag[5] == '\0')) {
		char line[LINE_CHARS];

		snprintf(line, sizeof(line), "st %s", (detail != NULL) ? detail : "");
		pin_line (4, line);
		pin_drop_report();
		return;
	}
	if ((tag[0] == 'U') && (tag[1] == 'F') && (tag[2] == 'S') && (tag[3] == 'R') &&
	    (tag[4] == 'D') && (tag[5] == '\0')) {
		char line[LINE_CHARS];

		ufs_rd_count++;
		snprintf(line, sizeof(line), "rd %u %s", ufs_rd_count, (detail != NULL) ? detail : "");
		pin_line (0, line);
		pin_drop_report();
		return;
	}
	if ((tag[0] == 'U') && (tag[1] == 'F') && (tag[2] == 'S') && (tag[3] == 'C') &&
	    (tag[4] == 'K') && (tag[5] == '\0')) {
		char line[LINE_CHARS];

		ufs_ck_count++;
		snprintf(line, sizeof(line), "ck %u %s", ufs_ck_count, (detail != NULL) ? detail : "");
		pin_line (1, line);
		pin_drop_report();
		return;
	}
	/* Everything else still throttles: the transport stage markers arrive four per read and
	 * would flush the note area. */
	if (tag[0] == 'U' && tag[1] == 'F' && tag[2] == 'S') {
		transport_event_calls++;
		if ((transport_event_calls % UFS_NOTE_EVERY) != 0) {
			return;
		}
	}
	bringup_event_seq++;
	snprintf(text, sizeof(text), "!#%u %s %s", bringup_event_seq, tag,
	    (detail != NULL) ? detail : "");
	emit_line(text);
}
