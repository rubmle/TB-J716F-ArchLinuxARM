# TB-J716F Arch Linux ARM

在联想小新 Pad Pro 2021（Lenovo TB-J716F，SM8250-AC / 骁龙 870）上运行 Arch Linux ARM 的移植工程。
仓库只包含源代码、配置、构建脚本与文档：**不包含固件、预编译镜像、rootfs 镜像或任何设备备份**。

内核/DTB 源码来自 [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu) 的 7.4-rc2 快照与移植补丁（含 PR#4 修复）；本仓库补充 Arch 侧的构建与启动脚本，并提供 GitHub Actions 一键编译。

## 一键编译（GitHub Actions）

所有刷入所需文件由 GitHub Actions 从源码编译，不需要本地环境：

1. Fork 本仓库（如果准备加入自己的固件/备份，建议 fork 为 Private）。
2. （可选）按下面“可选输入”提供你自己的固件、原厂备份或 SSH 公钥。
3. 打开仓库的 **Actions → Build TB-J716F Arch artifacts → Run workflow**。
4. 在运行结果页下载 artifacts：
   - **`tb-j716f-boot`**：`boot-arch-j716f.img`、`boot-arch-j716f.manifest.json`、`Image-7.4.0-rc2-j716f-dirty`、`sm8250-lenovo-j716f.dtb`、`modules-7.4.0-rc2-j716f-dirty.tar.gz`、`dtbo-noop.img`（+ manifest）、`vbmeta-disable.img`、`arch-rootfs.ext4.manifest.json`、`SHA256SUMS`，以及可能的 `credentials.txt`
   - **`tb-j716f-rootfs`**：`arch-rootfs.sparse.img`
5. 按 [docs/INSTALL.zh-CN.md](docs/INSTALL.zh-CN.md) 用 fastboot 刷入。

> artifacts 默认保留 14 天，请及时下载。

构建过程：下载固定版本的 Linux 7.4-rc2 源码 → 应用本仓库里的移植补丁与 PR#4 覆盖文件 → 用本仓库的内核配置与配置片段编译 Image/DTB/模块 → 下载 Arch Linux ARM aarch64 rootfs 并准备镜像 → 生成 boot 镜像、no-op DTBO 和关闭校验的 vbmeta。所有产物只上传为该次 workflow 的 artifacts。

### 可选输入

| 输入 | 提供方式 | 作用 |
| --- | --- | --- |
| 设备固件 | 仓库内 `firmware/` 目录（按 `configs/firmware-list.txt` 的路径放置），或 Secret `J716F_FIRMWARE_TAR_URL`（tar.gz 的下载地址）+ `J716F_FIRMWARE_TAR_SHA256` | 打包进 boot 镜像的 initramfs 与 rootfs。**不提供也能编译并启动**，但 ADSP/CDSP/SLPI、Wi‑Fi、蓝牙、Venus 无法工作 |
| 原厂 boot 备份 | `stock-boot_a.img` 或 Secret `J716F_STOCK_BOOT_URL` | 仅用于读取 Android v2 头（加载地址等）；不提供时使用已经验证的 TB-J716F 默认值 |
| 原厂 dtbo 备份 | `stock-dtbo_a.img` 或 Secret `J716F_STOCK_DTBO_URL` | 生成保留原厂选板属性的 no-op DTBO；不提供时由主线 DTB 的 `qcom,board-id` 生成单条 no-op overlay |
| SSH 公钥 | `ssh-pubkey.pub` 或 Secret `J716F_SSH_PUBKEY` | 注入 root 和 alarm 的 `authorized_keys`（幂等） |
| alarm 密码 | Secret `J716F_ARCH_PASSWORD` | 不提供时随机生成并只写入 `credentials.txt` artifact（不会打印到日志） |
| rootfs 大小 | workflow_dispatch 输入 `rootfs_size_gib` | 默认 6 GiB；首启自动扩到 userdata 全容量 |

> GitHub Secret 单值上限 48 KB，因此固件 tar 不能用 Secret 内容本身传递；请放入 `firmware/` 目录（私有 fork）或使用 URL。固件不来自本仓库，见 [NOTICE.md](NOTICE.md)。

## 已验证功能（开发期间实机确认）

在带固件的参考构建上确认过：

- 显示与终端（msm DRM / fbcon）
- Goodix GT7385P 触控（GT738x 协议）+ 主动笔
- 4×CS35L41 扬声器 + DMIC 麦克风（ALSA 混音路由 + `j716f-audio-mixer` 服务）
- Wi‑Fi 6（QCA6390 / ath11k，iwd）
- 蓝牙（QCA6390，bluez）
- ADSP / CDSP / SLPI remoteproc、Venus 视频解码
- CPU7 3.19 GHz OPP、霍尔传感器（SW_LID）、双 LED 闪光灯
- 电源/充电节点（bq27541、tcpm source）
- USB RNDIS 网络（172.16.30.1/25）+ SSH

## 未包含 / 限制

- 无桌面环境（控制台 + SSH）
- 不提供 a650 GPU 固件（按上游设计，软件渲染）
- 相机模块未移植
- 默认 Actions 构建（未提供固件时）缺少 ADSP/Wi‑Fi/蓝牙/视频解码固件；提供自己的固件后功能完整
- 每次重新构建的内核时间戳不同，镜像/内核 SHA 随之不同；请以构建产物的 manifest / SHA256SUMS 为准

## 安装后建议

- Wi‑Fi/蓝牙/音频工具：`pacman -S iwd iw bluez bluez-utils alsa-utils wireless-regdb`
- 音频路由：安装 `configs/audio/j716f-audio-mixer` 与 `j716f-audio-mixer.service`（见 INSTALL 第 5 节）
- 蓝牙：`systemctl enable --now bluetooth`

## 仓库结构

```
.github/workflows/build.yml  一键编译 workflow
configs/                     内核配置片段、cmdline、initramfs 脚本、音频与 USB 网络配置、固件清单
docs/                        状态、刷机、构建文档
kernel-overlay/              PR#4 修复覆盖文件（DTS、goodix、dwc3-qcom、type-c、es7210）
patches/kernel/              56 文件移植组合补丁（Linux 7.4-rc2）
tools/project/               Arch boot 镜像、rootfs 准备/镜像、DTBO 生成脚本
tools/                       mkbootimg 辅助与 boot 镜像读取工具
mkbootimg-aosp/              AOSP mkbootimg
verify-bootimg.py            启动镜像静态校验
```

## 来源与致谢

- [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu)：7.4-rc2 移植补丁、PR#4 修复与 J716F 移植经验（内核部分 GPL-2.0）
- Linux mainline、Arch Linux ARM、iwd、BlueZ、ALSA/UCM 等开源项目
- 固件来自设备所有者自己的设备，不随本仓库分发
