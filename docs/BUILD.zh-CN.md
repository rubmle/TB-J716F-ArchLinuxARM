# 构建说明

刷机文件由 **GitHub Actions 一键编译**（[.github/workflows/build.yml](../.github/workflows/build.yml)），仓库不包含预编译产物与固件。本文档说明 workflow 做了什么以及如何在本地复现。

## 0. GitHub Actions 一键构建

1. Fork 本仓库；按需提供 [README](../README.md) 中的可选输入（固件、原厂 boot/dtbo、SSH 公钥、alarm 密码）。
2. Actions → **Build TB-J716F Arch artifacts** → Run workflow。
3. 下载 `tb-j716f-boot` 与 `tb-j716f-rootfs` artifacts。

workflow 的步骤：

- 下载 `torvalds/linux` 7.4-rc2 源码（commit `7475ea8b58616b33c04afb976cf0fbaad9dd63fb`，校验 SHA-256）
- 应用本仓库的 56 文件移植补丁 `patches/kernel/linux-7.4-rc2-j716f.patch`
- 覆盖 PR#4 修复文件 `kernel-overlay/`
- 应用内核配置 `configs/kernel/j716f-7.4-rc2.config` + `configs/kernel-config.fragment`，并设置 `LOCALVERSION=-j716f-dirty`、关闭 DEBUG_INFO（加速构建）
- 编译 Image、模块、`sm8250-lenovo-j716f.dtb`
- 下载 Arch Linux ARM aarch64 rootfs 与 busybox/wireless-regdb 包，准备镜像（`tools/project/prepare-arch-rootfs.py`、`make-arch-rootfs-image.py`）
- 生成 boot 镜像（`tools/project/build-mainline-arch-disk.py`）、no-op DTBO（`tools/project/make-dtbo-noop.py`）与 `vbmeta-disable.img`（LineageOS avbtool）
- 上传 artifacts

## 1. 本地复现

依赖：Linux（x86_64 需 aarch64 交叉工具链与 binfmt/qemu-user-static）、`build-essential bc bison flex libssl-dev libelf-dev libncurses-dev python3 git curl xz-utils zstd device-tree-compiler qemu-user-static binfmt-support e2fsprogs`。

```sh
cd <this repo>
WORK=work; DIST=dist; mkdir -p "$WORK" "$DIST"
BASE_SHA=7475ea8b58616b33c04afb976cf0fbaad9dd63fb
BASE_SHA256=0f8da6fb05d5dcec8ed0847a0e503d3f8301b687aad175ad2436f1ab0a1762db
curl -fL -o "$WORK/linux.tar.gz" "https://codeload.github.com/torvalds/linux/tar.gz/$BASE_SHA"
echo "$BASE_SHA256  $WORK/linux.tar.gz" | sha256sum -c -
tar -xzf "$WORK/linux.tar.gz" -C "$WORK"
mv "$WORK"/linux-* "$WORK/linux"
cd "$WORK/linux"
git apply --whitespace=nowarn "$OLDPWD/patches/kernel/linux-7.4-rc2-j716f.patch"
cp -a "$OLDPWD/kernel-overlay/." .
cp "$OLDPWD/configs/kernel/j716f-7.4-rc2.config" .config
scripts/config --enable SND_SOC_ES7210 --enable INPUT_GOODIX_FP_SPI --enable TEE_QSEECOM \
  --enable LEDS_CLASS_FLASH --enable LEDS_QCOM_FLASH
scripts/config --set-str LOCALVERSION "-j716f-dirty"
scripts/config --disable DEBUG_INFO
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- olddefconfig
make ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- -j"$(nproc)" Image modules qcom/sm8250-lenovo-j716f.dtb
cd "$OLDPWD"
cp "$WORK/linux/arch/arm64/boot/Image" "$DIST/Image-7.4.0-rc2-j716f-dirty"
cp "$WORK/linux/arch/arm64/boot/dts/qcom/sm8250-lenovo-j716f.dtb" "$DIST/sm8250-lenovo-j716f.dtb"
make -C "$WORK/linux" ARCH=arm64 CROSS_COMPILE=aarch64-linux-gnu- \
  modules_install INSTALL_MOD_PATH="$WORK/modstage"
tar --exclude=build --exclude=source -czf "$DIST/modules-7.4.0-rc2-j716f-dirty.tar.gz" \
  -C "$WORK/modstage/lib/modules" 7.4.0-rc2-j716f-dirty
```

## 2. 准备固件（可选）

固件不随仓库分发。从你自己的原厂固件或设备提取，按 `configs/firmware-list.txt` 放到 `firmware/`（或 workflow 的 `fw/`）。要点：

- `qcom/sm8250/LENOVO/J716F/` 使用 `.mbn` 名称（`adsp.mbn`、`cdsp.mbn`、`slpi.mbn`）；`venus.bin` 可由 `venus.mdt` 复制。
- `ath11k/QCA6390/hw2.0/`：`amss.bin`、`m3.bin`、`board-2.bin`
- `qca/`：`htbtfw20.tlv`、`htnv20.bin`
- `regulatory.db`、`regulatory.db.p7s`（来自 `wireless-regdb`，workflow 会自动补齐）
- 不要放入 a650 GPU 固件；不需要 `goodix/j716f_cfg.bin`（驱动会使用芯片内置 Flash 配置）。

## 3. 准备 rootfs

```sh
curl -fL -o "$WORK/alarm.tar.gz" "https://os.archlinuxarm.org/os/ArchLinuxARM-aarch64-latest.tar.gz"
mkdir -p rootfs
sudo tar -xpf "$WORK/alarm.tar.gz" -C rootfs
sudo cp --remove-destination /etc/resolv.conf rootfs/etc/resolv.conf
mirror=https://mirrors.tuna.tsinghua.edu.cn/archlinuxarm
pkg=$(curl -fsSL "$mirror/aarch64/core/" | grep -oE 'busybox-[^"<>]*\.pkg\.tar\.[a-z0-9]+' | sort -u | tail -1)
curl -fsSL -o "$WORK/busybox.pkg" "$mirror/aarch64/core/$pkg"
sudo tar -xf "$WORK/busybox.pkg" -C rootfs
sudo mkdir -p rootfs/usr/lib/modules/modules-tmp
sudo tar -xzf "$DIST/modules-7.4.0-rc2-j716f-dirty.tar.gz" -C rootfs/usr/lib/modules/modules-tmp
# 若提供固件，也放入 rootfs（并准备 venus.bin）
#   sudo cp -a fw/. rootfs/usr/lib/firmware/
#   sudo cp rootfs/usr/lib/firmware/qcom/sm8250/LENOVO/J716F/venus.mdt rootfs/usr/lib/firmware/qcom/sm8250/LENOVO/J716F/venus.bin
export J716F_ARCH_USER_PASSWORD='至少 8 位'
sudo env "J716F_ARCH_USER_PASSWORD=$J716F_ARCH_USER_PASSWORD" \
  python3 tools/project/prepare-arch-rootfs.py --rootfs rootfs \
  --busybox rootfs/usr/bin/busybox --repo . \
  --kernel-source "$DIST/Image-7.4.0-rc2-j716f-dirty" \
  --dtb-source "$DIST/sm8250-lenovo-j716f.dtb" --kernel-release 7.4.0-rc2-j716f-dirty \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --marker arch-j716f-v1
sudo python3 tools/project/make-arch-rootfs-image.py --rootfs rootfs \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --size-gib 6 \
  --kernel-release 7.4.0-rc2-j716f-dirty \
  --output "$WORK/arch-rootfs.ext4" --sparse-output arch-rootfs.sparse.img
cp "$WORK/arch-rootfs.ext4.manifest.json" "$DIST/"
```

## 4. 准备 boot 镜像、DTBO 与 vbmeta

```sh
stock_args=(); [ -f inputs/stock-boot_a.img ] && stock_args=(--stock-boot inputs/stock-boot_a.img)
key_args=(); [ -f inputs/ssh-pubkey.pub ] && key_args=(--ssh-pubkey inputs/ssh-pubkey.pub)
python3 tools/project/build-mainline-arch-disk.py \
  --kernel "$DIST/Image-7.4.0-rc2-j716f-dirty" --dtb "$DIST/sm8250-lenovo-j716f.dtb" \
  "${stock_args[@]}" --kernel-release 7.4.0-rc2-j716f-dirty \
  --modules-dir "$WORK/modstage/lib/modules/7.4.0-rc2-j716f-dirty" \
  --rootfs rootfs --busybox rootfs/usr/bin/busybox \
  --uuid 7c50d9ae-517a-49b2-bfb6-1a4938470980 --root-bytes 116237611008 --marker arch-j716f-v1 \
  --cmdline "$(cat configs/cmdline.txt)" --firmware-dir fw \
  "${key_args[@]}" --output "$DIST/boot-arch-j716f.img"
python3 verify-bootimg.py "$DIST/boot-arch-j716f.img"

dtbo_args=(); [ -f inputs/stock-dtbo_a.img ] && dtbo_args=(--stock-dtbo inputs/stock-dtbo_a.img)
python3 tools/project/make-dtbo-noop.py "${dtbo_args[@]}" \
  --mainline-dtb "$DIST/sm8250-lenovo-j716f.dtb" --output "$DIST/dtbo-noop.img"

git clone --depth 1 https://github.com/LineageOS/android_external_avb.git "$WORK/avb"
python3 "$(find "$WORK/avb" -maxdepth 1 -name 'avbtool*' | head -1)" \
  make_vbmeta_image --flags 2 --padding_size 65536 --output "$DIST/vbmeta-disable.img"
```

- `--stock-boot` 可省略：省略时使用已验证的 TB-J716F Android v2 头默认值（地址与 os_version）。
- `--firmware-dir` 可为空目录；为空时构建仍成功，但早期固件加载会失败。
- 启动镜像上限 100663296 字节；默认 cmdline 见 `configs/cmdline.txt`。
- 无 `--stock-boot` 时 manifest 中 `stock_header_synthesized` 为 true、`stock_boot_sha256` 为 null。
- `prepare-arch-rootfs.py` 默认在缺少设备固件时只打印警告；本地可用 `--strict-firmware` 强制失败。
- `prepare-arch-rootfs.py` 会清空 rootfs 的 `/dev`、`/proc`、`/sys`、`/run`（运行时由内核/systemd 挂载），这是镜像脚本的要求。
