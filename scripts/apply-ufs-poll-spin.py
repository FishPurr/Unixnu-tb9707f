#!/usr/bin/env python3
"""Apply build-114 diagnostic delay to a resolved NativeUfs RootCommands.h.

Run explicitly after feed resolution and before kernel build. This is not
an automatically registered feed patch. Keeps command timeout/quarantine intact.
Accepts either the upstream delay or build-113 breadcrumb variant.
"""
import pathlib
import sys

p = pathlib.Path(sys.argv[1])
s = p.read_text()
new = """  void delay () {
    // Do not depend on scheduler/timer wakeup for a 2us hardware poll.
    uint64_t delayDeadline;
    clock_interval_to_deadline (2, kMicrosecondScale, &delayDeadline);
    while (mach_absolute_time () < delayDeadline) { __asm__ volatile ("yield" ::: "memory"); }
  }"""
variants = [
    "  void delay () { IODelay (2); }",
    "  void delay () { host_poll_where = 4; IODelay (2); }",
]
if new in s or new.replace("    // Do not", "    host_poll_where = 4;\n    // Do not") in s:
    print("already applied", p)
    sys.exit(0)
matches = [old for old in variants if s.count(old) == 1]
if len(matches) != 1:
    sys.exit("unrecognized delay implementation; refusing to modify " + str(p))
old = matches[0]
if "host_poll_where" in old:
    new = new.replace("    // Do not", "    host_poll_where = 4;\n    // Do not")
p.write_text(s.replace(old, new))
print("applied UFS poll spin", p)
