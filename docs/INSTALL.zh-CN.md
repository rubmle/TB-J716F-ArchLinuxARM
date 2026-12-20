# 安装 Arch Linux ARM（Lenovo TB-J716F）

## 0. 适用范围与风险

- 适用：Lenovo TB-J716F（小新 Pad Pro 2021，128GB，SM8250-AC），bootloader 已解锁，A/B 分区布局正常。
- 支持原厂 userdata 容量 `116237611008` 字节或已合并后的 `124827545600` 字节；其他容量会被挂载脚本拒绝。
- 本流程**不合并** super/userdata、不改 GPT；只写 userdata 与启动相关分区。原 Android 系统与用户数据会被清除；恢复 Android 需原厂恢复包/EDL。
- 刷机前请自行备份 `boot_a`、`boot_b`、`recovery_a`、`recovery_b`、`dtbo_a`、`dtbo_b`、`vbmeta_a`、`vbmeta_b`、`misc` 与 GPT，并确认 EDL/QPST 恢复可用。风险自负。

## 1. 需要的文件

从本仓库 Releases 下载：

- `boot-arch-j716f-public.img`
- `Image-7.4.0-rc2-j716f-dirty`
- `sm8250-lenovo-j716f.dtb`
- `modules-7.4.0-rc2-j716f-dirty.tar.gz`
- `boot-arch-j716f-public.manifest.json`、`SHA256SUMS`

自行生成（文件因设备/授权原因不随仓库分发）：

- `dtbo-noop.img`：用上游仓库的 `tools/project/make-mainline-dtbo.py` 和**你自己设备备份的**原厂 dtbo、发布 DTB 生成：
  ```sh
  python3 make-mainline-dtbo.py --stock-dtbo stock-dtbo_a.img \
      --mainline-dtb sm8250-lenovo-j716f.dtb --output dtbo-noop.img
  ```
- `vbmeta-disable.img`：用 `avbtool` 生成关闭校验的 vbmeta：
  ```sh
  python3 avbtool make_vbmeta_image --flags 2 --padding_size 65536 --output vbmeta-disable.img
  ```
  （也可使用你自己已验证的关闭校验 vbmeta。）
- `arch-rootfs.ext4` / `arch-rootfs.sparse.img`：见第 2 节。

## 2. 准备 Arch rootfs

建议在 Linux x86_64 上操作，并开启 aarch64 binfmt（`qemu-user-static` + `binfmt-support`），因为 `prepare-arch-rootfs.py` 需要在 chroot 里调用 aarch64 的 pacman/chpasswd。

1. 下载 Arch Linux ARM aarch64 tarball（`ArchLinuxARM-aarch64-latest.tar.gz`）并以 root 解压到 `rootfs/`。
2. 准备一个 aarch64 静态 BusyBox（例如 Arch 的 `busybox` 包里的 `/usr/bin/busybox`，或 `busybox-static`）。
3. 放入发布包里的模块：
   ```sh
   mkdir -p rootfs/usr/lib/modules/modules-tmp
   tar -xzf modules-7.4.0-rc2-j716f-dirty.tar.gz -C rootfs/usr/lib/modules/modules-tmp
   # 结果应为 rootfs/usr/lib/modules/modules-tmp/7.4.0-rc2-j716f-dirty/
   ```
4. 禁用通用内核、写 fstab/marker、设置 alarm 密码、安装 USB 网络与首启扩容服务：
   ```sh
   export J716F_ARCH_USER_PASSWORD='至少 8 位的密码'
   python3 tools/project/prepare-arch-rootfs.py \
     --rootfs rootfs --busybox /path/to/busybox --repo . \
     --kernel-source Image-7.4.0-rc2-j716f-dirty \
     --dtb-source sm8250-lenovo-j716f.dtb \
     --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 \
     --marker arch-j716f-v1
   ```
   > 发布镜像的 initramfs 固定校验 UUID `7c50d9ae-517a-49b2-bfb6-1a4938470980` 与内核 SHA；请使用上面给出的 UUID。若改 UUID，需要自建 boot 镜像（见 BUILD）。
5. 生成 ext4 与 Android sparse 镜像：
   ```sh
   python3 tools/project/make-arch-rootfs-image.py --rootfs rootfs \
     --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --size-gib 6 \
     --output arch-rootfs.ext4 --sparse-output arch-rootfs.sparse.img
   ```
6. 建议在 rootfs 的 `/usr/lib/firmware/qcom/sm8250/LENOVO/J716F/` 中把 `venus.mdt` 复制为 `venus.bin`（Venus 驱动在 rootfs 挂载后才加载，需要该文件）；并确认 rootfs 带有 `linux-firmware`（CS35L41 等后期固件）。发布镜像已内嵌启动早期需要的固件。

## 3. 刷机

进入 bootloader fastboot（Android 可用的执行 `adb reboot bootloader`，否则按机型按键组合），确认 `fastboot devices`。示例（Windows 命令前加 `fastboot.exe`；Linux 可能需要 sudo/udev 权限）：

```sh
fastboot getvar current-slot
fastboot flash userdata arch-rootfs.sparse.img
fastboot flash dtbo_a dtbo-noop.img
fastboot flash dtbo_b dtbo-noop.img
fastboot flash vbmeta_a vbmeta-disable.img
fastboot flash vbmeta_b vbmeta-disable.img
fastboot flash boot_a boot-arch-j716f-public.img
fastboot flash boot_b boot-arch-j716f-public.img
fastboot flash recovery_a boot-arch-j716f-public.img
fastboot flash recovery_b boot-arch-j716f-public.img
fastboot --set-active=a
fastboot reboot
```

- 大镜像可加 `-S 64M`（如 `fastboot -S 64M flash userdata ...`）。
- `userdata` 请刷 sparse 镜像（`arch-rootfs.sparse.img`），不是 ext4 压缩包。
- 若中途失败，保留 fastboot 界面并记录错误；可用原厂备份恢复。

## 4. 首次启动与登录

- 屏幕进入 tty1 登录提示符；USB 网卡为 `172.16.30.1/25`（主机端 `172.16.30.2`），可 `ssh alarm@172.16.30.1`（密码为第 2 步设置的密码）。
- 首启的 `j716f-first-boot.service` 会把 ext4 扩到 userdata 全容量。
- 发布镜像默认**不含**任何公钥；如需 root/免密登录，请用 `--ssh-pubkey 你的公钥.pub` 重打 boot 镜像，或在 rootfs 中自行写入 `authorized_keys`。

## 5. 安装后可选步骤（Wi‑Fi、音频、蓝牙）

- 联网与安装工具：`pacman -S iwd iw bluez bluez-utils alsa-utils wireless-regdb`，`systemctl enable --now iwd`；`systemctl enable --now bluetooth`。
- 连接 Wi‑Fi：`iwctl station wlan0 connect "SSID"`（按提示输入密码）。
- 音频路由：把 `configs/audio/j716f-audio-mixer` 安装到 `/usr/local/sbin/`（chmod 755），`configs/audio/j716f-audio-mixer.service` 安装到 `/etc/systemd/system/`，然后 `systemctl daemon-reload && systemctl enable --now j716f-audio-mixer`。
- 时区/时间：`timedatectl set-timezone Asia/Shanghai`，检查 `systemd-timesyncd` 同步。

## 6. 恢复

用 fastboot 刷回原厂备份的 `boot_a/b`、`recovery_a/b`、`dtbo_a/b`、`vbmeta_a/b`；userdata 中的原厂数据需用原厂备份或恢复包还原；必要时用 QPST/EDL 恢复包。
