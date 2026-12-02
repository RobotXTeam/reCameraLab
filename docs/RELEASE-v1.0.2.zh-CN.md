# reCameraLab v1.0.2

[English](https://github.com/RobotXTeam/reCameraLab/blob/v1.0.2/docs/RELEASE-v1.0.2.md) · **简体中文**

### 把“一台设备调好”，变成“一批设备开箱即用”

reCameraLab 是面向 Seeed reCamera（SG2002 / eMMC）的规模化部署控制台。
v1.0.2 带来批量部署最关键的一块拼图：**固件与配置一起克隆**。调好一台
样板机，导出的固件就带着网络、登录、应用与 Supervisor 状态；烧录到其它
设备后配置自动还原，不再需要逐台登录修改。

---

## 本次亮点

### 01 · 固件即配置，批量复制不再是半成品

- 导出固件时默认打包设备配置：`/userdata/.overlay_fs`（网络、主机名、
  登录设置、已安装应用、Node-RED flow）与 `/userdata/local`（Supervisor
  应用状态、模型、camera.conf、插件与 NAS 配置）。
- 烧录时默认应用配置，多台设备与样板机完全一致；日志、缓存、swapfile 与
  浏览器会话自动排除。
- 配置归档先在设备临时目录解压校验，成功后才替换旧配置；归档损坏时保留
  原配置并中止，不会留下“半套配置”。

### 02 · 更安全的默认值

- 「烧录前清空用户数据（恢复出厂设置）」默认 **关闭**。需要出厂状态时
  再勾选，且真正的 overlay 清理发生在写入完成、新固件启动之前。
- 整包 SHA256、镜像 MD5 回读、A/B 启动槽复核三重校验；任何一步失败立即
  停止，旧固件仍可启动。
- 烧录前自动列出设备、固件、是否清空、是否应用配置，避免误操作。

### 03 · 焕然一新的桌面体验

- 「设备发现」升级为 **设备库**：扫描、状态刷新、详情、单台烧录集中在一页。
- 所有密码与令牌输入框增加 **“眼睛”按钮**，一键查看明文，告别反复试错。
- 应用名称统一为 **reCameraLab**，更简洁、更专业。

### 04 · English / 简体中文 / 한국어

- 首次启动默认英文；在 **Settings → Interface language** 中切换语言，
  重启后整个界面、提示、日志与 CLI 输出同步切换。
- 458 条界面文案完成英/韩翻译，并对占位符、换行与格式做完整性校验。
- Qt 标准对话框按钮（确定/取消/是/否）也随语言本地化。

### 05 · 三个平台，一个工作流

| 平台 | 安装包 |
| --- | --- |
| Ubuntu 22.04+ / Debian | `recameralab_1.0.2_amd64.deb` |
| Windows x86_64 | `reCameraLab-1.0.2-windows-x86_64.zip` |
| macOS Apple Silicon | `reCameraLab-1.0.2-macos-arm64.zip` |

Windows / macOS 使用 `psutil` 枚举网卡，Linux 使用 `ip`；设备发现、烧录与
导出流程在三个平台保持一致。

---

## 适合谁

- **产线 / 代工**：样板机一次配置，整批烧录，节拍可控。
- **渠道 / 集成商**：按项目预制网络与应用，客户开箱即用。
- **实验室 / 教育**：批量部署模型与参数，配置零漂移。
- **售后换机**：刷入同版本固件，配置自动还原。

## 安装

```bash
# Ubuntu / Debian
sudo apt install ./recameralab_1.0.2_amd64.deb
recameralab
```

Windows 解压后运行 `reCameraLab.exe`；首次运行如提示 SmartScreen，选择
“更多信息 → 仍要运行”。

macOS 解压后拖入“应用程序”；未公证构建首次打开请右键 → 打开，或执行：

```bash
xattr -dr com.apple.quarantine /Applications/reCameraLab.app
```

## 升级提示

- 从 v1.0.1 升级：旧版本导出的固件包不含配置；如需配置克隆，请用 v1.0.2
  重新导出一次。
- 已有设置与设备列表会自动保留；首次启动语言默认英文，可在设置中切换。
- 「清空用户数据」默认值变为关闭；依赖旧默认行为的脚本请显式加 `--wipe`。

## 安全提示

含配置的固件包会携带 `/etc/shadow`、SSH host key 与设备登录设置，请像
对待设备密码一样保管，不要公开上传。开源仓库与发行包中不包含任何设备
固件或用户配置。

## 已知限制

- 面向 SG2002 / eMMC 版 reCamera；分区布局 8M BOOT / 2×512M ROOTFS / USERDATA。
- USB-NCM 下行约 1 MB/s，导出 512 MB rootfs 约 8–10 分钟；含配置会额外增加
  时间，可在导出时关闭“包含设备配置”。
- 配置归档需要设备 `/userdata` 有足够剩余空间；空间不足会提前拒绝。
- Windows 构建未做代码签名，macOS 构建未做 Apple 公证。

## 质量保障

- 47 项单元测试，覆盖配置包往返、清空默认值、语言覆盖/占位符、跨平台网卡枚举。
- 三语离屏 UI 截图与静态文案检查（英文/韩文界面无中文残留）。
- Linux deb 在本机完成启动与页面渲染验证；Windows / macOS 由 GitHub Actions
  原生构建，产物已核对架构与依赖。

---

**完整源码、构建脚本与更新记录：**
https://github.com/RobotXTeam/reCameraLab

MIT License · Made for the reCamera community.
