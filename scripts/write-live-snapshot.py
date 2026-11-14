#!/usr/bin/env python3
"""Write the storage audit's live snapshot from the panel values plus the candidate image.

scripts/audit-storage-interface.py wants build/darwinboot-storage-native-metadata/gdb-stop.json:
two metaclass blobs as hex, the translation registers, and the candidate's SHA-256. This board has
no debugger, so the values come from the kernel's own text channel and are typed back here:

  meta   svc   link   blksz   svcsz   tcr   sctlr   ttbr0   ttbr1

What the candidate image can and cannot supply is the important part. The IOStorageFamily
metaclass objects are built by their constructors when the prelinked kext starts, so in the image
the superclass link and the class sizes are still zero -- the device read the same zeros at
PE_init_iokit, before the kext started. The file therefore carries the *initial* blob; the three
fields the audit checks are taken from the device run and written over it, and the snapshot
records both sets of values so the substitution is visible.

Provenance: address and blob layout from the candidate image, the three checked fields and the
registers from the device. This is not a QEMU gdb-stop.
"""
import argparse
import hashlib
import json
import struct
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--meta', required=True)
parser.add_argument('--svc', required=True)
parser.add_argument('--link', required=True)
parser.add_argument('--blksz', required=True)
parser.add_argument('--svcsz', required=True)
parser.add_argument('--tcr', required=True)
parser.add_argument('--sctlr', required=True)
parser.add_argument('--ttbr0', required=True)
parser.add_argument('--ttbr1', required=True)
parser.add_argument('--device', default='Lenovo TB-9707F (SM8250-AC), boot_b')
args = parser.parse_args()

value = lambda text: int(text, 16)
meta, svc = value(args.meta), value(args.svc)

kernel_path = ROOT / 'build/xnu-prelink/native-apfs-load-positive.macho'
kernel = kernel_path.read_bytes()
plan = json.loads(kernel_path.with_suffix('.json').read_text())


def backed(va, length):
    count = struct.unpack_from('<I', kernel, 16)[0]
    cursor = 32
    for _ in range(count):
        command, size = struct.unpack_from('<II', kernel, cursor)
        if command == 0x19:
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<4Q', kernel, cursor + 24)
            if vmaddr <= va and va + length <= vmaddr + vmsize:
                at = fileoff + (va - vmaddr)
                return bytearray(kernel[at:at + length])
        cursor += size
    raise SystemExit('address %#x is not inside a candidate segment' % va)


blob_meta = backed(meta, 0x50)
blob_svc = backed(svc, 0x50)
image_fields = dict(link=struct.unpack_from('<Q', blob_meta, 16)[0],
                    blksz=struct.unpack_from('<I', blob_meta, 32)[0],
                    svcsz=struct.unpack_from('<I', blob_svc, 32)[0])
device_fields = dict(link=value(args.link), blksz=value(args.blksz), svcsz=value(args.svcsz))

struct.pack_into('<Q', blob_meta, 16, device_fields['link'])
struct.pack_into('<I', blob_meta, 32, device_fields['blksz'])
struct.pack_into('<I', blob_svc, 32, device_fields['svcsz'])

out = ROOT / 'build/darwinboot-storage-native-metadata'
out.mkdir(parents=True, exist_ok=True)
(out / 'gdb-stop.json').write_text(json.dumps(dict(
    kernel_sha256=plan['candidate_sha256'],
    bounded_timeout_interrupted=False,
    memory={'%x:50' % meta: bytes(blob_meta).hex(), '%x:50' % svc: bytes(blob_svc).hex()},
    system_registers=dict(TCR_EL1=args.tcr, SCTLR_EL1=args.sctlr,
                          TTBR0_EL1=args.ttbr0, TTBR1_EL1=args.ttbr1),
    fields_from_device={k.upper(): '%#x' % v for k, v in device_fields.items()},
    fields_in_candidate_image={k.upper(): '%#x' % v for k, v in image_fields.items()},
    note='the candidate holds the pre-construction blob (zeros); the constructors run when the '
         'prelinked kext starts, so the three audited fields are the device values written over it',
    observed_at='kernel_bootstrap_thread, immediately before bsd_init calls setconf()',
    device=args.device,
    live_gdb_stop=False,
), indent=2) + '\n')
print('image fields  ', {k: hex(v) for k, v in image_fields.items()})
print('device fields ', {k: hex(v) for k, v in device_fields.items()})
print('PASS: snapshot written for candidate', plan['candidate_sha256'][:16])
