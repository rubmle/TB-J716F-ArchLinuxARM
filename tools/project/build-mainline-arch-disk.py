#!/usr/bin/env python3
"""Build an Arch Linux ARM Android v2 boot image from verified local inputs.

Reuses the stock TB-J716F boot header layout (addresses, page size and OS
version word) and the mkbootimg-aosp packer. Never accesses a device.
"""
import argparse
import gzip
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
BOOT_PARTITION_BYTES = 100663296
ALLOWED_ROOT_BYTES = (116237611008, 124827545600)
DEFAULT_CMDLINE = ('console=tty0 rdinit=/init clk_ignore_unused pd_ignore_unused '
                   'cma=256M loglevel=7 panic=0')
# Android v2 boot header values used by the stock TB-J716F boot image.
# Used when --stock-boot is not supplied (header layout/addresses/os_version).
DEFAULT_STOCK_HEADER = {
    'kernel_addr': 0x00008000, 'ramdisk_addr': 0x01000000, 'second_addr': 0,
    'tags_addr': 0x00000100, 'page': 4096, 'version': 2,
    'os_version': 369099125, 'dtb_addr': 0x01f00000, 'board': '',
}
FSCK_DIR = 'lib/j716f-fsck'
LOADER_NAME = 'ld-linux-aarch64.so.1'


class BuildError(SystemExit):
    pass


def require(condition, message):
    if not condition:
        raise BuildError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def parse_stock_boot(data):
    require(data[:8] == b'ANDROID!', 'Not an Android boot image')
    require(len(data) >= 1660, 'Truncated boot header')
    fields = struct.unpack_from('<10I', data, 8)
    ks, ka, rs, ra, second, sa, tags, page, version, osv = fields
    recovery, recovery_offset, header_size, ds, da = struct.unpack_from('<IQIIQ', data, 1632)
    require(version == 2 and page == 4096, 'Requires header v2 and page size 4096')
    require(second == 0 and recovery == recovery_offset == 0 and header_size == 1660,
            'Unsupported second stage or recovery overlay')
    require(ka == 0x00008000 and ra == 0x01000000 and tags == 0x00000100
            and da == 0x01f00000, 'Unexpected stock load addresses')
    return {'kernel_addr': ka, 'ramdisk_addr': ra, 'second_addr': sa, 'tags_addr': tags,
            'page': page, 'version': version, 'os_version': osv, 'dtb_addr': da,
            'board': data[48:64].rstrip(b'\0').decode('ascii')}


def cpio_newc(entries):
    out = bytearray()
    for index, (name, mode, data) in enumerate(entries):
        encoded = name.encode('utf-8') + b'\0'
        ino = index + 1
        nlink = 2 if stat.S_ISDIR(mode) else 1
        fields = [ino, mode, 0, 0, nlink, 0, len(data), 0, 0, 0, 0, len(encoded), 0]
        out += b'070701' + b''.join(f'{value:08x}'.encode() for value in fields) + encoded
        out += b'\0' * (-len(out) % 4)
        out += data
        out += b'\0' * (-len(out) % 4)
    trailer = 'TRAILER!!!'.encode() + b'\0'
    fields = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(trailer), 0]
    out += b'070701' + b''.join(f'{value:08x}'.encode() for value in fields) + trailer
    out += b'\0' * (-len(out) % 4)
    return bytes(out)


def elf_needed(data):
    """Return DT_NEEDED sonames of a little-endian ELF64 binary."""
    require(data[:4] == b'\x7fELF' and data[4] == 2 and data[5] == 1, 'Not an ELF64 LE file')
    phoff = struct.unpack_from('<Q', data, 32)[0]
    phentsize, phnum = struct.unpack_from('<HH', data, 54)
    loads = []
    dynamic = None
    for index in range(phnum):
        off = phoff + index * phentsize
        p_type, p_flags, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_align = struct.unpack_from('<IIQQQQQQ', data, off)
        if p_type == 1:
            loads.append((p_vaddr, p_offset, p_filesz))
        elif p_type == 2:
            dynamic = (p_offset, p_filesz)
    require(dynamic is not None, 'ELF has no dynamic segment')
    def v2o(vaddr):
        for start, offset, size in loads:
            if start <= vaddr < start + size:
                return offset + (vaddr - start)
        raise BuildError('Unexpected ELF virtual address')
    dyn_off, size = dynamic
    off = dyn_off
    strtab = None
    needed_offsets = []
    while off + 16 <= dyn_off + size:
        tag, val = struct.unpack_from('<qQ', data, off)
        off += 16
        if tag == 0:
            break
        if tag == 1:
            needed_offsets.append(val)
        elif tag == 5:
            strtab = val
    require(strtab is not None, 'ELF has no DT_STRTAB')
    base = v2o(strtab)
    names = []
    for offset in needed_offsets:
        end = data.index(b'\0', base + offset)
        names.append(data[base + offset:end].decode('ascii'))
    return names


def locate_library(rootfs, soname):
    for directory in (rootfs / 'usr/lib', rootfs / 'lib', rootfs / 'usr/lib64'):
        candidate = directory / soname
        if candidate.exists():
            return candidate
    return None


def collect_fsck_tools(rootfs):
    """Return {archive_path: bytes} for e2fsck/blkid and their runtime libraries."""
    require(rootfs.is_dir(), 'Rootfs directory missing')
    files = {}
    binaries = {}
    for name, relative in (('e2fsck', 'usr/bin/e2fsck'), ('blkid', 'usr/bin/blkid')):
        path = rootfs / relative
        require(path.is_file(), 'Missing rootfs tool: ' + relative)
        data = path.read_bytes()
        binaries[name] = data
        files[FSCK_DIR + '/' + name] = data
    pending = []
    for data in binaries.values():
        pending.extend(elf_needed(data))
    seen = set()
    while pending:
        soname = pending.pop()
        if soname in seen or soname == LOADER_NAME:
            continue
        seen.add(soname)
        require('/' not in soname, 'Unexpected soname ' + soname)
        path = locate_library(rootfs, soname)
        require(path is not None, 'Missing library in rootfs: ' + soname)
        data = path.read_bytes()
        files[FSCK_DIR + '/' + soname] = data
        pending.extend(elf_needed(data))
    loader = locate_library(rootfs, LOADER_NAME)
    require(loader is not None, 'Missing loader ' + LOADER_NAME)
    loader_data = loader.read_bytes()
    files[FSCK_DIR + '/' + LOADER_NAME] = loader_data
    # Every NEEDED soname must be present in the bundle (or be the loader itself).
    present = {path.rsplit('/', 1)[1] for path in files if path.startswith(FSCK_DIR + '/')}
    for name, data in list(files.items()):
        if not data[:4] == b'\x7fELF':
            continue
        for soname in elf_needed(data):
            require(soname == LOADER_NAME or soname in present, 'Unresolved library ' + soname + ' for ' + name)
    return files


def busybox_applets(busybox, qemu):
    if qemu:
        out = subprocess.check_output([qemu, str(busybox), '--list'], text=True)
        return [line for line in out.splitlines() if line and '/' not in line]
    return ['sh', 'ash', 'mount', 'umount', 'cat', 'ls', 'mkdir', 'sleep', 'grep', 'awk',
            'tr', 'touch', 'switch_root', 'insmod', 'modprobe', 'sha256sum', 'setsid',
            'cttyhack', 'uname']


def build_initramfs(kernel, dtb, kernel_release, modules_dir, rootfs, busybox,
                    uuid, root_bytes, marker, cmdline, init_script, mount_script,
                    firmware_dir=None, ssh_pubkey=None):
    if root_bytes not in ALLOWED_ROOT_BYTES:
        raise BuildError('Unreviewed userdata capacity: %s' % root_bytes)
    kernel_bytes = Path(kernel).read_bytes()
    dtb_bytes = Path(dtb).read_bytes()
    require(kernel_bytes[56:60] == b'ARMd', 'Kernel is not a raw arm64 Image')
    require(dtb_bytes[:4] == b'\xd0\x0d\xfe\xed', 'DTB is not a FDT file')
    require(len(kernel_bytes) > 0 and len(dtb_bytes) > 0, 'Empty kernel or DTB')
    rootfs = Path(rootfs)
    modules_dir = Path(modules_dir)
    busybox = Path(busybox)
    require(modules_dir.is_dir(), 'Modules directory missing')
    require(modules_dir.name == kernel_release, 'Modules directory name does not match kernel release')
    marker_value = (rootfs / 'etc/j716f-disk-desktop').read_text().strip() if (rootfs / 'etc/j716f-disk-desktop').exists() else ''
    require(marker_value == marker, 'Rootfs marker mismatch: expected %r, found %r' % (marker, marker_value))
    staged = rootfs / 'boot' / ('Image-' + kernel_release)
    require(staged.is_file(), 'Missing rootfs kernel copy ' + str(staged))
    require(sha(staged.read_bytes()) == sha(kernel_bytes), 'Rootfs kernel digest differs from --kernel')
    uuid_text = str(uuid).strip()
    require(len(uuid_text) == 36 and all(c in '0123456789abcdef-' for c in uuid_text), 'Invalid UUID')
    require(marker and all(c.isprintable() and not c.isspace() for c in marker), 'Invalid marker')
    require(cmdline and len(cmdline.encode('ascii')) <= 1534, 'Invalid cmdline')
    require(busybox.is_file(), 'BusyBox binary missing')
    entries = []
    for directory in ('bin', 'sbin', 'etc', 'dev', 'proc', 'sys', 'run', 'usr', 'usr/bin', 'usr/sbin', 'lib', FSCK_DIR):
        entries.append((directory, stat.S_IFDIR | 0o755, b''))
    qemu = shutil.which('qemu-aarch64-static')
    applet_check = 'skipped'
    if qemu:
        applet_check = 'passed'
    else:
        # Try executing the BusyBox directly (binfmt on Linux hosts).
        try:
            out = subprocess.check_output([str(busybox), '--list'], text=True)
            applets = [line for line in out.splitlines() if line and '/' not in line]
            if applets:
                qemu = str(busybox)
                applet_check = 'passed'
            else:
                applets = busybox_applets(busybox, None)
        except Exception:
            applets = busybox_applets(busybox, None)
    require(applet_check in ('passed', 'skipped'), 'Unexpected applet check state')
    if applet_check == 'skipped':
        applets = busybox_applets(busybox, None)
    else:
        applets = busybox_applets(busybox, qemu)
    required_applets = {'sh', 'mount', 'umount', 'cat', 'mkdir', 'sleep', 'grep', 'awk',
                        'tr', 'touch', 'switch_root', 'insmod', 'setsid', 'cttyhack', 'uname', 'ls'}
    missing = sorted(required_applets - set(applets))
    require(not missing, 'BusyBox lacks required applets: ' + ', '.join(missing))
    entries.append(('bin/busybox', stat.S_IFREG | 0o755, busybox.read_bytes()))
    for applet in sorted(applets):
        if applet != 'busybox':
            entries.append(('bin/' + applet, stat.S_IFLNK | 0o777, b'busybox'))
    entries.append(('init', stat.S_IFREG | 0o755, init_script))
    entries.append(('bin/mainline-arch-mount-disk-root', stat.S_IFREG | 0o755, mount_script))
    redriver = modules_dir / 'kernel/drivers/usb/typec/mux/nb7vpq904m.ko'
    require(redriver.is_file(), 'Missing nb7vpq904m.ko in modules directory')
    entries.append(('bin/nb7vpq904m.ko', stat.S_IFREG | 0o644, redriver.read_bytes()))
    # Stage the module tree without build/source symlinks.
    for path in sorted(modules_dir.rglob('*')):
        relative = path.relative_to(modules_dir).as_posix()
        if path.is_symlink():
            continue
        archive_name = 'lib/modules/' + kernel_release + '/' + relative
        if path.is_dir():
            entries.append((archive_name, stat.S_IFDIR | 0o755, b''))
        elif path.is_file():
            entries.append((archive_name, stat.S_IFREG | 0o644, path.read_bytes()))
    fsck_files = collect_fsck_tools(rootfs)
    for archive_name, data in sorted(fsck_files.items()):
        entries.append((archive_name, stat.S_IFREG | 0o755, data))
    if firmware_dir:
        firmware_dir = Path(firmware_dir)
        require(firmware_dir.is_dir(), 'Firmware directory missing')
        fw_dirs = set()
        for path in sorted(firmware_dir.rglob('*')):
            if path.is_file():
                rel = path.relative_to(firmware_dir).as_posix()
                full = 'lib/firmware/' + rel
                parts = full.split('/')[:-1]
                for i in range(2, len(parts) + 1):
                    d = '/'.join(parts[:i])
                    if d not in fw_dirs:
                        fw_dirs.add(d)
                        entries.append((d, stat.S_IFDIR | 0o755, b''))
                entries.append((full, stat.S_IFREG | 0o644, path.read_bytes()))
    if ssh_pubkey:
        require(ssh_pubkey.endswith(b'\n'), 'SSH public key must end with a newline')
        require(ssh_pubkey.count(b'\n') == 1, 'SSH public key must be a single line')
        entries.append(('etc/j716f-admin-key', stat.S_IFREG | 0o644, ssh_pubkey))
    entries.append(('etc/j716f-kernel-release', stat.S_IFREG | 0o644, (kernel_release + '\n').encode()))
    entries.append(('etc/j716f-disk-root-uuid', stat.S_IFREG | 0o644, (uuid_text + '\n').encode()))
    entries.append(('etc/j716f-disk-root-bytes', stat.S_IFREG | 0o644, (str(root_bytes) + '\n').encode()))
    entries.append(('etc/j716f-disk-kernel-sha256', stat.S_IFREG | 0o644, (sha(kernel_bytes) + '\n').encode()))
    entries.append(('etc/j716f-disk-root-marker', stat.S_IFREG | 0o644, (marker + '\n').encode()))
    # Reject duplicate archive paths and keep deterministic order.
    names = [name for name, _, _ in entries]
    require(len(names) == len(set(names)), 'Duplicate initramfs path')
    entries.sort(key=lambda item: item[0])
    archive = cpio_newc(entries)
    ramdisk = gzip.compress(archive, compresslevel=9, mtime=0)
    return {'ramdisk': ramdisk, 'archive': archive, 'kernel': kernel_bytes, 'dtb': dtb_bytes,
            'fsck': fsck_files, 'applets': applets, 'applet_check': applet_check,
            'entries': names}


def build_boot_image(kernel, dtb, ramdisk, stock, cmdline):
    with tempfile.TemporaryDirectory(prefix='j716f-arch-') as temporary:
        work = Path(temporary)
        for name, data in (('Image', kernel), ('board.dtb', dtb), ('ramdisk.gz', ramdisk)):
            (work / name).write_bytes(data)
        image = work / 'boot.img'
        subprocess.run([sys.executable, str(ROOT / 'mkbootimg-aosp/mkbootimg.py'),
                        '--kernel', str(work / 'Image'), '--ramdisk', str(work / 'ramdisk.gz'),
                        '--dtb', str(work / 'board.dtb'), '--base', '0',
                        '--kernel_offset', str(stock['kernel_addr']),
                        '--ramdisk_offset', str(stock['ramdisk_addr']),
                        '--second_offset', str(stock['second_addr']),
                        '--tags_offset', str(stock['tags_addr']),
                        '--dtb_offset', str(stock['dtb_addr']),
                        '--pagesize', str(stock['page']), '--header_version', '2',
                        '--board', stock['board'], '--cmdline', cmdline, '-o', str(image)], check=True)
        contents = bytearray(image.read_bytes())
    struct.pack_into('<I', contents, 44, stock['os_version'])
    if len(contents) > BOOT_PARTITION_BYTES:
        raise BuildError('Boot image is %d bytes, exceeding the %d byte boot partition' %
                         (len(contents), BOOT_PARTITION_BYTES))
    return bytes(contents)


def load_helpers():
    spec = importlib.util.spec_from_file_location('boot_helpers', ROOT / 'tools/add-boot-bluetooth-firmware.py')
    helpers = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helpers)
    return helpers


def verify_image(contents, kernel, dtb, ramdisk, cmdline, stock):
    helpers = load_helpers()
    parsed = helpers.boot_image(contents)
    require(parsed['kernel'] == kernel and parsed['dtb'] == dtb and parsed['ramdisk'] == ramdisk,
            'Built boot image payload mismatch')
    require(parsed['cmdline'] == cmdline, 'Built boot image cmdline mismatch')
    require(parsed['os_version'] == stock['os_version'], 'OS version word not preserved')
    require(parsed['board'] == stock['board'], 'Board name not preserved')
    require(parsed['kernel_addr'] == stock['kernel_addr'] and parsed['ramdisk_addr'] == stock['ramdisk_addr']
            and parsed['tags_addr'] == stock['tags_addr'] and parsed['dtb_addr'] == stock['dtb_addr'],
            'Load addresses changed')
    entries = helpers.cpio_entries(gzip.decompress(ramdisk))
    names = {entry['name'] for entry in entries}
    return parsed, names


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kernel', required=True, type=Path)
    parser.add_argument('--dtb', required=True, type=Path)
    parser.add_argument('--stock-boot', type=Path, default=None,
                        help='Optional stock TB-J716F boot image used only for its Android v2 header; synthesized defaults are used when omitted')
    parser.add_argument('--kernel-release', required=True)
    parser.add_argument('--modules-dir', required=True, type=Path)
    parser.add_argument('--rootfs', required=True, type=Path)
    parser.add_argument('--busybox', required=True, type=Path)
    parser.add_argument('--uuid', required=True)
    parser.add_argument('--root-bytes', type=int, default=116237611008)
    parser.add_argument('--marker', default='arch-j716f-v1')
    parser.add_argument('--cmdline', default=DEFAULT_CMDLINE)
    parser.add_argument('--firmware-dir', type=Path, default=None)
    parser.add_argument('--ssh-pubkey', type=Path, default=None,
                        help='Optional single-line SSH public key injected into root and alarm authorized_keys')
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists():
        parser.error('Output must be new')
    stock = parse_stock_boot(args.stock_boot.read_bytes()) if args.stock_boot else dict(DEFAULT_STOCK_HEADER)
    init_script = (ROOT / 'configs/initramfs/mainline-arch-disk-init').read_bytes()
    mount_script = (ROOT / 'configs/initramfs/mainline-arch-mount-disk-root').read_bytes()
    ssh_pubkey = args.ssh_pubkey.read_bytes() if args.ssh_pubkey else None
    subprocess.run(['sh', '-n'], input=init_script, check=True)
    subprocess.run(['sh', '-n'], input=mount_script, check=True)
    built = build_initramfs(args.kernel, args.dtb, args.kernel_release, args.modules_dir,
                            args.rootfs, args.busybox, args.uuid, args.root_bytes,
                            args.marker, args.cmdline, init_script, mount_script,
                            args.firmware_dir, ssh_pubkey)
    contents = build_boot_image(built['kernel'], built['dtb'], built['ramdisk'], stock, args.cmdline)
    parsed, names = verify_image(contents, built['kernel'], built['dtb'], built['ramdisk'],
                                 args.cmdline, stock)
    required = {'init', 'bin/mainline-arch-mount-disk-root', 'bin/busybox', 'bin/nb7vpq904m.ko',
                'etc/j716f-kernel-release', 'etc/j716f-disk-root-uuid', 'etc/j716f-disk-root-bytes',
                'etc/j716f-disk-kernel-sha256', 'etc/j716f-disk-root-marker'}
    require(required <= names, 'Initramfs is missing required entries: ' + ', '.join(sorted(required - names)))
    require(any(name.startswith('lib/modules/' + args.kernel_release + '/kernel/') for name in names),
            'Initramfs has no kernel modules')
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open('xb') as stream:
        stream.write(contents)
    manifest = {
        'purpose': 'Arch Linux ARM on TB-J716F (ext4 root in userdata)',
        'kernel_release': args.kernel_release, 'marker': args.marker,
        'filesystem_uuid': str(args.uuid).strip(), 'root_partition_bytes': args.root_bytes,
        'bytes': len(contents), 'sha256': sha(contents),
        'kernel_sha256': sha(built['kernel']), 'dtb_sha256': sha(built['dtb']),
        'ramdisk_sha256': sha(built['ramdisk']), 'cmdline': args.cmdline,
        'stock_boot_sha256': sha(args.stock_boot.read_bytes()) if args.stock_boot else None,
        'stock_header_synthesized': args.stock_boot is None,
        'stock_os_version_word_preserved': stock['os_version'],
        'load_addresses': {'kernel': hex(stock['kernel_addr']), 'ramdisk': hex(stock['ramdisk_addr']),
                          'tags': hex(stock['tags_addr']), 'dtb': hex(stock['dtb_addr'])},
        'fsck_bundle': {path.rsplit('/', 1)[1]: sha(data) for path, data in sorted(built['fsck'].items())},
        'applet_check': built['applet_check'], 'initramfs_entry_count': len(names),
        'ssh_pubkey_included': ssh_pubkey is not None,
        'ssh_pubkey_sha256': sha(ssh_pubkey) if ssh_pubkey else None,
        'internal_storage_auto_mounted': False, 'partition_merge_helper_included': False,
        'hardware_boot_verified': False, 'device_accessed_during_build': False}
    args.output.with_suffix('.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps(manifest, indent=2))


if __name__ == '__main__':
    main()
