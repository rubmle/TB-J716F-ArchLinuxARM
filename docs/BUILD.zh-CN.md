# 构建说明

本仓库的 Release 资产由本地构建后上传；**不使用 GitHub Actions 编译**。以下步骤在 Linux 上完成（x86_64 需 aarch64 交叉工具链与 binfmt/qemu-user-static）。

## 0. 需要的外部源码

内核与 DTB 来自 [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu) 的 `kernel/linux-7.4-rc2` 快照（Linux 7.4-rc2 + 56 文件移植补丁，并已包含 PR#4 修复）。该快照体积约 1.5 GiB，可用稀疏检出只取所需目录：

```sh
git clone --filter=blob:none --no-checkout https://github.com/windows0041/J716F-ubuntu.git upstream
cd upstream
git sparse-checkout init --cone
git sparse-checkout set kernel/linux-7.4-rc2 configs/kernel tools
git checkout 59a38b0   # 或上游最新 main
```

## 1. 编译内核与 DTB

```sh
cd kernel/linux-7.4-rc2
cp ../../configs/kernel/j716f-7.4-rc2.config .config
# 应用本仓库 configs/kernel-config.fragment 中的 5 个选项
#   CONFIG_SND_SOC_ES7210=y
#   CONFIG_INPUT_GOODIX_FP_SPI=y
#   CONFIG_TEE_QSEECOM=y
#   CONFIG_LEDS_CLASS_FLASH=y
#   CONFIG_LEDS_QCOM_FLASH=y
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j"$(nproc)" Image modules qcom/sm8250-lenovo-j716f.dtb
```

产物：

- `arch/arm64/boot/Image`（release 名 `7.4.0-rc2-j716f-dirty`）
- `arch/arm64/boot/dts/qcom/sm8250-lenovo-j716f.dtb`
- 模块：`make modules_install INSTALL_MOD_PATH=<staging>` 后得到 `<staging>/lib/modules/7.4.0-rc2-j716f-dirty`

> 如果只拿到上游的基础补丁而不是快照，需要从快照复制 PR#4 修改的 7 个文件到对应路径：`arch/arm64/boot/dts/qcom/sm8250-lenovo-j716f.dts`、`drivers/input/touchscreen/goodix.c`、`goodix.h`、`drivers/usb/dwc3/dwc3-qcom.c`、`drivers/usb/typec/tcpm/qcom/qcom_pmic_typec_port.c`、`sound/soc/codecs/es7210.c`（以及 `tools/testing/selftests/powerpc/primitives/asm/asm-compat.h`）。

## 2. 准备固件目录

固件不随仓库分发。请从你自己的原厂固件/设备提取，放到 `fw/` 目录（保持相对路径），文件清单见 `configs/firmware-list.txt`：

- `qcom/sm8250/LENOVO/J716F/`：`adsp.mbn`、`cdsp.mbn`、`slpi.mbn`、`venus.bin`、`venus.b00..b19`
  - `venus.bin` 可由同一目录的 `venus.mdt` 复制而来
- `ath11k/QCA6390/hw2.0/`：`amss.bin`、`m3.bin`、`board-2.bin`
- `qca/`：`htbtfw20.tlv`、`htnv20.bin`
- `regulatory.db`、`regulatory.db.p7s`（来自 `wireless-regdb`）

不要放入 `a650_sqe.fw` / `a650_zap.mbn`（上游设计不提供）；也不需要 `goodix/j716f_cfg.bin`（驱动在缺失时会使用芯片内置 Flash 配置）。

## 3. 准备 rootfs

按 [INSTALL 第 2 节](INSTALL.zh-CN.md) 进行。需要 `--repo` 指向本仓库根目录（提供 `configs/ubuntu/usb-network/`），并使用发布包里的 Image/DTB/模块：

```sh
export J716F_ARCH_USER_PASSWORD='...'
python3 tools/project/prepare-arch-rootfs.py --rootfs rootfs --busybox /path/to/busybox --repo . \
  --kernel-source Image-7.4.0-rc2-j716f-dirty --dtb-source sm8250-lenovo-j716f.dtb \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --marker arch-j716f-v1
python3 tools/project/make-arch-rootfs-image.py --rootfs rootfs \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --size-gib 6 \
  --output arch-rootfs.ext4 --sparse-output arch-rootfs.sparse.img
```

## 4. 构建启动镜像

需要 `--stock-boot` 指向**你自己设备**的原厂 boot 备份（只读取 Android v2 头和加载地址），例如 `stock-boot_a.img`。

```sh
python3 tools/project/build-mainline-arch-disk.py \
  --kernel Image-7.4.0-rc2-j716f-dirty \
  --dtb sm8250-lenovo-j716f.dtb \
  --stock-boot stock-boot_a.img \
  --kernel-release 7.4.0-rc2-j716f-dirty \
  --modules-dir <staging>/lib/modules/7.4.0-rc2-j716f-dirty \
  --rootfs rootfs \
  --busybox /path/to/busybox \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 \
  --root-bytes 116237611008 \
  --marker arch-j716f-v1 \
  --cmdline "$(cat configs/cmdline.txt)" \
  --firmware-dir fw \
  --ssh-pubkey ~/.ssh/id_ed25519.pub \
  --output boot-arch-j716f-public.img
python3 verify-bootimg.py boot-arch-j716f-public.img
```

- `--firmware-dir` 是必需的自带固件目录（会写入 initramfs 的 `/lib/firmware`）；不提供则早期 ADSP/CDSP/SLPI、ath11k、蓝牙固件加载会失败。
- `--ssh-pubkey` 可选；公钥写入 initramfs 的 `/etc/j716f-admin-key`，挂载脚本在读写窗口内幂等注入 root 与 alarm 的 `authorized_keys`。
- 启动镜像上限 100663296 字节；当前构建约 88.4 MB。
- 默认 cmdline 见 `configs/cmdline.txt`（干净启动：无 `initcall_debug`、无 verbose）。
- `--root-bytes` 仅接受 `116237611008` 或 `124827545600`。

## 5. 辅助镜像

```sh
# no-op DTBO（上游仓库工具）
python3 tools/project/make-mainline-dtbo.py \
  --stock-dtbo stock-dtbo_a.img --mainline-dtb sm8250-lenovo-j716f.dtb \
  --output dtbo-noop.img

# 关闭校验的 vbmeta
python3 avbtool make_vbmeta_image --flags 2 --padding_size 65536 --output vbmeta-disable.img
```

## 6. 发布与校验

```sh
sha256sum boot-arch-j716f-public.img boot-arch-j716f-public.manifest.json \
  Image-7.4.0-rc2-j716f-dirty sm8250-lenovo-j716f.dtb \
  modules-7.4.0-rc2-j716f-dirty.tar.gz > SHA256SUMS
```

把以上文件作为 GitHub Release 资产上传（本地构建，不使用 GitHub Actions）。当前 v3 发布清单见 `docs/release/`。
