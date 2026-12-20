#!/usr/bin/env python3
"""Create a no-op DTBO (overlay table) for TB-J716F.

Two modes:

  * --stock-dtbo STOCK_DTBO: keep every stock overlay's root selection
    properties (qcom,board-id etc.) while dropping the payload fragments.
    Needs your own stock dtbo_a backup.
  * without --stock-dtbo: create a single no-op overlay carrying the mainline
    DTB's root selection properties (qcom,msm-id / qcom,board-id / qcom,pmic-id).
    This lets the bootloader select the board without any vendor overlay.

Every generated overlay is checked with fdtoverlay (when available) so that
applying it to the mainline DTB leaves the DTB byte-identical.
"""
import argparse
import hashlib
import json
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path


def align(value, boundary):
    return (value + boundary - 1) // boundary * boundary


def root_properties(blob):
    magic, total, structure, strings, reserve, version, last, cpu, string_size, structure_size = struct.unpack_from('>10I', blob)
    assert magic == 0xd00dfeed and total <= len(blob)
    assert structure + structure_size <= total and strings + string_size <= total
    names = blob[strings:strings + string_size]
    properties = []
    cursor, depth = structure, 0
    while cursor < structure + structure_size:
        token = struct.unpack_from('>I', blob, cursor)[0]
        cursor += 4
        if token == 1:
            end = blob.index(0, cursor)
            cursor = align(end + 1, 4)
            depth += 1
        elif token == 2:
            depth -= 1
        elif token == 3:
            length, name = struct.unpack_from('>II', blob, cursor)
            cursor += 8
            assert cursor + length <= structure + structure_size
            if depth == 1:
                end = names.index(0, name)
                properties.append((names[name:end], blob[cursor:cursor + length]))
            cursor = align(cursor + length, 4)
        elif token == 4:
            continue
        elif token == 9:
            assert depth == 0
            break
        else:
            raise ValueError('Unexpected FDT token')
    return properties


def noop_overlay(properties):
    structure = bytearray(struct.pack('>I', 1) + bytes(4))
    strings = bytearray()
    for name, data in properties:
        offset = len(strings)
        strings += name + b'\0'
        structure += struct.pack('>III', 3, len(data), offset) + data
        structure += bytes(-len(structure) % 4)
    # Some vendor loaders require a fragment even for an otherwise empty overlay.
    structure += struct.pack('>I', 1) + b'fragment@0\0'
    structure += bytes(-len(structure) % 4)
    offset = len(strings)
    strings += b'target-path\0'
    structure += struct.pack('>III', 3, 2, offset) + b'/\0\0\0'
    structure += struct.pack('>I', 1) + b'__overlay__\0'
    structure += bytes(-len(structure) % 4)
    structure += struct.pack('>IIII', 2, 2, 2, 9)
    structure_offset = 56
    strings_offset = structure_offset + len(structure)
    total = strings_offset + len(strings)
    header = struct.pack('>10I', 0xd00dfeed, total, structure_offset, strings_offset,
                         40, 17, 16, 0, len(strings), len(structure))
    return header + bytes(16) + structure + strings


def stock_entries(source):
    magic, total, hs, es, count, offset, page, version = struct.unpack_from('>8I', source)
    assert magic == 0xd7b7ab1e and hs == es == 32 and page == 4096 and version == 0
    assert total <= len(source) and 0 < count < 64 and offset + count * es <= total
    entries = []
    for index in range(count):
        size, start, ident, revision, *custom = struct.unpack_from('>8I', source, offset + index * es)
        assert start + size <= total
        blob = source[start:start + size]
        entries.append((root_properties(blob), ident, revision, custom))
    return entries


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stock-dtbo', type=Path, default=None,
                        help='Optional stock dtbo_a backup; when omitted a mainline-based no-op is generated')
    parser.add_argument('--mainline-dtb', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    assert not args.output.exists()
    mainline = args.mainline_dtb.read_bytes()

    if args.stock_dtbo:
        mode = 'stock-root-properties'
        source = args.stock_dtbo.read_bytes()
        entries = stock_entries(source)
    else:
        mode = 'mainline-root-properties'
        props = root_properties(mainline)
        selected = [(name, data) for name, data in props
                    if name in (b'qcom,msm-id', b'qcom,board-id', b'qcom,pmic-id')]
        assert any(name == b'qcom,board-id' for name, _ in selected), 'mainline DTB has no qcom,board-id'
        entries = [(selected, 0, 0, [0, 0, 0, 0])]

    fdtoverlay = shutil.which('fdtoverlay')
    payload = bytearray(align(32 + len(entries) * 32, 4096))
    headers = []
    with tempfile.TemporaryDirectory(prefix='j716f-noop-') as temporary:
        work = Path(temporary)
        for index, (props, ident, revision, custom) in enumerate(entries):
            blob = noop_overlay(props)
            if fdtoverlay:
                overlay, applied = work / 'noop.dtbo', work / 'applied.dtb'
                overlay.write_bytes(blob)
                subprocess.run([fdtoverlay, '-i', str(args.mainline_dtb), '-o', str(applied), str(overlay)], check=True)
                assert applied.read_bytes() == mainline, 'Overlay changed the mainline DTB'
            start = len(payload)
            payload += blob
            payload += bytes(-len(payload) % 4096)
            headers.append((len(blob), start, ident, revision, *custom))

    struct.pack_into('>8I', payload, 0, 0xd7b7ab1e, len(payload), 32, 32, len(entries), 32, 4096, 0)
    for index, entry in enumerate(headers):
        struct.pack_into('>8I', payload, 32 + index * 32, *entry)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('xb') as stream:
        stream.write(payload)
    info = {'mode': mode, 'entries': len(entries),
            'source_sha256': hashlib.sha256(args.stock_dtbo.read_bytes()).hexdigest() if args.stock_dtbo else hashlib.sha256(mainline).hexdigest(),
            'mainline_dtb_sha256': hashlib.sha256(mainline).hexdigest(),
            'bytes': len(payload), 'sha256': hashlib.sha256(payload).hexdigest(),
            'all_overlays_leave_mainline_dtb_byte_identical': bool(fdtoverlay),
            'fdtoverlay_available': bool(fdtoverlay),
            'explicit_noop_fragment': True,
            'hardware_boot_verified': False}
    args.output.with_suffix('.manifest.json').write_text(json.dumps(info, indent=2) + '\n')
    print(json.dumps(info, indent=2))


if __name__ == '__main__':
    main()
