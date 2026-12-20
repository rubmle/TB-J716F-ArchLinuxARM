#!/usr/bin/env python3
"""Prepare the Arch Linux ARM rootfs tree for TB-J716F (run in the build container).

Removes the generic linux-aarch64 kernel package and its files, installs the
J716F kernel modules, writes fstab/marker/hostname, sets the alarm password,
installs the USB network service and the first-boot resize service. Idempotent.
Never touches a device or any block device.
"""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import uuid


DEFAULT_KERNEL_RELEASE = '7.4.0-rc2-j716f-dirty'
MARKER = 'arch-j716f-v1'


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def run(args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def chroot(rootfs, args, **kwargs):
    kwargs.setdefault('check', True)
    return subprocess.run(['chroot', str(rootfs)] + [str(a) for a in args], **kwargs)


def load_or_create_uuid(uuid_file, explicit):
    if explicit:
        value = explicit.strip()
    elif uuid_file.exists():
        value = uuid_file.read_text().strip()
    else:
        value = str(uuid.uuid4())
        uuid_file.parent.mkdir(parents=True, exist_ok=True)
        uuid_file.write_text(value + '\n')
    require(len(value) == 36 and all(c in '0123456789abcdef-' for c in value), 'Invalid UUID: ' + value)
    uuid_file.parent.mkdir(parents=True, exist_ok=True)
    uuid_file.write_text(value + '\n')
    return value


def read_password(args):
    if args.password_env in os.environ:
        value = os.environ[args.password_env]
    elif args.password_file:
        value = Path(args.password_file).read_text().strip()
    elif not sys.stdin.isatty():
        value = sys.stdin.readline().strip()
    else:
        raise SystemExit('No password: set ' + args.password_env + ', use --password-file or pipe it on stdin')
    require(len(value) >= 8, 'alarm password must be at least 8 characters')
    return value


def remove_generic_kernel(rootfs):
    removed = []
    installed = chroot(rootfs, ['/usr/bin/pacman', '-Q', 'linux-aarch64'], capture_output=True, text=True, check=False)
    if installed.returncode == 0:
        chroot(rootfs, ['/usr/bin/pacman', '-R', '--noconfirm', 'linux-aarch64'])
        removed.append('package:linux-aarch64')
    for name in ('Image', 'Image.gz', 'initramfs-linux.img', 'initramfs-linux-fallback.img', 'dtbs'):
        path = rootfs / 'boot' / name
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
            removed.append('/boot/' + name)
        elif path.exists() or path.is_symlink():
            path.unlink()
            removed.append('/boot/' + name)
    preset = rootfs / 'etc/mkinitcpio.d/linux-aarch64.preset'
    if preset.exists() or preset.is_symlink():
        preset.unlink()
        removed.append('/etc/mkinitcpio.d/linux-aarch64.preset')
    modules = rootfs / 'usr/lib/modules'
    for entry in modules.iterdir():
        if entry.name == 'modules-tmp':
            continue
        if entry.is_dir() and entry.name.endswith('-ARCH'):
            shutil.rmtree(entry)
            removed.append('/usr/lib/modules/' + entry.name)
    return removed


def install_modules(rootfs, kernel_release):
    modules_root = rootfs / 'usr/lib/modules'
    staging = modules_root / 'modules-tmp' / kernel_release
    target = modules_root / kernel_release
    require(staging.is_dir(), 'Missing staged modules directory: ' + str(staging))
    for link in (staging / 'build', staging / 'source'):
        if link.is_symlink() or link.exists():
            link.unlink()
    if target.exists():
        shutil.rmtree(target)
    staging.rename(target)
    leftover = modules_root / 'modules-tmp'
    if leftover.exists():
        shutil.rmtree(leftover)
    links = [path.name for path in target.iterdir() if path.is_symlink()]
    require(not links, 'Module directory still has symlinks: ' + ', '.join(links))
    return str(target)


def install_kernel_files(rootfs, kernel_release, kernel_source, dtb_source):
    boot = rootfs / 'boot'
    boot.mkdir(parents=True, exist_ok=True)
    kernel_dest = boot / ('Image-' + kernel_release)
    if kernel_source.read_bytes() != (kernel_dest.read_bytes() if kernel_dest.is_file() else b''):
        shutil.copyfile(kernel_source, kernel_dest)
    dtb_dest = boot / 'sm8250-lenovo-j716f.dtb'
    if dtb_source.read_bytes() != (dtb_dest.read_bytes() if dtb_dest.is_file() else b''):
        shutil.copyfile(dtb_source, dtb_dest)
    for path in boot.iterdir():
        if path.name in ('Image-' + kernel_release, 'sm8250-lenovo-j716f.dtb', 'lost+found'):
            continue
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path)
        elif path.exists() or path.is_symlink():
            path.unlink()
    return kernel_dest


def write_config(rootfs, uuid_text, marker, hostname):
    (rootfs / 'etc/fstab').write_text('\n'.join([
        '# Static information about the filesystems.',
        '# <file system> <dir> <type> <options> <dump> <pass>',
        'UUID=%s / ext4 rw,errors=remount-ro 0 1' % uuid_text,
        '']) + '\n')
    (rootfs / 'etc/j716f-disk-desktop').write_text(marker + '\n')
    (rootfs / 'etc/hostname').write_text(hostname + '\n')


def set_alarm_password(rootfs, password):
    chroot(rootfs, ['/usr/bin/chpasswd'], input=('alarm:' + password + '\n').encode())


def install_usb_network(rootfs, repo, busybox_source):
    source = repo / 'configs/ubuntu/usb-network'
    require(source.is_dir(), 'Missing usb-network configs in repo: ' + str(source))
    dest_bin = rootfs / 'usr/local/sbin/j716f-usb-network'
    dest_bin.parent.mkdir(parents=True, exist_ok=True)
    text = (source / 'j716f-usb-network').read_text()
    text = text.replace('/usr/bin/busybox-static', '/usr/local/lib/j716f/busybox')
    text = text.replace('/etc/j716f-usb-udhcpd.conf', '/etc/j716f-usb-udhcpd.conf')
    dest_bin.write_text(text)
    dest_bin.chmod(0o755)
    busybox_dest = rootfs / 'usr/local/lib/j716f/busybox'
    busybox_dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(busybox_source, busybox_dest)
    busybox_dest.chmod(0o755)
    shutil.copyfile(source / 'j716f-usb-udhcpd.conf', rootfs / 'etc/j716f-usb-udhcpd.conf')
    unit = rootfs / 'etc/systemd/system/j716f-usb-network.service'
    shutil.copyfile(source / 'j716f-usb-network.service', unit)
    wants = rootfs / 'etc/systemd/system/multi-user.target.wants'
    wants.mkdir(parents=True, exist_ok=True)
    link = wants / 'j716f-usb-network.service'
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to('/etc/systemd/system/j716f-usb-network.service')
    return {'script': str(dest_bin), 'busybox': str(busybox_dest), 'unit': str(unit)}


FIRST_BOOT = '''#!/bin/sh
# First-boot: grow the Arch ext4 filesystem to the full userdata partition.
# Runs only inside the flashed Arch system; never formats or repartitions.
set -eu
bb() { /bin/busybox "$@"; }
state=/var/lib/j716f-first-boot
[ -f "$state/complete" ] && exit 0
if [ -f /proc/device-tree/compatible ] && /bin/grep -aq lenovo,j716f /proc/device-tree/compatible; then :; else echo "not a J716F; refusing" >&2; exit 1; fi
source=$(/usr/bin/findmnt -nro SOURCE /)
[ -n "$source" ] || { echo "cannot determine root source" >&2; exit 1; }
fstype=$(/usr/bin/findmnt -nro FSTYPE /)
[ "$fstype" = ext4 ] || { echo "root is not ext4: $fstype" >&2; exit 1; }
name=${source##*/}
uevent=/sys/class/block/$name/uevent
[ -r "$uevent" ] && /bin/grep -qx PARTNAME=userdata "$uevent" || { echo "root is not userdata: $source" >&2; exit 1; }
bytes=$(( $(cat /sys/class/block/$name/size) * 512 ))
case "$bytes" in 116237611008|124827545600) ;; *) echo "unreviewed userdata capacity: $bytes" >&2; exit 1 ;; esac
mkdir -p "$state"
/usr/sbin/resize2fs "$source"
/bin/sync
/bin/date -u +%Y-%m-%dT%H:%M:%SZ > "$state/complete"
echo "j716f-first-boot: resized $source to $bytes bytes"
'''

FIRST_BOOT_UNIT = '''[Unit]
Description=Grow Arch root filesystem to the userdata partition size
After=local-fs.target
ConditionPathExists=!/var/lib/j716f-first-boot/complete

[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/sbin/j716f-first-boot

[Install]
WantedBy=multi-user.target
'''


def install_first_boot(rootfs, busybox_source):
    # The first-boot script uses /bin/busybox; Arch does not ship BusyBox by default.
    busybox_dest = rootfs / 'bin/busybox'
    if not busybox_dest.exists() and not busybox_dest.is_symlink():
        shutil.copyfile(busybox_source, busybox_dest)
        busybox_dest.chmod(0o755)
    script = rootfs / 'usr/local/sbin/j716f-first-boot'
    script.parent.mkdir(parents=True, exist_ok=True)
    script.write_text(FIRST_BOOT)
    script.chmod(0o755)
    unit = rootfs / 'etc/systemd/system/j716f-first-boot.service'
    unit.write_text(FIRST_BOOT_UNIT)
    wants = rootfs / 'etc/systemd/system/multi-user.target.wants'
    wants.mkdir(parents=True, exist_ok=True)
    link = wants / 'j716f-first-boot.service'
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to('/etc/systemd/system/j716f-first-boot.service')
    return {'script': str(script), 'unit': str(unit)}


REQUIRED_FIRMWARE = (
    'qcom/sm8250/LENOVO/J716F/adsp.mdt',
    'qcom/sm8250/LENOVO/J716F/cdsp.mdt',
    'qcom/sm8250/LENOVO/J716F/slpi.mdt',
    'qcom/sm8250/LENOVO/J716F/venus.mdt',
    'qca/htnv20.bin',
    'qca/htbtfw20.tlv',
    'ath11k/QCA6390/hw2.0/amss.bin',
    'ath11k/QCA6390/hw2.0/m3.bin',
    'ath11k/QCA6390/hw2.0/board-2.bin',
)

# Accepted on-device names for the firmware loaded from the initramfs
# (the boot image stores adsp.mbn/cdsp.mbn/slpi.mbn/venus.bin).
FIRMWARE_ALIASES = {
    'qcom/sm8250/LENOVO/J716F/adsp.mdt': ('qcom/sm8250/LENOVO/J716F/adsp.mbn',),
    'qcom/sm8250/LENOVO/J716F/cdsp.mdt': ('qcom/sm8250/LENOVO/J716F/cdsp.mbn',),
    'qcom/sm8250/LENOVO/J716F/slpi.mdt': ('qcom/sm8250/LENOVO/J716F/slpi.mbn',),
    'qcom/sm8250/LENOVO/J716F/venus.mdt': ('qcom/sm8250/LENOVO/J716F/venus.bin',),
}


def check_firmware(rootfs):
    fw = rootfs / 'usr/lib/firmware'
    missing = []
    for name in REQUIRED_FIRMWARE:
        if (fw / name).is_file():
            continue
        if any((fw / alias).is_file() for alias in FIRMWARE_ALIASES.get(name, ())):
            continue
        missing.append(name)
    a650 = sorted(str(path.relative_to(fw)) for path in fw.rglob('*') if path.is_file() and 'a650' in path.name)
    return {'missing': missing, 'a650_present': a650}


def cleanup(rootfs):
    removed = []
    cache = rootfs / 'var/cache/pacman/pkg'
    if cache.is_dir():
        for path in cache.iterdir():
            if path.is_file():
                path.unlink()
                removed.append(str(path.relative_to(rootfs)))
    tmp = rootfs / 'tmp'
    if tmp.is_dir() and not tmp.is_symlink():
        for path in tmp.iterdir():
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
    # The image builder requires runtime directories to be empty; devtmpfs,
    # proc, sysfs and tmpfs are mounted by the kernel/systemd at boot. Arch
    # tarballs may ship e.g. /dev/null, so clear anything left behind.
    for name in ('dev', 'proc', 'sys', 'run'):
        directory = rootfs / name
        if not directory.is_dir() or directory.is_symlink():
            continue
        for path in directory.iterdir():
            if path.is_dir() and not path.is_symlink():
                shutil.rmtree(path)
            else:
                path.unlink()
            removed.append(str(path.relative_to(rootfs)))
    return removed


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--rootfs', type=Path, default=Path('/root/rootfs'))
    parser.add_argument('--busybox', type=Path, default=Path('/root/bbx/usr/bin/busybox'))
    parser.add_argument('--repo', type=Path, default=Path('/root/arch-repo'))
    parser.add_argument('--kernel-release', default=DEFAULT_KERNEL_RELEASE)
    parser.add_argument('--kernel-source', type=Path, default=Path('/root/out/Image'))
    parser.add_argument('--dtb-source', type=Path, default=Path('/root/out/sm8250-lenovo-j716f.dtb'))
    parser.add_argument('--uuid-file', type=Path, default=Path('/root/arch-build/root-uuid'))
    parser.add_argument('--uuid', default=None)
    parser.add_argument('--marker', default=MARKER)
    parser.add_argument('--hostname', default='j716f-arch')
    parser.add_argument('--password-env', default='J716F_ARCH_USER_PASSWORD')
    parser.add_argument('--password-file', type=Path, default=None)
    parser.add_argument('--report', type=Path, default=Path('/root/arch-build/rootfs-prepare.json'))
    parser.add_argument('--strict-firmware', action='store_true',
                        help='Fail when required device firmware is missing (default: warn only)')
    args = parser.parse_args()
    rootfs = args.rootfs.resolve(strict=True)
    os_release = (rootfs / 'etc/os-release').read_text()
    require('ID=archarm' in os_release or 'Arch Linux ARM' in os_release, 'Not an Arch Linux ARM rootfs')
    require(args.kernel_source.is_file() and args.dtb_source.is_file(), 'Missing kernel or DTB source')
    uuid_text = load_or_create_uuid(args.uuid_file, args.uuid)
    password = read_password(args)
    removed_generic = remove_generic_kernel(rootfs)
    modules_target = install_modules(rootfs, args.kernel_release)
    kernel_dest = install_kernel_files(rootfs, args.kernel_release, args.kernel_source, args.dtb_source)
    write_config(rootfs, uuid_text, args.marker, args.hostname)
    set_alarm_password(rootfs, password)
    usb = install_usb_network(rootfs, args.repo, args.busybox)
    first_boot = install_first_boot(rootfs, args.busybox)
    firmware = check_firmware(rootfs)
    if firmware['missing']:
        message = 'Missing firmware (Wi-Fi/Bluetooth/DSP will not work): ' + ', '.join(firmware['missing'])
        if args.strict_firmware:
            require(False, message)
        print('WARNING: ' + message, file=sys.stderr)
    cleaned = cleanup(rootfs)
    report = {
        'rootfs': str(rootfs), 'filesystem_uuid': uuid_text, 'marker': args.marker,
        'hostname': args.hostname, 'kernel_release': args.kernel_release,
        'removed_generic_kernel': removed_generic, 'modules': modules_target,
        'kernel_staged': str(kernel_dest), 'usb_network': usb, 'first_boot': first_boot,
        'firmware': firmware, 'cleaned_files': cleaned,
        'ssh_host_keys_present': bool(list((rootfs / 'etc/ssh').glob('ssh_host_*'))),
        'machine_id_bytes': (rootfs / 'etc/machine-id').stat().st_size if (rootfs / 'etc/machine-id').exists() else 0,
        'device_accessed': False}
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
