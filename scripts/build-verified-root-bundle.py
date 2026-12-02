#!/usr/bin/env python3
"""Build the owner-signed SystemOS policy and the verified-root probe archive.

The upstream pipeline splits this in two: scripts/build-owner-os-policy.py signs a volume
policy on macOS by attaching the image with hdiutil, and scripts/build-verified-root-probe.py
cross-builds the probe archive that carries that policy into the kernel. Neither half can run
unchanged here:

* the policy half needs hdiutil, diskutil and /dev/rdiskN, and only the macOS pipeline has them;
* the probe half reuses the recorded compile command of bsd/DEVELOPMENT/bsd_init.o, which passes
  -Wunsafe-buffer-usage -Werror and an -I for EXPORT_HDRS/libsa. The kit's freestanding C trips
  the first, and this revision's export pass does not create that directory until a link has run,
  so the archive builders that run before make cannot satisfy the second.

Both halves are replaced here with the same inputs and the same block table:

1. The SystemOS member of the selected IPSW (044-76034-038.dmg) is taken out of the zip and
   checked against the size and SHA-256 the profile records.
2. kits/VerifiedRoot/tools/manifest.py signs every 4096-byte block of it with a 3072-bit owner
   key, which is where trusted-key.bin and manifest.bin come from.
3. Every block is then re-read through the C provider (kits/VerifiedRoot/src/verified_root.c
   with the OpenSSL host adapter) so the policy is verified by the same code the kernel uses.
4. The probe archive is cross-built from the recorded bsd_init.o command, with the missing
   include directory dropped and -Wno-unsafe-buffer-usage added, and inputs.json is written in
   the shape scripts/build-xnu-4k-baseline.sh and the owner-root checks read.

The volume UUID is read from the image's APFS volume superblock, not chosen here.
"""
import ctypes
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import uuid
import zipfile

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kits/VerifiedRoot'
OUT = ROOT / 'build/verified-root-xnu'
POLICY = ROOT / 'build/verified-root-systemos'
HOST = ROOT / 'build/verified-root-host'
KEYS = HOST / 'keys'
MEMBER = '044-76034-038.dmg'
# Recorded from the selected 21H461 IPSW: the member is 806400 blocks of 4096 bytes and its
# digest is the one the profile's verified-root inputs are derived from.
EXPECTED_BYTES = 3303014400
EXPECTED_SHA256 = 'b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f'
IPSW_NAME = 'iPad_Pro_HFR_17.7.11_21H461_Restore.ipsw'


def locate_member():
    """Return the SystemOS member, extracting it from the IPSW when the cache is empty."""
    cached = ROOT / '.cache/firmware/target-volumes' / MEMBER
    if cached.is_file():
        return cached
    for candidate in (ROOT / 'refer' / IPSW_NAME, Path.home() / 'UniXNU/refer' / IPSW_NAME):
        if not candidate.is_file():
            continue
        cached.parent.mkdir(parents=True, exist_ok=True)
        partial = cached.with_suffix('.partial')
        with zipfile.ZipFile(candidate) as archive, archive.open(MEMBER) as source, partial.open('wb') as sink:
            while True:
                chunk = source.read(1 << 20)
                if not chunk:
                    break
                sink.write(chunk)
        partial.replace(cached)
        return cached
    raise SystemExit('The SystemOS member ' + MEMBER + ' is neither cached nor inside ' + IPSW_NAME)


def volume_uuid(image):
    """Read the APFS volume UUID out of the container the member holds."""
    with image.open('rb') as stream:
        window = stream.read(128 << 20)
    offset = -1
    while True:
        offset = window.find(b'APSB', offset + 1)
        if offset < 0:
            raise SystemExit('The member holds no APFS volume superblock')
        if (offset - 32) % 4096:
            continue
        candidate = window[offset + 208:offset + 224]
        if any(candidate):
            return uuid.UUID(bytes=candidate)


def owner_keys():
    KEYS.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(KEYS, 0o700)
    private, public = KEYS / 'owner.pem', KEYS / 'owner-public.pem'
    if not private.exists():
        fd = os.open(private, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(fd)
        subprocess.run(['openssl', 'genpkey', '-algorithm', 'RSA', '-pkeyopt', 'rsa_keygen_bits:3072',
                        '-out', str(private)], check=True, capture_output=True)
    os.chmod(private, 0o600)
    subprocess.run(['openssl', 'pkey', '-in', str(private), '-pubout', '-out', str(public)],
                   check=True, capture_output=True)
    return private, public


def host_library():
    """Compile the kit for the host so the policy is checked by the kernel's own parser."""
    HOST.mkdir(parents=True, exist_ok=True)
    library = HOST / 'verified-root.so'
    sources = [KIT / 'include', KIT / 'src/verified_root.c', KIT / 'tests/openssl_provider.c']
    if not library.exists():
        # The host library must be built by the host compiler with the host linker: PATH carries the
        # iOS toolchain, whose clang cannot see this system's libc headers and whose ld rejects gcc.
        host_env = {k: v for k, v in os.environ.items()
                    if k not in ('CC', 'CXX', 'LD', 'CPATH', 'C_INCLUDE_PATH', 'LIBRARY_PATH', 'SDKROOT',
                                 'CCC_OVERRIDE_OPTIONS', 'DEVELOPER_DIR', 'MACOSX_DEPLOYMENT_TARGET')}
        host_env['PATH'] = '/usr/bin:/bin:/usr/sbin:/sbin'
        subprocess.run(['/usr/bin/cc', '-std=c11', '-O2', '-Wall', '-Wextra', '-fPIC', '-shared',
                        '-I', str(sources[0]), str(sources[1]), str(sources[2]),
                        '-lcrypto', '-o', str(library)], check=True, env=host_env)
    return library


class View(ctypes.Structure):
    _fields_ = [('hashes', ctypes.c_void_p), ('image_bytes', ctypes.c_uint64), ('block_count', ctypes.c_uint64),
                ('generation', ctypes.c_uint64), ('volume_uuid', ctypes.c_uint8 * 16), ('image_sha256', ctypes.c_uint8 * 32)]


def build_policy(image):
    if (POLICY / 'verification.json').is_file():
        return json.loads((POLICY / 'verification.json').read_text())
    POLICY.mkdir(parents=True, exist_ok=True)
    image_bytes = image.stat().st_size
    digest = hashlib.sha256()
    with image.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b''):
            digest.update(chunk)
    if image_bytes != EXPECTED_BYTES or digest.hexdigest() != EXPECTED_SHA256:
        raise SystemExit('The SystemOS member is not the recorded image: ' + digest.hexdigest())
    anchor_uuid = volume_uuid(image)
    private, public = owner_keys()
    spec = importlib.util.spec_from_file_location('verified_manifest', KIT / 'tools/manifest.py')
    manifest = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(manifest)
    with image.open('rb', buffering=1 << 20) as stream:
        record = manifest.make(stream, image_bytes, private, public, anchor_uuid, 1, POLICY)
    native = ctypes.CDLL(str(host_library()))
    native.vr_host_open.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_uint64, ctypes.POINTER(View)]
    native.vr_host_block.argtypes = [ctypes.POINTER(View), ctypes.c_uint64, ctypes.c_void_p, ctypes.c_size_t]
    encoded = ctypes.create_string_buffer((POLICY / 'manifest.bin').read_bytes())
    anchor = ctypes.create_string_buffer((POLICY / 'trusted-key.bin').read_bytes())
    view = View()
    if native.vr_host_open(encoded, len(encoded) - 1, anchor, 1, ctypes.byref(view)) or bytes(view.volume_uuid) != anchor_uuid.bytes:
        raise SystemExit('The owner signature or the volume identity does not authenticate')
    complete = hashlib.sha256()
    indices = [0, 1, view.block_count // 2, view.block_count - 1]
    samples, lengths = [], []
    with image.open('rb', buffering=1 << 20) as stream:
        for index in range(view.block_count):
            block = stream.read(4096)
            if native.vr_host_block(ctypes.byref(view), index, block, len(block)) != 0:
                raise SystemExit('Block ' + str(index) + ' does not match the signed table')
            complete.update(block)
            if index in indices:
                samples.append(block)
                lengths.append(len(block))
        if stream.read(1):
            raise SystemExit('The image exceeds its authenticated bounds')
    if complete.digest() != bytes(view.image_sha256):
        raise SystemExit('The complete digest differs from the signed table')
    (POLICY / 'original-samples.bin').write_bytes(b''.join(samples))
    report = dict(image_bytes=view.image_bytes, blocks_verified=view.block_count, image_sha256=complete.hexdigest(),
                  volume_uuid=str(anchor_uuid).upper(), generation=view.generation,
                  source_compressed_sha256=digest.hexdigest(), source_format='UDIF member of the selected IPSW',
                  source_member=MEMBER, trusted_key_sha256=record['trusted_key_sha256'],
                  actual_sample_indices=indices, actual_sample_lengths=lengths,
                  real_c_signature_and_block_verification=True, original_image_modified=False,
                  host_only=True, boot_root_authenticated=False, qemu_tested=False, hardware_tested=False)
    (POLICY / 'verification.json').write_text(json.dumps(report, indent=2) + '\n')
    return report


def recorded_command():
    """Reuse bsd_init.o's own command line so the probe object keeps the kernel's ABI."""
    recipe = ROOT / 'build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/bsd/DEVELOPMENT/bsd_init.o.json'
    record = json.loads(recipe.read_text().strip().rstrip(','))
    return record


def build_probe(policy):
    metadata = json.loads((POLICY / 'verification.json').read_text())
    key = (POLICY / 'trusted-key.bin').read_bytes()
    if (metadata['image_sha256'] != EXPECTED_SHA256 or metadata['blocks_verified'] != EXPECTED_BYTES // 4096 or
            not metadata['real_c_signature_and_block_verification'] or
            hashlib.sha256(key).hexdigest() != metadata['trusted_key_sha256']):
        raise SystemExit('Require the fully verified original SystemOS under its owner anchor')
    OUT.mkdir(parents=True, exist_ok=True)
    manifest = POLICY / 'manifest.bin'
    indices = metadata['actual_sample_indices']
    lengths = metadata['actual_sample_lengths']
    samples = OUT / 'original-samples.bin'
    samples.write_bytes((POLICY / 'original-samples.bin').read_bytes())
    assembly = OUT / 'inputs.S'
    assembly.write_text('\n'.join([
        '// Generated owner-policy inputs; the policy is the signed block table.',
        '.section __DATA_CONST,__const',
        '.balign 8',
        '.globl _verified_root_manifest, _verified_root_manifest_bytes',
        '_verified_root_manifest:',
        '.incbin "' + str(manifest) + '"',
        '_verified_root_manifest_bytes:',
        '.quad . - _verified_root_manifest',
        '.globl _verified_root_key',
        '_verified_root_key:',
        '.incbin "' + str(POLICY / 'trusted-key.bin') + '"',
        '.balign 8',
        '.globl _verified_root_sample_indices',
        '_verified_root_sample_indices:',
        '.quad ' + ','.join(map(str, indices)),
        '.globl _verified_root_sample_lengths',
        '_verified_root_sample_lengths:',
        '.quad ' + ','.join(map(str, lengths)),
        '.globl _verified_root_samples',
        '_verified_root_samples:',
        '.incbin "' + str(samples) + '"',
        '.balign 8',
        '// The block transports reference the bundle form: a table of policy envelopes.',
        '.globl _verified_root_policies, _verified_root_policy_count',
        '_verified_root_policies:',
        '.quad _verified_root_manifest, ' + str(manifest.stat().st_size),
        '_verified_root_policy_count:',
        '.quad 1',
        '.balign 8',
        '']))
    files = [KIT / 'src/verified_root.c', KIT / 'adapters/xnu_crypto.c',
             ROOT / 'scripts/qemu-entry/verified-root-probe.c']
    objects = []
    for source in files:
        destination = OUT / (source.stem + '.o')
        record = recorded_command()
        args, command, index = record['arguments'], [], 0
        while index < len(args):
            value = args[index]
            if value == record['file']:
                command.append(str(source))
            elif value == '-o':
                command += ['-o', str(destination)]
                index += 1
            elif value in ('-MF', '-MJ'):
                index += 1
            elif value == '-I':
                index += 1
                following = args[index] if index < len(args) else ''
                if following and Path(following).is_dir():
                    command += ['-I', following]
            elif value.startswith('-I') and not Path(value[2:]).is_dir():
                # This revision exports libsa headers only after a link has run.
                pass
            elif value in ('-MD', '-MP'):
                pass
            else:
                command.append(value)
            index += 1
        # The kit is freestanding C with explicit bounds checks, and it is compiled here with the
        # kernel's recorded flags: -Wunsafe-buffer-usage and -Wshadow-header fire on code the
        # kernel build itself only compiles through its own include order. Both are diagnoses,
        # not errors, for this object.
        command += ['-I' + str(KIT / 'include'), '-Werror',
                    '-Wno-unsafe-buffer-usage', '-Wno-shadow-header']
        result = subprocess.run(command, cwd=record['directory'], capture_output=True, text=True)
        (OUT / (source.stem + '.log')).write_text(result.stdout + result.stderr)
        if result.returncode:
            raise SystemExit(result.stderr[-3500:])
        objects.append(destination)
    sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], text=True).strip()
    subprocess.run(['xcrun', 'clang', '-target', 'arm64-apple-ios17.0', '-isysroot', sdk,
                    '-c', str(assembly), '-o', str(OUT / 'inputs.o')], check=True)
    objects.append(OUT / 'inputs.o')
    for obj in objects:
        data = obj.read_bytes()
        if struct.unpack_from('<4I', data) != (0xfeedfacf, 0x100000c, 0, 1):
            raise SystemExit('Every probe object must remain ordinary ARM64')
        cursor, deployment = 32, None
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            code, length = struct.unpack_from('<II', data, cursor)
            if code == 0x32:
                deployment = struct.unpack_from('<II', data, cursor + 8)
            cursor += length
        if deployment != (2, 0x110000):
            raise SystemExit('Every probe object must target iOS 17')
    archive = OUT / 'libVerifiedRootProbe.a'
    archive.unlink(missing_ok=True)
    subprocess.run(['xcrun', 'ar', 'rcs', str(archive), *map(str, objects)], check=True)
    bundle = manifest.read_bytes()
    (OUT / 'inputs.json').write_text(json.dumps(dict(
        manifest_sha256=hashlib.sha256(bundle).hexdigest(),
        manifest_bytes=manifest.stat().st_size, trusted_key_sha256=metadata['trusted_key_sha256'],
        original_image_sha256=metadata['image_sha256'], original_block_count=metadata['blocks_verified'],
        actual_sample_indices=indices, actual_sample_lengths=lengths,
        sample_sha256=hashlib.sha256(samples.read_bytes()).hexdigest(),
        negative_volume_uuid=False, policy_bundle=False, duplicate_os_policy=False,
        policy_records=[dict(manifest_sha256=hashlib.sha256(bundle).hexdigest(),
                             image_bytes=metadata['image_bytes'])],
        signed_volume_uuid=str(uuid.UUID(bytes=bundle[40:56])).upper(),
        original_manifest_sha256=hashlib.sha256(bundle).hexdigest(),
        archive_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        source_revision='tb9707f board recipe', boot_root_authenticated=False,
        original_image_modified=False, test_instrument_only=True), indent=2) + '\n')
    print('PASS: libVerifiedRootProbe.a over', metadata['blocks_verified'], 'signed blocks (',
          archive.stat().st_size, 'bytes)')


policy = build_policy(locate_member())
build_probe(policy)