# NOTICE

本仓库包含的脚本与文档基于以下来源：

- [windows0041/J716F-ubuntu](https://github.com/windows0041/J716F-ubuntu) 的 7.4-rc2 内核移植经验、工具与配置（内核部分遵循 GPL-2.0；其 `kernel/linux-7.4-rc2` 快照包含完整上游源码与补丁）。
- Linux mainline、AOSP `mkbootimg`、Arch Linux ARM、iwd、BlueZ 等项目。

## 固件说明

- Git 仓库**不包含**原厂固件（ADSP/CDSP/SLPI/Venus/Wi‑Fi/蓝牙/触摸配置等），也不包含 Arch rootfs、设备备份或凭据。
- 预编译启动镜像（Release 资产）内嵌了从个人设备提取的原厂固件，仅方便同型号设备所有者自用；这些固件的权利归联想/高通等原厂所有，再分发与使用请遵守当地法律与相应许可。
- GPU 固件（a650）按上游项目设计未包含。
- 刷机有变砖风险；请务必备份原厂分区并保留 EDL/QPST 恢复手段。作者不对设备损坏或数据丢失负责。
