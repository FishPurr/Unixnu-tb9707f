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
// character, indexed by c - 32. scripts/xnu-panic-screen.c renders with the same table, which
// is why the layout here matches the panic screen a reader may also see.

#include <stdint.h>
#include <stddef.h>

#include <kern/boot_progress.h>

typedef uint8_t  u8;
typedef uint32_t u32;
typedef uint64_t u64;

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

#define SCALE      2
#define CELL_W     (6 * SCALE)
#define LINE_H     (14 * SCALE)
#define TEXT_COLOR 0xFFFFFFFFu

static u8 *fb_base;
static u32 fb_w;
static u32 fb_h;
static u32 fb_rb;
static u32 cur_x;
static u32 cur_y;
static int bound;

static void clear(void)
{
	u32 y;

	for (y = 0; y < fb_h; y++) {
		volatile u32 *row = (volatile u32 *)(void *)(fb_base + (u64)y * fb_rb);

		for (u32 x = 0; x < fb_w; x++) {
			row[x] = 0;
		}
	}
}

static int frozen;

static void glyph(char c)
{
	u64 bitmap;
	u32 top, bottom;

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
	if (cur_x + CELL_W > fb_w) {
		cur_x = 0;
		cur_y += LINE_H;
	}
	if (cur_y + LINE_H > fb_h) {
		clear();
		cur_x = 0;
		cur_y = 0;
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
				volatile u32 *p = (volatile u32 *)(void *)
				    (fb_base + (u64)(cur_y + row * SCALE + dy) * fb_rb +
				     (u64)(cur_x + col * SCALE) * 4);
				for (u32 dx = 0; dx < SCALE; dx++) {
					p[dx] = TEXT_COLOR;
				}
			}
		}
	}
	cur_x += CELL_W;
}

/*
 * Stop drawing. The panel is the only channel and later kernel output rewraps over the lines
 * a diagnostic just printed, so a probe that must stay readable freezes the console once its
 * output is written.
 */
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
	bound = 0;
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
	bound   = 1;

	for (u32 y = 0; y < 24 && y < height; y++) {
		volatile u32 *p = (volatile u32 *)(void *)(fb_base + (u64)y * fb_rb);
		for (u32 x = 0; x < 240 && x < width; x++) {
			p[x] = TEXT_COLOR;
		}
	}
	cur_y = 24;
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
	char line[34];
	unsigned at = 0;

	if (!bound || label == NULL) {
		return;
	}
	glyph('\n');
	while (*label != '\0' && at < 20) {
		line[at++] = *label++;
	}
	line[at++] = ':';
	line[at++] = ' ';
	for (int shift = 60; shift >= 0; shift -= 4) {
		line[at++] = digits[(value >> shift) & 0xf];
	}
	for (unsigned i = 0; i < at; i++) {
		glyph(line[i]);
	}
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
	if (message == NULL || !bound) {
		return;
	}
	glyph('\n');
	while (*message != '\0') {
		glyph(*message++);
	}
}

void
boot_progress_start(void)
{
}

void
boot_progress_irq(u64 a, u64 b, u64 c)
{
	(void)a;
	(void)b;
	(void)c;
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
	(void)pid;
	(void)name;
	(void)code;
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