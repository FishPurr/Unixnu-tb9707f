#!/usr/bin/env python3
"""Emit the compiled OSMetaClass member offsets the storage audit reads.

The output is build/image4-ignition/metaclass-offsets.json, not the aes-interface-audit.json the
audit loads: build-software-aes-bindings.py treats a file at that name as the full AES audit and
needs keys this record does not have. Copy it into place for the audit run and remove it before
the next kernel build.

scripts/audit-storage-interface.py loads build/image4-ignition/aes-interface-audit.json and reads
one key from it, compiled_metaclass_offsets, before comparing the live metaclass blobs. That key
is compiler-derived, not observed: the AES audit computes it with a DWARF dump of the kernel's
own OSMetaClass.cpo, and this script performs the same computation on the same object and writes
only that key. The rest of the AES audit's record needs AES metaclasses observed live, which is a
separate probe; nothing here pretends to be that record.
"""
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
obj = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/libkern/DEVELOPMENT/OSMetaClass.cpo'
if not obj.is_file():
    raise SystemExit('OSMetaClass.cpo not found; build the kernel first')

dwarfdump = '/usr/bin/llvm-dwarfdump'
text = subprocess.check_output([dwarfdump, '--name=OSMetaClass', '--show-children', str(obj)], text=True)
layout = {}
for member in text.split('DW_TAG_member')[1:]:
    name = re.search(r'DW_AT_name\s+\("([^"]+)"\)', member)
    position = re.search(r'DW_AT_data_member_location\s+\((0x[0-9a-f]+)\)', member)
    if name and position and name[1] in ('superClassLink', 'className', 'classSize'):
        layout[name[1]] = int(position[1], 16)
if layout != dict(superClassLink=16, className=24, classSize=32):
    raise SystemExit('compiled metaclass ABI changed: %r' % (layout,))

out = ROOT / 'build/image4-ignition'
out.mkdir(parents=True, exist_ok=True)
(out / 'metaclass-offsets.json').write_text(json.dumps(dict(
    compiled_metaclass_offsets=layout,
    derived_from=str(obj.relative_to(ROOT)),
    derived_with=dwarfdump,
    note='compiler-derived offsets only; the AES live-metaclass record is a separate probe',
    live_native_4k=None,
), indent=2) + '\n')
print('PASS: metaclass offsets', layout)
print('NOTE: copy this over build/image4-ignition/aes-interface-audit.json for the storage audit run,')
print('      and delete it again before a kernel build: build-software-aes-bindings.py treats an')
print('      existing file as the full AES audit and fails on the missing keys.')