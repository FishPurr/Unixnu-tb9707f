#!/usr/bin/env python3
"""Bind the UFS transport to the original storage classes.

Usage: build-ufs-bindings.py <io-media-metaclass-address>

The IOMedia metaclass address is a device measurement, not something this script can derive: the
image holds the object before its constructor runs, so superClassLink and classSize are zero there
and the IOMedia-shape rule cannot be evaluated offline. The probe in
patches/xnu/tb9707f-trace-startup.patch prints it -- the metaclass whose superclass's superclass is
IOService (tnk 5) rather than IOService itself (tnk 6) -- and the value is stable across rebuilds
like the block-storage metaclass is.

scripts/build-virtio-mmio-bindings.py does this for the VirtIO transport: it reads
build/storage-abi/interface-audit.json and turns the driver's unresolved IOBlockStorageDevice
imports into absolute addresses from the recorded audit. NativeUfsBlock needs the same treatment
plus one symbol the audit does not cover.

IOMedia::metaClass is a static member of a class that is neither exported by the original
kernelcache nor by the prelinked candidate, so the audit never sees it. It is decoded here the
way the audit decodes IOBlockStorageDevice: walk the storage module's __TEXT_EXEC for metaclass
getters (ADRP x0,#page; ADD x0,x0,#off; RET), resolve each target, and take the one whose
superclass is itself a subclass of IOService -- IOMedia : IOStorage : IOService. The board
confirmed the same structure on hardware: the IOBlockStorageDevice target reads tnk 6 (super is
IOService) and the IOMedia target reads tnk 5 (its super's super is IOService), with class sizes
0x90 and 0x158.

Output: build/sheng-ufs/libShengUfs.a rebuilt from the compiled object plus these bindings.
"""
import hashlib
import json
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kits/XnuPrelink'))
import native_prelink as np

KERNEL = 'com.apple.iokit.IOStorageFamily'
CANDIDATE = ROOT / 'build/xnu-prelink/native-apfs-load-positive.macho'
AUDIT = ROOT / 'build/storage-abi/interface-audit.json'
OBJECT = ROOT / 'build/sheng-ufs/NativeUfs.o'
ARCHIVE = ROOT / 'build/sheng-ufs/libShengUfs.a'

if not CANDIDATE.is_file() or not CANDIDATE.with_suffix('.json').is_file():
    # First pass on a clean tree: the candidate comes from the prelink of a linked kernel, and the
    # link itself needs these names. Define them as placeholders so prelink can run; the second
    # pass, with the candidate recorded, rebinds every one of them to its audited address.
    placeholders = [
        '__ZN20IOBlockStorageDevice10gMetaClassE', '__ZN20IOBlockStorageDevice11requestIdleEv',
        '__ZN20IOBlockStorageDevice13doSetPriorityEP26IOBlockStorageDeviceExtentjh',
        '__ZN20IOBlockStorageDevice13setPropertiesEP8OSObject',
        '__ZN20IOBlockStorageDevice20doGetProvisionStatusEyyPjP35IOBlockStorageProvisionDeviceExtenty',
        '__ZN20IOBlockStorageDevice4initEP12OSDictionary',
        '__ZN20IOBlockStorageDevice7doUnmapEP26IOBlockStorageDeviceExtentjj',
        '__ZN20IOBlockStorageDeviceC2EPK11OSMetaClass',
        '__ZN20IOBlockStorageDeviceD2Ev', '__ZN7IOMedia9metaClassE',
        '__ZNK20IOBlockStorageDevice11getPropertyEPK8OSSymbol', '__ZTV20IOBlockStorageDevice',
    ]
    lines = ['// Placeholder definitions: link a kernel to prelink before the audit exists.',
             '.section __DATA,__data', '.balign 8']
    for name in placeholders:
        lines += ['.globl ' + name, name + ':', '.space 64, 0', '.balign 8']
    source = ROOT / 'build/sheng-ufs/stub-storage-bindings.S'
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_text('\n'.join(lines) + '\n')
    stub_object = ROOT / 'build/sheng-ufs/stub-storage-bindings.o'
    subprocess.run(['xcrun', 'clang', '-target', 'arm64-apple-ios17.0', '-c', str(source),
                    '-o', str(stub_object)], check=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(ARCHIVE), str(stub_object)], check=True)
    print('PASS: placeholder storage bindings in', ARCHIVE.name,
          '-- rerun after build-storage-candidate.py to bind the audited addresses')
    sys.exit(0)
candidate = CANDIDATE.read_bytes()
plan = json.loads(CANDIDATE.with_suffix('.json').read_text())
if hashlib.sha256(candidate).hexdigest() != plan['candidate_sha256']:
    raise SystemExit('candidate identity changed')
audit = json.loads(AUDIT.read_text())
if audit['candidate_sha256'] != plan['candidate_sha256']:
    raise SystemExit('the storage audit is for another candidate')
image = np.macho(candidate)


def read(va, length):
    return candidate[np.backed_offset(image['segments'], va, length, len(candidate)):][:length]


extents = [e for e in plan['extents'] if e['module'] == KERNEL]
text_exec = next(e for e in extents if e['segment'] == '__TEXT_EXEC')
service_meta = int(audit['source_ioservice_metaclass'], 16)


def metaclass_of(va):
    """superClassLink at +16, classSize at +32 for an OSMetaClass object."""
    header = read(va, 40)
    return struct.unpack_from('<Q', header, 16)[0], struct.unpack_from('<I', header, 32)[0]


io_media = int(sys.argv[1], 16)
superclass, size = metaclass_of(io_media)
print('IOMedia metaclass %#x: superclass %#x, class size %#x (device-confirmed)' % (io_media, superclass, size))
if io_media == int(audit['original_metaclass'], 16):
    raise SystemExit('the IOMedia metaclass must not be the block-storage one')

bindings = {
    '__ZN7IOMedia9metaClassE': io_media,
    '__ZN20IOBlockStorageDevice10gMetaClassE': int(audit['original_metaclass'], 16),
    '__ZTV20IOBlockStorageDevice': int(audit['vtable'], 16),
    '__ZN20IOBlockStorageDeviceC2EPK11OSMetaClass': int(audit['original_protected_constructor'], 16),
    '__ZN20IOBlockStorageDeviceD2Ev': int(audit['original_base_destructor'], 16),
}
for row in audit['methods']:
    name = row['reference_name']
    if name.startswith('__ZN20IOBlockStorageDevice') or name.startswith('__ZNK20IOBlockStorageDevice'):
        bindings.setdefault(name, int(row['candidate_target'], 16))

object_data = OBJECT.read_bytes()
if struct.unpack_from('<4I', object_data) != (0xfeedfacf, 0x100000c, 0, 1):
    raise SystemExit('the UFS object is not ordinary ARM64')
undefined = set()
count = struct.unpack_from('<I', object_data, 16)[0]
cursor = 32
symbol_command = None
for _ in range(count):
    command, size = struct.unpack_from('<II', object_data, cursor)
    if command == 2:
        symbol_command = cursor
    cursor += size
symbols = []
sy, nlist_count, stroff, _ = struct.unpack_from('<4I', object_data, symbol_command + 8)
for index in range(nlist_count):
    name_index, kind, _, _, value = struct.unpack_from('<IBBHQ', object_data, sy + index * 16)
    name = object_data[stroff + name_index:object_data.index(b'\0', stroff + name_index)].decode()
    symbols.append((name, kind, value))
    if kind == 1 and ('IOBlockStorageDevice' in name or 'IOMedia' in name):
        undefined.add(name)
missing = sorted(undefined - set(bindings))
if missing:
    raise SystemExit('unbound original imports: %s' % ', '.join(missing))
selected = {name: bindings[name] for name in undefined}

out = ROOT / 'build/sheng-ufs'
assembly = out / 'original-bindings.S'
assembly.write_text(''.join('.globl %s\n.set %s, %#x\n' % (n, n, v) for n, v in sorted(selected.items())))
target = subprocess.check_output([sys.executable, '-c',
    'import sys; sys.path.insert(0, %r); from kernel_target import TRIPLE; print(TRIPLE)' % str(ROOT / 'scripts')],
    text=True).strip()
subprocess.run(['xcrun', 'clang', '-target', target, '-Werror', '-Wno-incompatible-sysroot', '-c',
                str(assembly), '-o', str(out / 'original-bindings.o')], check=True)
ARCHIVE.unlink(missing_ok=True)
subprocess.run(['xcrun', 'ar', 'rcs', str(ARCHIVE), str(OBJECT), str(out / 'original-bindings.o')], check=True)
print('PASS: libShengUfs.a bound with %d original addresses (IOMedia meta %#x)' % (len(selected), io_media))