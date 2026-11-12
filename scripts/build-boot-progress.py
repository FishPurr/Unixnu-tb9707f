#!/usr/bin/env python3
"""Build the board's boot-progress object against this kernel's real ABI.

The kernel is configured with CONFIG_XNU_BOOT_PROGRESS, so it calls boot_progress_* and
redirects PE_kputc and vcputc to boot_progress_putc once a framebuffer is bound. Those
symbols have to come from the board, because what to draw and where is board knowledge.

Nothing here invents compiler flags. It reuses the recorded command line of a kernel object
already built in this tree (osfmk/DEVELOPMENT/video_console.o.json, the file next to the one
that calls boot_progress_bind) and swaps the source, so the object matches the kernel's ABI,
target and include paths exactly. Two things are adjusted: the recorded
-DXNU_BOOT_PROGRESS=0 is replaced with 1, and -Werror stays on because a diagnostic that
does not compile cleanly is not worth linking.
"""
import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/boot-progress'
OUT.mkdir(parents=True, exist_ok=True)

sources = sorted(ROOT.glob('kits/*/BootProgress.c'))
if len(sources) != 1:
    sys.exit('expected exactly one kits/*/BootProgress.c')
source = sources[0]
package = source.parent

record_path = (ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/osfmk/DEVELOPMENT/'
               'video_console.o.json')
if not record_path.is_file():
    sys.exit(f'missing compile record {record_path}; build the kernel first')
record = json.loads(record_path.read_text().strip().rstrip(','))

# No UEFI checkout is needed: the glyph table is embedded in BootProgress.c rather than
# included from Mu-Silicium, so this step depends only on the kernel tree itself.


def rewrite(arguments, source, obj, extra):
    command = []
    index = 0
    while index < len(arguments):
        argument = arguments[index]
        if argument == record['file']:
            command.append(str(source))
        elif argument in ('-o', '-MF', '-MT', '-MJ'):
            if argument == '-o':
                command += ['-o', str(obj)]
            index += 1
        elif argument.startswith('-DXNU_BOOT_PROGRESS='):
            pass
        elif argument == '-D' and index + 1 < len(arguments) and \
                arguments[index + 1].startswith('XNU_BOOT_PROGRESS='):
            # The recorded command passes it as two arguments; keeping the split form would
            # redefine the macro the line above adds.
            index += 1
        elif argument.startswith('-W') and argument.startswith('-Werror'):
            command.append(argument)
        elif argument.startswith('-W'):
            pass
        else:
            command.append(argument)
        index += 1
    return command + extra


obj = OUT / 'BootProgress.o'
extra = ['-DXNU_BOOT_PROGRESS=1', '-mgeneral-regs-only', '-Wall', '-Wextra', '-Werror',
         '-I', str(ROOT / '.cache/xnu-work/osfmk'), '-I', str(package)]
command = rewrite(record['arguments'], source, obj, extra)
subprocess.run(command, cwd=record['directory'], check=True, timeout=180)

archive = OUT / 'libBootProgress.a'
archive.unlink(missing_ok=True)
subprocess.run(['xcrun', 'ar', 'rcs', str(archive), str(obj)], check=True, timeout=60)
print(f'PASS: libBootProgress.a from {source.relative_to(ROOT)} ({archive.stat().st_size} bytes)')
