#!/usr/bin/env python3
"""Create a clean ext4 (and optional Android sparse) image from the prepared
Arch rootfs tree, preserving ownership, modes, symlinks and extended attributes.
Runs in the build container; never touches a device or block device."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile


KEY_FILES = (
    'etc/fstab',
    'etc/j716f-disk-desktop',
    'etc/hostname',
    'etc/systemd/system/j716f-usb-network.service',
    'etc/systemd/system/j716f-first-boot.service',
    'usr/local/sbin/j716f-usb-network',
    'usr/local/sbin/j716f-first-boot',
    'usr/local/lib/j716f/busybox',
    'bin/busybox',
)


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as stream:
        for chunk in iter(lambda: stream.read(4 * 1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def unmount_runtime(rootfs):
    mounted = []
    for line in Path('/proc/mounts').read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].startswith(str(rootfs) + '/'):
            mounted.append(parts[1])
    for target in sorted(mounted, key=len, reverse=True):
        subprocess.run(['umount', target], check=True)
    return mounted


def check_runtime_dirs_empty(rootfs):
    problems = []
    for name in ('dev', 'proc', 'sys', 'run'):
        directory = rootfs / name
        if not directory.is_dir() or directory.is_symlink():
            problems.append('/' + name + ' is not a directory')
            continue
        leftovers = sorted(p.name for p in directory.iterdir())
        if leftovers:
            problems.append('/' + name + ' not empty: ' + ', '.join(leftovers[:10]))
    return problems


def capture_xattrs(rootfs):
    items = []
    for directory in ('usr', 'etc', 'bin', 'sbin', 'lib', 'opt', 'var', 'root', 'home', 'srv'):
        base = rootfs / directory
        if not base.exists():
            continue
        for current, dirs, files in os.walk(base, followlinks=False):
            for name in dirs + files:
                path = Path(current) / name
                try:
                    names = os.listxattr(path, follow_symlinks=False)
                except OSError:
                    continue
                if not names:
                    continue
                relative = path.relative_to(rootfs).as_posix()
                values = {}
                for attr in names:
                    try:
                        values[attr] = base64.b64encode(os.getxattr(path, attr, follow_symlinks=False)).decode('ascii')
                    except OSError:
                        pass
                if values:
                    items.append({'path': relative, 'attrs': values})
    return items


def apply_xattrs(image, items):
    applied = []
    with tempfile.TemporaryDirectory(prefix='j716f-ea-') as temporary:
        for index, item in enumerate(items):
            for attr, value in sorted(item['attrs'].items()):
                if attr.startswith('system.'):
                    continue
                raw = base64.b64decode(value)
                payload = Path(temporary) / str(index)
                payload.write_bytes(raw)
                escaped = item['path'].replace('\\', '\\\\')
                command = 'ea_set -f %s /%s %s' % (payload, escaped, attr)
                result = subprocess.run(['debugfs', '-w', '-R', command, str(image)],
                                        capture_output=True, text=True)
                require(result.returncode == 0 and 'error' not in result.stderr.lower(),
                        'debugfs ea_set failed for %s %s: %s' % (item['path'], attr, result.stderr.strip()))
                applied.append(item['path'] + ' ' + attr)
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, default=Path('/root/rootfs'))
    parser.add_argument('--uuid', required=True)
    parser.add_argument('--size-gib', type=int, default=6)
    parser.add_argument('--label', default='j716f-arch')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--sparse-output', type=Path, default=None)
    parser.add_argument('--marker', default='arch-j716f-v1')
    parser.add_argument('--kernel-release', default='7.4.0-rc2-j716f-dirty')
    parser.add_argument('--keep-mounted', action='store_true')
    args = parser.parse_args()
    rootfs = args.rootfs.resolve(strict=True)
    require(args.output.parent.is_dir(), 'Output directory missing: ' + str(args.output.parent))
    require(not args.output.exists(), 'Output already exists: ' + str(args.output))
    mounted = unmount_runtime(rootfs)
    problems = check_runtime_dirs_empty(rootfs)
    require(not problems, 'Rootfs runtime directories not clean: ' + '; '.join(problems))
    fstab = (rootfs / 'etc/fstab').read_text()
    require(('UUID=' + args.uuid) in fstab, 'fstab UUID does not match --uuid')
    require((rootfs / 'etc/j716f-disk-desktop').read_text().strip() == args.marker, 'Rootfs marker mismatch')
    kernel = rootfs / 'boot' / ('Image-' + args.kernel_release)
    require(kernel.is_file(), 'Missing ' + str(kernel))
    require((rootfs / 'usr/lib/modules' / args.kernel_release).is_dir(), 'Missing matching modules')
    require(not list((rootfs / 'etc/ssh').glob('ssh_host_*')), 'Rootfs contains SSH host keys')
    mid = rootfs / 'etc/machine-id'
    require((not mid.exists()) or mid.stat().st_size == 0, 'Rootfs contains a fixed machine-id')
    require(shutil.which('mke2fs') and shutil.which('e2fsck') and shutil.which('debugfs'), 'Missing e2fsprogs tools')
    require(not list((rootfs / 'proc').iterdir()) and not list((rootfs / 'sys').iterdir()), 'proc/sys not empty')
    xattrs = capture_xattrs(rootfs)
    size = args.size_gib * 1024 ** 3
    used = sum(p.stat().st_size for p in rootfs.rglob('*') if p.is_file() and not p.is_symlink())
    require(size > used * 2 + 256 * 1024 ** 2, 'Image size too small for rootfs (%d bytes used)' % used)
    with args.output.open('xb') as stream:
        stream.truncate(size)
    subprocess.run(['mke2fs', '-q', '-F', '-t', 'ext4', '-b', '4096', '-m', '1',
                    '-L', args.label, '-U', args.uuid,
                    '-E', 'lazy_itable_init=0,lazy_journal_init=0',
                    '-d', str(rootfs), str(args.output)], check=True)
    applied = apply_xattrs(args.output, xattrs)
    subprocess.run(['e2fsck', '-f', '-n', str(args.output)], check=True)
    subprocess.run(['tune2fs', '-l', str(args.output)], check=True, stdout=subprocess.DEVNULL)
    sparse_info = None
    if args.sparse_output:
        require(not args.sparse_output.exists(), 'Sparse output already exists')
        require(shutil.which('img2simg'), 'img2simg is not installed')
        subprocess.run(['img2simg', str(args.output), str(args.sparse_output), '4096'], check=True)
        sparse_info = {'path': str(args.sparse_output), 'bytes': args.sparse_output.stat().st_size,
                       'sha256': sha256_file(args.sparse_output)}
    key = {}
    for name in list(KEY_FILES) + ['boot/Image-' + args.kernel_release, 'boot/sm8250-lenovo-j716f.dtb']:
        path = rootfs / name
        if path.is_file():
            key[name] = {'bytes': path.stat().st_size, 'sha256': sha256_file(path)}
        else:
            key[name] = None
    manifest = {
        'format': 'ext4', 'label': args.label, 'uuid': args.uuid,
        'expanded_bytes': size, 'size_gib': args.size_gib,
        'filesystem_check': 'e2fsck -f -n clean',
        'key_files': key, 'xattrs_captured': xattrs, 'xattrs_applied': applied,
        'sparse': sparse_info, 'rootfs_tree_bytes': used,
        'unmounted_runtime_mounts': mounted,
        'root_partition_bytes_expected': 116237611008,
        'first_boot_resize_expected': True,
        'actual_clean_install_tested': False, 'device_accessed': False,
    }
    args.output.with_suffix(args.output.suffix + '.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(json.dumps({'expanded_bytes': size, 'sha256': sha256_file(args.output),
                      'sparse': sparse_info, 'xattrs_applied': applied}, indent=2))


if __name__ == '__main__':
    main()
