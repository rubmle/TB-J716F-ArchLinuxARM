# TB-J716F Arch Linux ARM 移植状态

更新时间：2026-12-20

## 设备与分区方案

- 设备：Lenovo TB-J716F（Xiaoxin Pad Pro 2021），SoC SM8250-AC（骁龙 870），需要已解锁 bootloader。
- `boot_a` / `boot_b` / `recovery_a` / `recovery_b`：同一个 Arch 启动镜像（Android v2 boot）。
- `dtbo_a` / `dtbo_b`：no-op DTBO（保留选板元数据，不叠加原厂 overlay）。
- `vbmeta_a` / `vbmeta_b`：关闭校验的 vbmeta。
- `userdata`：Arch ext4 rootfs；首启由 systemd 服务扩到 userdata 分区大小。

## 启动镜像参数

- 发布镜像：`boot-arch-j716f-public.img`
  - 大小 88,428,544 字节；sha256 `83b7ca156f69ec0baec9d50fc15f8b2d281b7de0df8f0f7a514d837eac08afc6`
  - 内核 `7.4.0-rc2-j716f-dirty`（sha256 `f8690434d6cbc7bbd863a7dc90352c1ca1c78846e963cea1a06db8304891b97f`）
  - DTB sha256 `d1d1d83c0e14d576c53879341e3dfdc1a073bc58507100e94e6a703551ed8f92`
  - cmdline `console=tty0 rdinit=/init clk_ignore_unused pd_ignore_unused cma=256M loglevel=7 panic=0`
  - rootfs 标记 `arch-j716f-v1`；userdata ext4 UUID `7c50d9ae-517a-49b2-bfb6-1a4938470980`
- initramfs 内容：
  - 标准 init（`configs/initramfs/mainline-arch-disk-init`）与挂载脚本（`configs/initramfs/mainline-arch-mount-disk-root`）
  - 挂载脚本校验设备标识、UUID、容量、ext4、e2fsck、marker、内核 SHA；可选注入构建时通过 `--ssh-pubkey` 提供的公钥（`/etc/j716f-admin-key`）
  - 模块树、`e2fsck`/`blkid` 及运行库、`nb7vpq904m.ko`
  - 23 个固件文件（ADSP/CDSP/SLPI 的 `.mbn`、Venus `.bin`+`.bXX`、ath11k QCA6390、QCA6390 蓝牙、regulatory.db）；不含 a650 GPU 固件
- 内核配置增量（相对上游仓库 `configs/kernel/j716f-7.4-rc2.config`）：
  - `CONFIG_SND_SOC_ES7210=y`、`CONFIG_INPUT_GOODIX_FP_SPI=y`、`CONFIG_TEE_QSEECOM=y`
  - `CONFIG_LEDS_CLASS_FLASH=y`、`CONFIG_LEDS_QCOM_FLASH=y`
- 内核源码基线与 PR#4：使用上游仓库 `kernel/linux-7.4-rc2` 快照（包含 DTS/goodix/dwc3-qcom/qcom_pmic_typec_port/es7210 的 PR#4 修复、CPU7 3.19GHz OPP、霍尔传感器、闪光灯、PMIC Type-C/PD、Goodix 主动笔、es7210 idle bias）。

## 已验证功能（实机）

| 功能 | 验证结果 |
| --- | --- |
| 显示 / fbcon | 终端登录提示符正常，msm DRM |
| 触控 | `Goodix Capacitive TouchScreen` + `Goodix Active Pen`，可正常上报触摸事件 |
| 扬声器 | 声卡 `Lenovo Xiaoxin Pad Pro 2021`；4 个 CS35L41 路由后可播放提示音（用户确认可听） |
| 麦克风 | DMIC 录音可捕获语音；应用 UCM 增益后底噪/峰值明显上升 |
| Wi‑Fi | iwd，QCA6390 固件加载；WPA2/802.11ax 连接成功，DNS 与 pacman 可用 |
| 蓝牙 | bluez + bluez-utils，控制器上电；QCA6390 固件下载成功 |
| ADSP/CDSP/SLPI | remoteproc 均为 running |
| Venus | `qcom-venus` probe 成功，video decoder/encoder 注册 |
| CPU7 | 可用频率含 3187200 kHz |
| 霍尔传感器 | `gpio-keys` 带 `SW_LID` |
| 闪光灯 | `/sys/class/leds/white:flash-0`、`white:flash-1`，可点亮 |
| USB/网络 | RNDIS 172.16.30.1/25；SSH（alarm 密码或构建时注入的公钥） |
| 电源 | bq27541 电池与 tcpm source 节点存在 |
| 稳定性 | systemd `running`，0 failed units |

## 用户态配置

- Arch Linux ARM aarch64 base；已确认可用的附加包：`iwd`、`ell`、`iw`、`bluez`、`bluez-utils`、`alsa-utils`、`wireless-regdb`。
- 音频混音路由：`configs/audio/j716f-audio-mixer` + `j716f-audio-mixer.service`（按仓库 UCM HiFi.conf：4×CS35L41 扬声器与 DMIC 采集）。
- 已启用服务：`iwd`、`bluetooth`、`j716f-audio-mixer`、`sshd`、`j716f-usb-network`。

## 已知限制

- 无桌面环境。
- GPU 无 a650 固件，无硬件 3D 加速（软件渲染）。
- 相机模块未移植到 Arch。
- 发布镜像要求 rootfs 使用上面的 UUID 与 marker；rootfs 镜像是 6 GiB ext4（首启自动扩到 userdata 全容量）。
- 每次更换内核镜像时，必须同步更新 rootfs 中 `/boot/Image-7.4.0-rc2-j716f-dirty`，否则挂载脚本的内核 SHA 校验会拒绝启动。
- 不在 GitHub Actions 中构建镜像；Release 资产由本地构建后上传。
