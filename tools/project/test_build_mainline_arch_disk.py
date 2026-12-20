#!/usr/bin/env python3
"""Offline unit tests for the Arch boot image builder helpers. No device access."""
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]


def load_builder():
    spec = importlib.util.spec_from_file_location('arch_builder', Path(__file__).with_name('build-mainline-arch-disk.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def stock_header(version=2, page=4096, osv=369099125):
    data = bytearray(1660)
    data[:8] = b'ANDROID!'
    struct.pack_into('<10I', data, 8, 100, 0x00008000, 200, 0x01000000, 0, 0, 0x100, page, version, osv)
    struct.pack_into('<IQIIQ', data, 1632, 0, 0, 1660, 300, 0x01f00000)
    return bytes(data)


class BuilderTests(unittest.TestCase):
    def setUp(self):
        self.builder = load_builder()

    def test_parse_stock_boot(self):
        parsed = self.builder.parse_stock_boot(stock_header())
        self.assertEqual(parsed['kernel_addr'], 0x8000)
        self.assertEqual(parsed['ramdisk_addr'], 0x1000000)
        self.assertEqual(parsed['tags_addr'], 0x100)
        self.assertEqual(parsed['dtb_addr'], 0x1f00000)
        self.assertEqual(parsed['page'], 4096)
        self.assertEqual(parsed['os_version'], 369099125)

    def test_rejects_bad_stock(self):
        for header in (stock_header(version=3), stock_header(page=2048)):
            with self.assertRaises(SystemExit):
                self.builder.parse_stock_boot(header)
        with self.assertRaises(SystemExit):
            self.builder.parse_stock_boot(b'NOTANDROID')

    def test_cpio_roundtrip(self):
        entries = [
            ('init', 0o100755, b'#!/bin/sh\n'),
            ('bin', 0o40755, b''),
            ('bin/busybox', 0o100755, b'x' * 600),
            ('bin/sh', 0o120777, b'busybox'),
        ]
        archive = self.builder.cpio_newc(entries)
        spec = importlib.util.spec_from_file_location('boot_helpers', ROOT / 'tools/add-boot-bluetooth-firmware.py')
        helpers = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helpers)
        parsed = helpers.cpio_entries(archive)
        names = [entry['name'] for entry in parsed]
        self.assertEqual(names, ['init', 'bin', 'bin/busybox', 'bin/sh', 'TRAILER!!!'])
        self.assertEqual(parsed[0]['data'], b'#!/bin/sh\n')
        self.assertEqual(parsed[3]['data'], b'busybox')

    def test_rejects_unreviewed_root_bytes(self):
        with self.assertRaises(SystemExit):
            self.builder.build_initramfs('k', 'd', '7.4.0-rc2-j716f-dirty', Path('/nonexistent'),
                                         Path('/nonexistent'), Path('/nonexistent'), '0' * 36,
                                         1000, 'arch-j716f-v1', 'cmdline', b'', b'')

    def test_elf_needed_self(self):
        # A tiny synthetic ELF64 LE with one PT_LOAD, one PT_DYNAMIC, one DT_NEEDED.
        data = bytearray(0x500)
        data[:4] = b'\x7fELF'
        data[4] = 2; data[5] = 1
        struct.pack_into('<Q', data, 32, 64)      # e_phoff
        struct.pack_into('<HH', data, 54, 56, 2)  # e_phentsize, e_phnum
        ph_load = struct.pack('<IIQQQQQQ', 1, 0, 0x200, 0x1000, 0x1000, 0x300, 0x300, 0x1000)
        ph_dyn = struct.pack('<IIQQQQQQ', 2, 0, 0x400, 0x1200, 0x1200, 0x40, 0x40, 8)
        data[64:120] = ph_load
        data[120:176] = ph_dyn
        strtab_vaddr = 0x1000 + (0x480 - 0x200)
        data[0x480:0x480 + 16] = b'libfoo.so.1\0\0\0\0'
        data[0x400:0x410] = struct.pack('<qQ', 1, 0)
        data[0x410:0x420] = struct.pack('<qQ', 5, strtab_vaddr)
        data[0x420:0x430] = struct.pack('<qQ', 0, 0)
        self.assertEqual(self.builder.elf_needed(bytes(data)), ['libfoo.so.1'])

    def test_py_scripts_compile(self):
        import py_compile
        for name in ('build-mainline-arch-disk.py',
                     'prepare-arch-rootfs.py', 'make-arch-rootfs-image.py'):
            py_compile.compile(str(Path(__file__).with_name(name)), doraise=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
