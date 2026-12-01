# reCameraLab

面向 Seeed **reCamera（SG2002，eMMC）** 的桌面端批量部署工具。覆盖
「设备库 → 选择固件 → 一键批量烧录 → 配置克隆 → 重启校验」以及
「从设备导出当前固件 + 配置 → 复制到其它设备」的完整闭环。

当前版本：**v1.0.2**（2026-12-01）

![设备库](docs/screenshots/en/discovery.png)

![批量烧录](docs/screenshots/en/flash.png)

## v1.0.2 更新

- **设备库**：「设备发现」页更名为「设备库」，功能不变，继续支持网卡多选、
  状态自动刷新、单台详情与单台烧录。
- **固件导出 IP 默认值置灰**：导出页首次打开时设备 IP 预填
  `192.168.42.1`（USB 直连），以灰色显示；手动编辑或从设备列表选择后
  恢复为正常颜色。
- **应用名称与多语言**：应用名称统一为 **reCameraLab**（不再带中文后缀）。
  「设置 → 界面语言」提供 **English / 简体中文 / 한국어** 三种语言，
  首次启动默认英文；切换语言后可立即重启应用生效，界面、提示、日志与
  CLI 输出均会切换。
- **密码明文查看**：所有密码/令牌输入框右侧新增“眼睛”按钮，点击可在
  明文与暗文之间切换（设置页默认密码、批量烧录默认凭据、单台烧录凭据、
  手动添加设备、固件导出、GitHub Token）。
- **配置随固件克隆（批量部署核心）**：导出的固件包现在可以选择包含
  设备配置（`/userdata/.overlay_fs` + `/userdata/local`：网络、主机名、
  登录设置、已安装应用、Supervisor 应用状态等）。烧录时默认把配置写入
  目标设备，使多台设备的配置与导出设备完全一致，无需逐台手工修改。
  - 「烧录前清空用户数据（恢复出厂设置）」默认 **不勾选**；勾选后设备
    恢复出厂状态，不应用固件配置。
  - 不勾选时，烧录前会清除录音/上传等用户文件，写入镜像后应用固件包内
    的配置；配置解压会先在临时目录校验，损坏的归档不会破坏原配置。
- **不再默认清空用户数据**：`Settings.wipe_userdata` 默认 `False`；
  CLI 的 `flash` 也改为显式 `--wipe` 才清空。

## 功能

| 模块 | 能力 |
| --- | --- |
| 设备库 | 自动扫描所选网卡的 /24 网段（默认全部物理网卡）；每 20 秒自动刷新已保存设备的在线状态，也可手动刷新；支持 USB-NCM 直连（192.168.42.1）；支持手动添加 IP；可读取型号 / 版本 / SN；每行可直接查看 SSH 详情或单台烧录 |
| 固件库 | 导入本地 OTA / 整包 ZIP；从 GitHub `Seeed-Studio/reCamera-OS` 拉取官方 release 列表并下载；显示版本、来源、大小、SHA256；复选框多选删除 |
| 批量烧录 | 多选设备 + 选择固件，并发烧录（1–8）；逐台显示上传、写入、校验、重启进度；可选烧录前清空用户数据、应用固件内置配置、烧录前备份原机 fip/boot、暂停设备应用 |
| 固件导出 | 输入 IP / 账号 / 密码，只读抽取设备的 `fip.bin`、`boot.emmc`、`rootfs_ext4.emmc`，可选打包 `/userdata` 配置，生成可再次烧录的 OTA 包 |
| 运行日志 | 全流程日志落盘（开发环境 `~/work/reCameraLab/logs/`；客户安装默认 `~/.local/share/reCameraLab/logs/`） |

## 安装

### Debian / Ubuntu（deb）

```bash
sudo apt install ./recameralab_1.0.2_amd64.deb
recameralab          # 或从应用菜单启动 reCameraLab
```

deb 包内置 Python 运行时与 PyQt5，不依赖系统 Python。需要 Ubuntu 22.04+
（glibc ≥ 2.35）或同代 Debian。

### Windows（x86_64）

下载 `reCameraLab-1.0.2-windows-x86_64.zip`，解压后运行
`reCameraLab\reCameraLab.exe`。首次运行如提示 SmartScreen，选择“更多信息 →
仍要运行”。

### macOS（Apple Silicon / arm64）

下载 `reCameraLab-1.0.2-macos-arm64.zip`，解压得到 `reCameraLab.app`，
拖入“应用程序”。当前构建未做 Apple 公证；首次打开请右键 → 打开，或执行：

```bash
xattr -dr com.apple.quarantine /Applications/reCameraLab.app
```

### 从源码运行（开发）

```bash
cd ~/work/reCameraLab
./run.sh                     # 或 python3 app.py
```

依赖：Python 3.10+、PyQt5、paramiko、requests、psutil。`./install.sh` 会安装依赖并
写入桌面入口。psutil 用于 Windows / macOS 的网卡枚举。

## 界面语言

- 首次启动默认 **English**；「Settings → Language」可切换 English / 简体中文 /
  한국어。
- 语言保存在 `config/settings.json` 的 `language` 字段；切换后选择“立即重启”
  即可应用，未保存的其它设置不会丢失。
- 简体中文为源语言；英文、韩文翻译表位于 `recameralab/translations.py`，
  可用 `python3 scripts/i18n_inventory.py --check` 校验覆盖率。

## 设备识别方式

设备库不是只凭“IP 能 ping 通”或“22 端口开放”就认定设备，而是按以下顺序
访问 HTTP 80 端口并校验：

1. `GET /api/deviceMgr/queryDeviceInfo`，返回 JSON 的 `data.osName` 存在时，
   认定为 reCamera（识别方式记为 `supervisor-api`）；
2. 否则 `GET /api/version`，返回 `data`（字符串或含 `version` 的对象）时，
   认定为 reCamera（`version-api`）；
3. 最后 `GET /`，首页前 4 KB 含 `recamera` 关键字时才认定（`web-page`）；
4. 只有 22 端口开放、或以上三项都不匹配的主机 **不会** 被加入列表。

扫描范围是所选网卡各自的 /24 网段。GUI 默认选中所有物理网卡（USB-NCM
接口的 /24 已覆盖 `192.168.42.1`）；CLI 不带 `--iface` 时还会额外探测
`192.168.42.1`。

## 固件包格式与配置克隆

支持两种 ZIP：

- **OTA**：`fip.bin` + `boot.emmc` + `rootfs_ext4.emmc` + `md5sum.txt`；
- **整包**：同上三个镜像（可含 `META/`），无 `md5sum.txt` 时由本工具计算 MD5。

从设备导出时默认追加 `userdata_config.tar.gz`：

- 内容为 `/userdata/.overlay_fs`（`/etc`、`/home`、`/usr` 等目录的
  overlayfs 上层，包含网络、密码、主机名、已安装应用与 Node-RED flow）
  和 `/userdata/local`（Supervisor 应用状态、模型、camera.conf 等）；
- 排除日志、缓存、临时目录、swapfile 与浏览器会话；
- 烧录时默认解压到目标设备，使目标设备与导出设备的配置一致；解压前会
  先在 `/userdata/.recameralab-config` 校验归档，失败则保留原配置并中止。

> **安全提示**：包含配置的固件包会携带 `/etc/shadow`、SSH host key 以及
> 设备上的登录设置。请像对待设备密码一样保管这类固件包，不要公开上传。
> 开源仓库不包含任何固件包或用户配置。

## 烧录流程（与官方 OTA 一致）

1. SSH 连接设备（默认 `recamera` / `recamera`），`sudo` 提权；
2. 预检：确认 reCamera、eMMC 分区、目标分区容量、`/userdata` 空间、必要工具；
3. 可选暂停设备上的相机应用与 supervisor（释放 CPU，上传速度提升数倍）；
4. 如勾选「烧录前清空用户数据」，先清除 `/userdata` 中的录音/上传等用户文件
   （保留运行中的 overlay，保证烧录期间系统稳定）；
5. 可选备份原机 `fip` / `boot` 到 `device-backups/`；
6. 上传固件包并校验 SHA256（走 SSH 执行通道流式写入，比 SFTP 快 5–10 倍）；
7. 依次写入：`rootfs_ext4.emmc → 非活动 rootfs（p3/p4）`，
   再写 `fip.bin → /dev/mmcblk0boot0`、`boot.emmc → /dev/mmcblk0p1`
   （把共享的 boot/fip 放到最后，尽量缩短“新内核 + 旧 rootfs”窗口）；
8. 每个镜像写入后按包内 MD5 回读校验；
9. 如勾选「恢复出厂设置」，移除 `/userdata` 的 overlay 与全部数据；
   否则把固件包内的 `userdata_config.tar.gz` 解压到 `/userdata`；
10. `fw_setenv use_part_b` 切换到新槽位（`boot_cnt=0`、`boot_failed_limits=5`）；
11. 重启，等待设备稳定上线（supervisor ≥ 25s），复核启动分区与
    `/etc/issue`；配置克隆后若密码来自源设备，复核会尝试出厂密码与
    导出时保存的登录凭据。

A/B 双分区结构保证：写入失败时设备仍从原分区启动；新固件连续启动失败 5 次
也会自动回滚。

## 命令行（无界面，便于自动化/回归）

CLI 使用设置中的界面语言（默认英文）。常用命令：

```bash
python3 -m recameralab.cli discover --list-ifaces   # 查看本机网卡
python3 -m recameralab.cli discover --iface wlp0s20f3
python3 -m recameralab.cli info 192.168.42.1 -p recamera
python3 -m recameralab.cli flash 192.168.42.1 -p recamera \
        --firmware ~/固件/release-0.4.13/sg2002_reCamera_0.4.13_emmc_ota.zip
python3 -m recameralab.cli export 192.168.42.1 -p recamera   # 含配置
python3 -m recameralab.cli export 192.168.42.1 -p recamera --no-config
python3 -m recameralab.cli github --limit 5
```

- `flash`：默认 **不清空** 用户数据、默认应用固件配置；需要出厂状态时加
  `--wipe`，只写系统镜像时加 `--no-config`。
- `export`：默认打包设备配置；`--no-config` 只导出三个系统镜像。

## 数据与安全

- 默认凭据 `recamera / recamera`，可在「设置」页修改，也可在「批量烧录 →
  默认凭据」修改；两处共用同一组值。
- 每台设备的凭据保存在 `config/devices.json`（权限 0600）；导出时使用的
  登录凭据保存在 `config/export-credentials.json`（权限 0600），仅用于
  烧录后的启动分区复核。
- **凭据作用范围**：默认凭据只用于**新发现或手动添加**的设备；
  已发现设备使用 `devices.json` 中各自保存的密码。修改单台设备请用设备行
  「烧录」弹窗中的「保存凭据」；批量修改请到「批量烧录 → 默认凭据」并
  勾选“同时应用到当前列表中的所有设备”。
- 烧录前弹出确认框，列明设备、固件、是否清空数据、是否应用配置。
- 所有写操作都经过 MD5 回读校验，校验失败立即中止并保留原启动分区。
- 导出只做只读 `dd` / `tar`，不会修改设备。

## 构建发行包

```bash
# 本地 deb（需要 PyInstaller）
./packaging/build_deb.sh          # 输出 dist/recameralab_<版本>_<架构>.deb

# Windows x86_64 / macOS arm64 由 GitHub Actions 构建
git tag v1.0.2 && git push origin v1.0.2
```

`.github/workflows/release.yml` 会在 tag 推送后分别构建 deb、Windows zip、
macOS arm64 zip，并把它们附到对应的 GitHub Release。

## 已知限制

- USB-NCM 直连的下行带宽约 **1 MB/s**（设备→主机），导出 512 MB rootfs
  约需 8–10 分钟；若同时导出设备配置，时间会按配置体积增加。
- 配置归档在设备上临时生成，需要约等于配置体积的 `/userdata` 剩余空间；
  空间不足时导出会提前拒绝，可关闭“包含设备配置”后重试。
- 目前仅面向 SG2002 / eMMC 版 reCamera（分区布局 8M BOOT / 128K ENV /
  2×512M ROOTFS / 256M RESERVED / USERDATA）。
- macOS 构建未做 Apple 开发者签名/公证，首次打开需右键“打开”。
- Windows / macOS 使用 `psutil` 枚举网卡；Linux 使用 `ip` 命令。三个平台的
  烧录与导出流程一致。

## 测试

```bash
python3 -m unittest discover -s tests -v
python3 scripts/i18n_inventory.py --check
```

实机回归记录见 `docs/TEST-LOG.md`。

## 许可证

MIT，见 `LICENSE`。