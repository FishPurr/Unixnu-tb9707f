#!/usr/bin/env python3
"""Preflight for the Lenovo Legion Y700 (TB-9707F) firmware build.

Runs before EDK II builds the firmware volume (docs/porting/uefi-firmware "Preflight").
It fails closed: every check below exists because the value it guards produces a silent
failure at handoff rather than a build error.

Environment: UNIXNU_UEFI is the Mu-Silicium checkout, UNIXNU_DEVICE this repository.
Exit status 0 means every input the firmware step consumes is present and consistent.
"""
import os
import re
import sys
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEVICE = Path(os.environ.get('UNIXNU_DEVICE') or HERE.parent)
UEFI = Path(os.environ['UNIXNU_UEFI']) if os.environ.get('UNIXNU_UEFI') else None
EDK2 = Path(os.environ['UNIXNU_EDK2']) if os.environ.get('UNIXNU_EDK2') else None
NAME = 'tb9707f'

# The modules docs/porting/uefi-firmware#required-integration names, split by who supplies them.
#
# BOARD_MODULES are this repository's additions: they exist because UniXNU needs them and no
# upstream list carries them, so the DSC and the FDF must both name them.
#
# FILESYSTEM_MODULES are the other two of the six. 9707fPkg does not need them added: its own
# Include/APRIORI.inc and Include/DXE.inc already embed DiskIoDxe and FatDxe, and adding them
# again fails FV generation with "the 36th file and 97th file have the same file GUID". The
# preflight therefore accepts them from the FDF itself or from any include it pulls in.
BOARD_MODULES = [
    'UniXNUPkg/Application/UniXNU/UniXNU.inf',
    'UniXNUPkg/Driver/UniXNUDxe/UniXNUDxe.inf',
    'UniXNUPkg/Driver/UniXNURamDiskDxe/UniXNURamDiskDxe.inf',
    'DarwinBootPkg/Driver/DarwinBoot.inf',
]
FILESYSTEM_MODULES = [
    'MdeModulePkg/Universal/Disk/DiskIoDxe/DiskIoDxe.inf',
    'FatPkg/EnhancedFatDxe/Fat.inf',
]

errors = []
notes = []


def fail(message):
    errors.append(message)


def check_board(board):
    b = board.get('board', {})
    if b.get('example'):
        fail('board.toml still sets example = true: complete the REQUIRED_ inputs first '
             '(docs/porting/steps step 3 item 7, docs/device-inputs.md)')
    if b.get('name') != NAME:
        fail(f'board.name is {b.get("name")!r}, expected {NAME!r}')

    userdata = board.get('userdata', {})
    first, last = userdata.get('first_lba'), userdata.get('last_lba')
    if not first or not last:
        fail('[userdata] first_lba/last_lba are still zero: read the userdata GPT entry '
             '(docs/device-inputs.md section 4)')
    elif last <= first:
        fail(f'[userdata] last_lba {last} is not after first_lba {first}')
    if userdata.get('lba_bytes', 0) not in (512, 1024, 2048, 4096):
        fail(f'[userdata] lba_bytes {userdata.get("lba_bytes")} is not a plausible logical block size')

    payload = board.get('payload', {})
    size = payload.get('size_mib') or 0
    if size <= 0:
        fail('[payload] size_mib is 0: the boot partition size is a device input '
             '(docs/device-inputs.md section 4)')
    elif size < 64:
        fail(f'[payload] size_mib {size} is below the 64 MiB floor a payload needs')
    dram = str(payload.get('dram_size', '0x0'))
    if int(dram, 16) == 0:
        fail('[payload] dram_size is 0x0: it must equal the DRAM extent in dts/tb9707f.dts')

    adt = payload.get('adt', {})
    if int(str(adt.get('owned_memory_size', '0x0')), 16) == 0:
        fail('[payload.adt] owned_memory_size is 0x0: derive it from the tablet actual bank size')

    if payload.get('volume') and len(payload['volume']) > 11:
        fail(f'[payload] volume {payload["volume"]!r} is longer than 11 characters')


# The handoff range and the splash reservation. The device tree describes the tablet's whole
# memory (two banks, 8 GiB, from Project-Silicium/Mu-Silicium Resources/DTBs/9707f.dts), but
# /memory can only name one contiguous range and bank 1 belongs to the firmware, so only bank
# 2 is expected here. Changing either value is a hardware claim, not a tuning knob.
# /memory reg is <addr-hi addr-lo size-hi size-lo>, so an 11 GiB size appears as two cells and
# never as the literal "0x2c0000000". The expected sequence is the four cells with whitespace
# removed, which is what the file contains verbatim.
EXPECTED_HANDOFF_CELLS = '00xc00000000x20xc0000000'
EXPECTED_SPLASH = ('0x9c000000', '0x2300000')


def check_dts():
    dts = DEVICE / 'dts' / f'{NAME}.dts'
    if not dts.is_file():
        fail(f'dts/{NAME}.dts is missing')
        return
    text = dts.read_text()
    if 'UNVERIFIED' in text:
        fail(f'dts/{NAME}.dts still carries UNVERIFIED placeholder values: replace the '
             '/memory and /reserved-memory nodes from the stock FDT')
    if 'sm8250.dtsi' not in text:
        fail(f'dts/{NAME}.dts does not include the SoC DTSI')

    flat = ''.join(text.split())
    if EXPECTED_HANDOFF_CELLS not in flat:
        fail(f'dts/{NAME}.dts does not declare the 11 GiB handoff range at 0xc0000000 that '
             'this unit reports in /proc/device-tree/memory/reg; change it only with a device '
             'reading')
    if EXPECTED_SPLASH[1] not in text or EXPECTED_SPLASH[0] not in text:
        fail(f'dts/{NAME}.dts does not declare splash_region at '
             f'{EXPECTED_SPLASH[0]}+{EXPECTED_SPLASH[1][2:]} as the stock tree does')
    if 'cont_splash_region' not in text:
        fail(f'dts/{NAME}.dts declares no cont_splash_region label')

    for cpu in range(8):
        if f'&cpu{cpu}' not in text:
            notes.append(f'cpu{cpu} is not enabled by dts/{NAME}.dts')


def check_firmware():
    fw = (tomllib.loads((DEVICE / 'board.toml').read_text())).get('firmware', {})
    if not fw:
        fail('board.toml has no [firmware] table')
        return
    if UEFI is None:
        fail('UNIXNU_UEFI is not set: the firmware build needs the Mu-Silicium checkout')
        return
    if not UEFI.is_dir():
        fail(f'UNIXNU_UEFI {UEFI} is not a directory')
        return

    dsc = UEFI / fw.get('dsc', '')
    if not dsc.is_file():
        fail(f'DSC {fw.get("dsc")} is missing: uefi-{NAME} has not been created '
             '(docs/porting/uefi-firmware "Required integration")')
        return
    body = dsc.read_text()
    for module in BOARD_MODULES:
        if module not in body:
            fail(f'DSC is missing {module}')

    fdf = dsc.with_suffix('.fdf')
    if not fdf.is_file():
        fail(f'FDF {fdf.name} is missing beside the DSC')
    else:
        # The FV is assembled from the FDF plus every include it names, so the filesystem
        # modules may legitimately come from an include rather than from the board file.
        fdf_body = fdf.read_text()
        included = fdf_body
        roots = [fdf.parent, UEFI]
        # An !include is resolved through PACKAGES_PATH, not relative to the FDF, so the
        # package roots from board.toml are the directories to search first.
        for entry in fw.get('packages', []):
            for token, value in (('{uefi}', UEFI), ('{edk2}', EDK2), ('{tree}', None)):
                if token in entry:
                    if value is None:
                        entry = None
                    else:
                        entry = entry.replace(token, str(value))
                    break
            if entry:
                candidate = Path(entry)
                if candidate.is_dir():
                    roots.append(candidate)
        for line in fdf_body.splitlines():
            text_line = line.strip()
            if not text_line.startswith('!include '):
                continue
            name = text_line.split(None, 1)[1].strip()
            found = None
            for root in roots:
                candidate = root / name
                if candidate.is_file():
                    found = candidate
                    break
            if found is None:
                # Last resort: the include may sit under a package this board does not list.
                hits = list(UEFI.rglob(Path(name).name))
                found = hits[0] if hits else None
            if found is None:
                fail(f'FDF includes {name}, which is not reachable through any package root')
            else:
                included += found.read_text()
        for module in BOARD_MODULES:
            if module not in fdf_body:
                fail(f'FDF is missing {module}')
        for module in FILESYSTEM_MODULES:
            if module not in included:
                fail(f'no FDF include chain provides {module}; the payload cannot be read '
                     'without it')

    config = UEFI / 'Resources' / 'Configs' / f'{fw.get("config")}.toml'
    if not config.is_file():
        fail(f'Resources/Configs/{fw.get("config")}.toml is missing: the firmware base, '
             'size and boot image parameters are board inputs')
    else:
        cfg = tomllib.loads(config.read_text())
        base = cfg.get('uefi_fd', {}).get('base')
        size = cfg.get('uefi_fd', {}).get('size')
        if not base or not size:
            fail(f'{config.name} has no [uefi_fd] base/size')
        else:
            notes.append(f'firmware volume loads at {base:#x}, size {size:#x}')


def main():
    board_path = DEVICE / 'board.toml'
    if not board_path.is_file():
        sys.exit(f'no board.toml in {DEVICE}')
    check_board(tomllib.loads(board_path.read_text()))
    check_dts()
    check_firmware()
    for note in notes:
        print(f'note: {note}')
    for error in errors:
        print(f'error: {error}', file=sys.stderr)
    if errors:
        sys.exit(f'{len(errors)} preflight failure(s); the firmware step refuses to build')
    print(f'{NAME} firmware preflight passed')


if __name__ == '__main__':
    main()
