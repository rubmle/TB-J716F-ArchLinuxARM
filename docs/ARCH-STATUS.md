# TB-J716F Arch Linux ARM 移植状态

更新时间：2026-12-20

## 设备与分区方案

- 设备：Lenovo TB-J716F（Xiaoxin Pad Pro 2021），SoC SM8250-AC（骁龙 870），需要已解锁 bootloader。
- `boot_a` / `boot_b` / `recovery_a` / `recovery_b`：同一个 Arch 启动镜像（Android v2 boot）。
- `dtbo_a` / `dtbo_b`：no-op DTBO（保留选板元数据，不叠加原厂 overlay）。
- `vbmeta_a` / `vbmeta_b`：关闭校验的 vbmeta。
- `userdata`：Arch ext4 rootfs；首启由 systemd 服务扩到 userdata 分区大小。

## 参考构建（开发期间实机验证）

开发时在真实 TB-J716F 上验证过内核 `7.4.0-rc2-j716f-dirty` 的以下配置：

- 内核：上游仓库快照的 PR#4 修复（DTS、goodix、dwc3-qcom、qcom_pmic_typec_port、es7210、CPU7 3.19GHz OPP、霍尔传感器、闪光灯、PMIC Type-C/PD、Goodix 主动笔、es7210 idle bias）
- 内核配置增量：
  - `CONFIG_SND_SOC_ES7210=y`、`CONFIG_INPUT_GOODIX_FP_SPI=y`、`CONFIG_TEE_QSEECOM=y`
  - `CONFIG_LEDS_CLASS_FLASH=y`、`CONFIG_LEDS_QCOM_FLASH=y`
- boot 镜像：initramfs 含标准 init（`configs/initramfs/mainline-arch-disk-init`）、挂载脚本（`configs/initramfs/mainline-arch-mount-disk-root`，可选 SSH 公钥注入）、模块、fsck 工具、固件（由设备所有者提供）
- cmdline：`console=tty0 rdinit=/init clk_ignore_unused pd_ignore_unused cma=256M loglevel=7 panic=0`
- rootfs 标记 `arch-j716f-v1`；userdata ext4 UUID `7c50d9ae-517a-49b2-bfb6-1a4938470980`

在带完整固件的构建上实机确认的功能：

| 功能 | 结果 |
| --- | --- |
| 显示 / fbcon | 终端登录提示符正常，msm DRM |
| 触控 | `Goodix Capacitive TouchScreen` + `Goodix Active Pen` |
| 扬声器 | 声卡 `Lenovo Xiaoxin Pad Pro 2021`；4×CS35L41 播放提示音可听 |
| 麦克风 | DMIC 录音可捕获语音 |
| Wi‑Fi | QCA6390 / ath11k，WPA2/802.11ax 连接成功 |
| 蓝牙 | QCA6390 固件加载，控制器上电 |
| ADSP/CDSP/SLPI | remoteproc running |
| Venus | `qcom-venus` probe 成功 |
| CPU7 | 可用频率含 3187200 kHz |
| 霍尔传感器 | `gpio-keys` 带 `SW_LID` |
| 闪光灯 | `/sys/class/leds/white:flash-0`、`white:flash-1` |
| USB/网络 | RNDIS 172.16.30.1/25 + SSH |
| 电源 | bq27541 与 tcpm source 节点 |
| 稳定性 | systemd running，0 failed units |

注意：具体构建的 Image/boot 镜像 SHA 取决于构建时间与输入的固件/原厂镜像，请以 workflow 生成物的 manifest/SHA256SUMS 为准。

## 构建方式

- 默认与推荐：GitHub Actions 一键编译（`.github/workflows/build.yml`），产物为 workflow artifacts；仓库不保存预编译镜像与固件。
- 本地构建步骤见 [BUILD.zh-CN.md](BUILD.zh-CN.md)。

## 用户态配置（安装后）

- 已确认可用的附加包：`iwd`、`ell`、`iw`、`bluez`、`bluez-utils`、`alsa-utils`、`wireless-regdb`。
- 音频混音路由：`configs/audio/j716f-audio-mixer` + `j716f-audio-mixer.service`。
- 音频 UCM 参考：仓库开发记录中的 HiFi.conf（4×CS35L41 + DMIC）。
- 建议启用服务：`iwd`、`bluetooth`、`j716f-audio-mixer`、`sshd`、`j716f-usb-network`。

## 已知限制

- 无桌面环境。
- GPU 无 a650 固件，无硬件 3D 加速（软件渲染）。
- 相机模块未移植。
- 未提供固件时：ADSP/CDSP/SLPI、Wi‑Fi、蓝牙、Venus 不可用（启动、显示、触控、声卡仍可用）。
- 更换内核时必须同步更新 rootfs 中的 `/boot/Image-<release>`（workflow 会一起处理）。
- 默认构建会关闭 DEBUG_INFO 以加快速度/减小磁盘占用；如需调试信息可自行修改 workflow。
