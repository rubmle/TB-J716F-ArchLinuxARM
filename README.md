# TB-J716F Arch Linux ARM

在联想小新 Pad Pro 2021（Lenovo TB-J716F，SM8250-AC / 骁龙 870）上运行 Arch Linux ARM 的移植工程。
内容包括：Arch 启动镜像构建脚本、initramfs 挂载/验证脚本、音频与 SSH 辅助配置、移植状态与刷机/构建文档。

内核、DTB 与基础移植补丁来自 [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu)（Linux 7.4-rc2 快照，含 PR#4 修复）；本仓库只补充 Arch 侧内容，**不包含内核源码与厂商固件**。

## 发布镜像

预编译产物由本地构建，直接作为 **GitHub Release 资产**发布；本仓库**不使用 GitHub Actions 编译镜像**。

| 资产 | 说明 |
| --- | --- |
| `boot-arch-j716f-public.img` | Arch 启动镜像（Android v2 boot），88,428,544 字节，sha256 `83b7ca156f69ec0baec9d50fc15f8b2d281b7de0df8f0f7a514d837eac08afc6` |
| `boot-arch-j716f-public.manifest.json` | 构建清单与摘要 |
| `Image-7.4.0-rc2-j716f-dirty` | 同版本 raw arm64 内核 Image（用于准备 rootfs、手动刷写） |
| `sm8250-lenovo-j716f.dtb` | 同版本 DTB |
| `modules-7.4.0-rc2-j716f-dirty.tar.gz` | 同版本内核模块（供 rootfs 准备阶段使用） |
| `SHA256SUMS` | 以上资产校验 |

镜像关键参数：

- kernel release：`7.4.0-rc2-j716f-dirty`
- kernel sha256：`f8690434d6cbc7bbd863a7dc90352c1ca1c78846e963cea1a06db8304891b97f`
- dtb sha256：`d1d1d83c0e14d576c53879341e3dfdc1a073bc58507100e94e6a703551ed8f92`
- cmdline：`console=tty0 rdinit=/init clk_ignore_unused pd_ignore_unused cma=256M loglevel=7 panic=0`
- rootfs 标记：`arch-j716f-v1`
- userdata ext4 UUID：`7c50d9ae-517a-49b2-bfb6-1a4938470980`（用于挂载脚本校验，可由 `prepare-arch-rootfs.py --uuid` 指定）
- initramfs 内嵌 firmware（ADSP/CDSP/SLPI/Venus/ath11k/QCA6390/regulatory）

## 已验证功能（实机）

- 显示与终端（msm DRM / fbcon）
- Goodix GT7385P 触控（GT738x 协议）+ 主动笔
- 4×CS35L41 扬声器 + DMIC 麦克风（ALSA 混音路由）
- Wi‑Fi 6（QCA6390 / ath11k，iwd）
- 蓝牙（QCA6390，bluez）
- ADSP / CDSP / SLPI remoteproc、Venus 视频解码
- CPU7 3.19 GHz OPP、霍尔传感器（SW_LID）、双 LED 闪光灯
- 电源/充电节点（bq27541、tcpm source）
- USB RNDIS 网络（172.16.30.1/25）+ SSH

## 未包含 / 限制

- 无桌面环境（当前为控制台 + SSH）
- 不提供 a650 GPU 固件（按上游设计，走软件渲染）
- 相机模块未移植
- rootfs 镜像不随仓库发布，请按 [docs/BUILD.zh-CN.md](docs/BUILD.zh-CN.md) 生成
- 发布启动镜像内嵌了从个人设备提取的原厂固件（ADSP/CDSP/SLPI/Venus/Wi‑Fi/BT/regdb）；Git 树本身不含固件，详见 [NOTICE.md](NOTICE.md)

## 快速开始

1. 备份原厂分区，并准备好该型号的 EDL/QPST 恢复手段。
2. 按 [docs/BUILD.zh-CN.md](docs/BUILD.zh-CN.md) 生成 Arch rootfs（镜像已提供 Image/DTB/模块，可跳过内核编译）。
3. 按 [docs/INSTALL.zh-CN.md](docs/INSTALL.zh-CN.md) 用 fastboot 刷入。

## 仓库结构

```
configs/
  initramfs/            启动镜像 init 与 rootfs 挂载/校验脚本
  audio/                j716f-audio-mixer 脚本与 systemd 单元
  ubuntu/usb-network/   USB RNDIS 网络服务配置
docs/                   状态、刷机、构建文档与发布清单
tools/project/          Arch 启动镜像、rootfs 准备与镜像脚本
tools/                  mkbootimg 辅助与 boot 镜像读取工具
mkbootimg-aosp/         AOSP mkbootimg（Android boot v2）
verify-bootimg.py       启动镜像静态校验
```

## 来源与致谢

- [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu)：7.4-rc2 内核快照、56 文件移植补丁、PR#4 修复与 J716F 移植经验
- Linux mainline、Arch Linux ARM、iwd、BlueZ、ALSA/UCM 等开源项目
- 原厂固件（ADSP/CDSP/SLPI/Venus/Wi‑Fi/BT）来自设备本身
