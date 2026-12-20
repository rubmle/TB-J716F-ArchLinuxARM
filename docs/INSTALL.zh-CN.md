# 安装 Arch Linux ARM（Lenovo TB-J716F）

## 0. 适用范围与风险

- 适用：Lenovo TB-J716F（小新 Pad Pro 2021，128GB，SM8250-AC），bootloader 已解锁，A/B 分区布局正常。
- 支持原厂 userdata 容量 `116237611008` 字节或已合并后的 `124827545600` 字节；其他容量会被启动镜像的挂载脚本拒绝。
- 本流程**不合并** super/userdata、不改 GPT；只写 userdata 与启动相关分区。原 Android 系统与用户数据会被清除；恢复 Android 需要原厂恢复包/EDL。
- 刷机前请备份 `boot_a`、`boot_b`、`recovery_a`、`recovery_b`、`dtbo_a`、`dtbo_b`、`vbmeta_a`、`vbmeta_b`、`misc` 与 GPT，并确认 EDL/QPST 恢复可用。风险自负。

## 1. 通过 GitHub Actions 生成刷机文件

本仓库不提供预编译镜像或固件。所有刷机文件由你自己的 fork 里的 GitHub Actions 编译：

1. **Fork** 本仓库（如果加入自己的固件或备份，建议 fork 为 Private）。
2. （可选）提供 [README](../README.md) “可选输入”表中的内容：`firmware/` 固件目录（或 Secret 中的固件 tar URL）、`stock-boot_a.img`、`stock-dtbo_a.img`、`ssh-pubkey.pub`、Secret `J716F_ARCH_PASSWORD`。
3. 进入 **Actions → Build TB-J716F Arch artifacts → Run workflow**。
4. 运行完成后下载两个 artifact：
   - `tb-j716f-boot`：`boot-arch-j716f.img`、`dtbo-noop.img`、`vbmeta-disable.img`、`Image-7.4.0-rc2-j716f-dirty`、`sm8250-lenovo-j716f.dtb`、`modules-7.4.0-rc2-j716f-dirty.tar.gz`、`boot-arch-j716f.manifest.json`、`arch-rootfs.ext4.manifest.json`、`SHA256SUMS`，以及可能的 `credentials.txt`
   - `tb-j716f-rootfs`：`arch-rootfs.sparse.img`
5. 解压 artifact（GitHub 会打包成 zip）。如果未设置 `J716F_ARCH_PASSWORD`，alarm 密码在 `credentials.txt` 里。

> 没有提供固件时 workflow 仍会成功并提示警告：镜像可以启动、触控/声卡可用，但 ADSP/CDSP/SLPI、Wi‑Fi、蓝牙和 Venus 不可用。
>
> `firmware/` 目录必须按 `configs/firmware-list.txt` 的相对路径放置（即 `qcom/sm8250/LENOVO/J716F/...`、`ath11k/QCA6390/hw2.0/...`、`qca/...`、`regulatory.db*`）；ADSP/CDSP/SLPI/Venus 使用 initramfs 的 `.mbn`/`venus.bin` 命名（rootfs 检查同时接受原厂 `.mdt`）。
>
> 如果提供了自己的 `stock-dtbo_a.img`，workflow 会生成与原厂选板元数据一致的 no-op DTBO；否则会用主线 DTB 的 `qcom,board-id`/`qcom,msm-id` 生成单条 no-op overlay（已用 fdtoverlay 确认不改变主线 DTB）。

## 2. 刷机

进入 bootloader fastboot（Android 可用时执行 `adb reboot bootloader`，否则按机型按键组合），确认 `fastboot devices`。以下文件名以 artifact 中的实际名称为准：

```sh
fastboot getvar current-slot
fastboot flash userdata arch-rootfs.sparse.img
fastboot flash dtbo_a dtbo-noop.img
fastboot flash dtbo_b dtbo-noop.img
fastboot flash vbmeta_a vbmeta-disable.img
fastboot flash vbmeta_b vbmeta-disable.img
fastboot flash boot_a boot-arch-j716f.img
fastboot flash boot_b boot-arch-j716f.img
fastboot flash recovery_a boot-arch-j716f.img
fastboot flash recovery_b boot-arch-j716f.img
fastboot --set-active=a
fastboot reboot
```

- 大镜像可加 `-S 64M`（如 `fastboot -S 64M flash userdata arch-rootfs.sparse.img`）。
- `userdata` 请刷 sparse 镜像 `arch-rootfs.sparse.img`（不是 ext4 压缩包）。
- 若中途失败，保留 fastboot 界面并记录错误；可用原厂备份恢复。

## 3. 首次启动与登录

- 屏幕进入 tty1 登录提示符；USB 网卡为 `172.16.30.1/25`（主机端 `172.16.30.2`），可 `ssh alarm@172.16.30.1`（密码为构建时设置/生成的 alarm 密码）。
- 首启的 `j716f-first-boot.service` 会把 ext4 扩到 userdata 全容量。
- 若构建时提供了 `ssh-pubkey.pub` 或 `J716F_SSH_PUBKEY`，公钥会被幂等注入 root 与 alarm 的 `authorized_keys`。

## 4. 安装后可选步骤（Wi‑Fi、音频、蓝牙）

基础 rootfs 不包含 Wi‑Fi/蓝牙/音频用户态工具，请联网安装或先在 chroot 中安装：

```sh
pacman -S iwd iw bluez bluez-utils alsa-utils wireless-regdb
systemctl enable --now iwd
systemctl enable --now bluetooth
```

- 连接 Wi‑Fi：`iwctl station wlan0 connect "SSID"`（按提示输入密码）。
- 音频路由：把 `configs/audio/j716f-audio-mixer` 安装到 `/usr/local/sbin/`（chmod 755），`configs/audio/j716f-audio-mixer.service` 安装到 `/etc/systemd/system/`，然后 `systemctl daemon-reload && systemctl enable --now j716f-audio-mixer`。
- 时区/时间：`timedatectl set-timezone Asia/Shanghai`（或你的时区）。

## 5. 恢复

用 fastboot 刷回原厂备份的 `boot_a/b`、`recovery_a/b`、`dtbo_a/b`、`vbmeta_a/b`；userdata 中的原厂数据需用原厂备份或恢复包还原；必要时用 QPST/EDL 恢复包。
