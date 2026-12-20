# NOTICE

## 来源

- 内核基础源码：[torvalds/linux](https://github.com/torvalds/linux) 7.4-rc2（commit `7475ea8b58616b33c04afb976cf0fbaad9dd63fb`，GPL-2.0），由 GitHub Actions 在构建时下载。
- 移植补丁、内核配置与 PR#4 覆盖文件：来自 [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu)（GPL-2.0），见 `patches/kernel/`、`configs/kernel/`、`kernel-overlay/`。
- 构建/准备脚本、配置与文档：本仓库维护。
- 其他：AOSP `mkbootimg`、LineageOS `avbtool`（构建时下载）、Arch Linux ARM、iwd、BlueZ、ALSA/UCM 等。

## 固件与设备数据

- Git 仓库**不包含**固件（ADSP/CDSP/SLPI/Venus/Wi‑Fi/蓝牙/触摸配置等）、Arch rootfs、设备备份、序列号、MAC、网络凭据或私钥，也不发布预编译镜像。
- workflow 产物中的固件以及 initramfs 中固件是否出现，完全取决于构建者在自己的 fork 中提供的输入（`firmware/` 目录或 URL secret）；这些固件不出现在本仓库的 Git 历史中。
- a650 GPU 固件按上游设计不包含。
- 刷机有变砖风险；请备份原厂分区并保留 EDL/QPST 恢复手段。作者不对设备损坏或数据丢失负责。
