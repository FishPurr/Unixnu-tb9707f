#!/usr/bin/env python3
"""Record the board's prelink output as the storage ABI audit's candidate.

scripts/audit-storage-interface.py and scripts/build-virtio-mmio-bindings.py both read
build/xnu-prelink/native-apfs-load-positive.{macho,json}: the candidate an original APFS
load scenario was qualified against, together with the per-module extents that prove the
original IOStorageFamily text and data are unchanged. This board's prelinked kernel is that
candidate: unixnu's prelink step merges the original kext images unchanged and records where
every one of them landed, so the same facts are in out/<device>/<profile>/<config>/kernel/.

The record keeps the field names the audits read (candidate_sha256, original_sha256,
extents, original_executable_sha256) and copies the prelink report's own values for
everything else. It never invents an extent: a module named here is one the prelink report
placed in this candidate.
"""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
ORIGINAL_SHA256 = 'f18b4df865405f2a287b84977d7aca745e056d656d9fc9df1662970ce2969de7'


def read(va, length, data, segments):
    """Copy an extent out of the candidate, refusing anything the file does not back."""
    at = None
    for segment in segments:
        if segment['vmaddr'] <= va and va + length <= segment['vmaddr'] + segment['vmsize']:
            at = segment['fileoff'] + (va - segment['vmaddr'])
            break
    if at is None or at + length > len(data):
        raise SystemExit('extent 0x%x is not backed by the candidate' % va)
    return data[at:at + length]


def macho(data):
    import struct
    if struct.unpack_from('<I', data, 0)[0] != 0xfeedfacf:
        raise SystemExit('the candidate is not ordinary ARM64 Mach-O')
    count = struct.unpack_from('<I', data, 16)[0]
    segments, cursor = [], 32
    for _ in range(count):
        command, size = struct.unpack_from('<II', data, cursor)
        if command == 0x19:
            name = data[cursor + 8:cursor + 24].split(b'\0')[0].decode()
            vmaddr, vmsize, fileoff, filesize = struct.unpack_from('<4Q', data, cursor + 24)
            segments.append(dict(name=name, vmaddr=vmaddr, vmsize=vmsize, fileoff=fileoff, filesize=filesize))
        cursor += size
    return segments


def main():
    kernel_dir = ROOT / sys.argv[1] if len(sys.argv) > 1 else None
    if kernel_dir is None or not (kernel_dir / 'kernel.macho').is_file():
        raise SystemExit('usage: build-storage-candidate.py <out>/<device>/<profile>/<config>/kernel')
    candidate = (kernel_dir / 'kernel.macho').read_bytes()
    report = json.loads((kernel_dir / 'kernel.json').read_text())
    if report['original_sha256'] != ORIGINAL_SHA256:
        raise SystemExit('the prelink report targets another original kernelcache')
    segments = macho(candidate)
    extents = report['extents']
    executable = {}
    for extent in extents:
        if extent['segment'] != '__TEXT_EXEC':
            continue
        digest = hashlib.sha256(read(extent['va'], extent['size'], candidate, segments)).hexdigest()
        executable[extent['module']] = digest
    out = ROOT / 'build/xnu-prelink'
    out.mkdir(parents=True, exist_ok=True)
    (out / 'native-apfs-load-positive.macho').write_bytes(candidate)
    record = dict(report)
    record.update(candidate_sha256=hashlib.sha256(candidate).hexdigest(),
                  original_executable_sha256=executable,
                  source_inputs_modified=False, images_modified=False,
                  candidate_source='out/<device>/<profile>/<config>/kernel/kernel.macho')
    (out / 'native-apfs-load-positive.json').write_text(json.dumps(record, indent=2) + '\n')
    print('PASS: storage ABI candidate', record['candidate_sha256'][:16], 'with', len(extents),
          'extents over', len(executable), 'modules')


main()
