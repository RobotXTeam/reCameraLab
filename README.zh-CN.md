# reCameraLab

[English](README.md) · **简体中文**

**一次配置，批量复制。**
面向 Seeed reCamera（SG2002 / eMMC）的规模化部署控制台：自动发现、批量烧录、
固件与配置一键克隆，让每一台设备开箱即用。

[![Release](https://img.shields.io/github/v/release/RobotXTeam/reCameraLab?style=flat-square&color=0A7C4A)](https://github.com/RobotXTeam/reCameraLab/releases)
[![Platforms](https://img.shields.io/badge/platform-Linux%20%7C%20Windows%20%7C%20macOS-0A7C4A?style=flat-square)](#-下载与安装)
[![Languages](https://img.shields.io/badge/UI-English%20%7C%20%E4%B8%AD%E6%96%87%20%7C%20%ED%95%9C%EA%B5%AD%EC%96%B4-2563EB?style=flat-square)](#-三语界面)
[![License](https://img.shields.io/badge/license-MIT-0A7C4A?style=flat-square)](LICENSE)

![reCameraLab 设备库](docs/screenshots/en/discovery.png)

*界面演示（示例数据；实际运行时显示设备的真实 IP、型号与 SN）。*

## 为什么选择 reCameraLab

传统批量部署的痛点不是“刷固件”，而是刷完之后还要逐台登录、改网络、装应用、
调参数。reCameraLab 把这一步彻底省掉：

- **固件即配置**：导出固件时可选打包设备的网络、登录、应用与 Supervisor
  状态；烧录时自动还原，多台设备的配置与“样板机”完全一致。
- **真的能批量**：多选设备、并发烧录（1–8 台）、逐台显示上传/写入/校验/重启
  进度，一台失败不影响其它设备。
- **写入有据可查**：整包 SHA256、镜像 MD5 回读、A/B 启动槽复核；任何一步
  校验失败立即中止，旧固件仍可启动。
- **桌面级体验**：浅色高密度界面，中/英/韩三语，密码一键明文查看，无需
  命令行也能完成全部操作。
- **数据留在本机**：设备凭据、固件库、日志全部保存在本机，不上传云端。

## 典型场景

| 场景 | 过去 | 使用 reCameraLab |
| --- | --- | --- |
| 产线预配置 | 逐台烧录 + 逐台设置，节拍受人工限制 | 调好一台样板机 → 导出含配置固件 → 多台并发烧录 |
| 渠道发货 | 出厂默认配置，客户自行初始化 | 按项目预制网络/应用/账号，开箱即用 |
| 实验室集群 | 每台设备重复部署模型与参数 | 一次克隆到整批设备，配置零漂移 |
| 售后换机 | 重新手动配置新机 | 刷入同版本固件，配置自动还原 |

## 核心能力

| 模块 | 能力 |
| --- | --- |
| **设备库** | 自动扫描所选网卡的 /24 网段；20 秒自动刷新在线状态；USB-NCM 直连（192.168.42.1）；手动添加；单台详情 / 单台烧录 |
| **固件库** | 导入本地 OTA / 整包 ZIP；从 GitHub `Seeed-Studio/reCamera-OS` 获取官方固件；版本、来源、大小、SHA256 一目了然；多选删除 |
| **批量烧录** | 多选设备 + 选择固件，并发烧录；可选清空用户数据、应用固件内置配置、备份原机 fip/boot、暂停设备应用加速传输 |
| **固件导出** | 只读抽取 `fip` / `boot` / `rootfs`，可选打包 `/userdata` 配置与已安装应用，生成可再次烧录的 OTA 包 |
| **运行日志** | 全流程落盘，扫描、连接、写入、校验、重启均有记录 |
| **三语界面** | English / 简体中文 / 한국어，首次启动默认英文，切换后即时生效 |

## 配置克隆：批量部署的核心

```mermaid
flowchart LR
    A[样板机<br>完成配置] --> B[导出固件<br>+ 设备配置]
    B --> C[批量烧录<br>多台并发]
    C --> D[重启校验<br>A/B 启动槽]
    D --> E[整批设备<br>配置一致]
```

导出的 `userdata_config.tar.gz` 包含：

- `/userdata/.overlay_fs`：`/etc`、`/home`、`/usr` 等目录的 overlayfs 上层，
  即网络、主机名、登录设置、已安装应用与 Node-RED flow；
- `/userdata/local`：Supervisor 应用状态、模型、camera.conf、插件与 NAS 配置；
- 自动排除日志、缓存、swapfile 与浏览器会话。

烧录时默认应用该配置，**无需逐台手工修改**。如果只需要出厂状态，勾选
「烧录前清空用户数据（恢复出厂设置）」即可；该选项默认关闭。

> **安全提示**：含配置的固件包会携带 `/etc/shadow` 与 SSH host key，请像
> 对待设备密码一样保管，不要公开上传。开源仓库与发行包中不包含任何设备
> 固件或用户配置。

## 下载与安装

| 平台 | 安装包 | 说明 |
| --- | --- | --- |
| Ubuntu 22.04+ / Debian | `recameralab_1.0.2_amd64.deb` | 内置运行时，`sudo apt install ./…deb` |
| Windows x86_64 | `reCameraLab-1.0.2-windows-x86_64.zip` | 解压后运行 `reCameraLab.exe` |
| macOS Apple Silicon | `reCameraLab-1.0.2-macos-arm64.zip` | 解压后拖入“应用程序” |

前往 **[Releases](https://github.com/RobotXTeam/reCameraLab/releases/tag/v1.0.2)**
下载。

```bash
# Ubuntu / Debian
sudo apt install ./recameralab_1.0.2_amd64.deb
recameralab
```

Windows 首次运行如提示 SmartScreen，选择“更多信息 → 仍要运行”。
macOS 构建未做 Apple 公证，首次打开请右键 → 打开，或执行
`xattr -dr com.apple.quarantine /Applications/reCameraLab.app`。

## 三语界面

首次启动默认 **English**；在 **Settings → Interface language** 中可切换
**English / 简体中文 / 한국어**，选择“立即重启”后整个界面、提示、日志与
CLI 输出都会切换。

| English | 简体中文 | 한국어 |
| --- | --- | --- |
| <img src="docs/screenshots/en/settings.png" width="360"> | <img src="docs/screenshots/zh/settings.png" width="360"> | <img src="docs/screenshots/ko/settings.png" width="360"> |

所有密码与令牌输入框右侧都有“眼睛”按钮，一键查看当前明文。

## 烧录流程（与官方 OTA 一致）

1. SSH 连接设备（默认 `recamera` / `recamera`），`sudo` 提权；
2. 预检：reCamera 型号、eMMC 分区、目标分区容量、`/userdata` 空间与工具；
3. 可选暂停相机应用与 supervisor，上传速度提升数倍；
4. 如勾选清空用户数据，先清除录音/上传等用户文件；
5. 可选备份原机 `fip` / `boot` 到 `device-backups/`；
6. SSH 执行通道流式上传（非 SFTP），设备端 SHA256 校验；
7. 写入非活动 rootfs → `fip` → `boot.emmc`，每个镜像 MD5 回读；
8. 校验通过后应用固件配置（先在临时目录解压校验，失败保留原配置）；
9. `fw_setenv` 切换 A/B 启动槽，重启；
10. 等待设备稳定上线，复核启动槽与 `/etc/issue`；版本字符串不一致仅告警。

A/B 双分区保证：写入失败时设备仍从原分区启动；新固件连续启动失败 5 次
自动回滚。

## 固件包格式

- **OTA**：`fip.bin` + `boot.emmc` + `rootfs_ext4.emmc` + `md5sum.txt`
- **整包**：同上三个镜像（可含 `META/`），无 `md5sum.txt` 时自动计算 MD5
- **设备导出**：三个系统镜像 + 可选 `userdata_config.tar.gz`

导出的包可直接烧录到其它同型号设备。旧版本导出的包不含配置，重新导出一次
即可获得配置克隆能力。

## 命令行

CLI 适合脚本化与回归测试，使用设置中的界面语言（默认英文）：

```bash
python3 -m recameralab.cli discover --list-ifaces
python3 -m recameralab.cli info 192.168.42.1 -p recamera
python3 -m recameralab.cli flash 192.168.42.1 -p recamera \
        --firmware sg2002_reCamera_0.4.13_emmc_ota.zip
python3 -m recameralab.cli export 192.168.42.1 -p recamera   # 含配置
python3 -m recameralab.cli github --limit 5
```

- `flash`：默认 **不清空** 用户数据、默认应用固件配置；`--wipe` 恢复出厂，
  `--no-config` 只写系统镜像。
- `export`：默认打包设备配置；`--no-config` 只导出三个系统镜像。

## 从源码运行

```bash
git clone https://github.com/RobotXTeam/reCameraLab.git
cd reCameraLab
./install.sh        # 安装依赖 + 桌面入口
./run.sh            # 或 python3 app.py
```

依赖：Python 3.10+、PyQt5、paramiko、requests、psutil。

## 构建发行包

```bash
./packaging/build_deb.sh        # Linux deb
```

推送 `v*` tag 后，GitHub Actions 会分别构建 deb、Windows x86_64 与
macOS arm64，并自动附加到对应 Release：

```bash
git tag v1.0.2 && git push origin v1.0.2
```

## 质量与安全

- 所有写操作都有 MD5 回读校验；校验失败立即中止并保留原启动分区。
- 导出的固件包含整包 SHA256；烧录前在设备端复核。
- 每台设备凭据保存在 `config/devices.json`（0600）；导出凭据保存在
  `config/export-credentials.json`（0600）。
- 烧录前弹出确认框，列明设备、固件、是否清空数据、是否应用配置。
- 导出只做只读 `dd` / `tar`，不会修改设备。
- 数据目录：开发环境 `~/work/reCameraLab`；安装包使用
  `~/.local/share/reCameraLab`（macOS 为 `~/Library/Application Support`，
  Windows 为 `%APPDATA%`）。

## 已知限制

- 面向 SG2002 / eMMC 版 reCamera（8M BOOT / 2×512M ROOTFS / USERDATA）。
- USB-NCM 下行约 1 MB/s，导出 512 MB rootfs 约 8–10 分钟；含配置会额外增加
  时间，可在导出时关闭“包含设备配置”。
- 配置归档需要设备 `/userdata` 有足够剩余空间；空间不足会提前拒绝。
- macOS 构建未做 Apple 公证；Windows 构建未做代码签名。

## 测试

```bash
python3 -m unittest discover -s tests        # 47 项
python3 scripts/i18n_inventory.py --check    # 457/457 三语覆盖
python3 scripts/screenshots.py --lang en --demo
```

实机回归记录见 [`docs/TEST-LOG.md`](docs/TEST-LOG.md)。

## 许可证

[MIT](LICENSE)。reCamera 与 Seeed 是 Seeed Studio 的商标；本项目为独立工具。