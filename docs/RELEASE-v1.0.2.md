# reCameraLab v1.0.2

面向 Seeed reCamera（SG2002 / eMMC）的批量部署桌面工具。本次更新聚焦批量部署
的配置一致性与多语言体验。

## 新增与改进

1. **设备库**：「设备发现」更名为「设备库」，扫描、状态刷新、详情与单台烧录
   保持不变。
2. **固件导出 IP 默认值置灰**：默认预填 `192.168.42.1`（USB 直连）并以灰色
   显示，手动编辑或从设备列表选择后恢复正常颜色。
3. **应用名称与多语言**：名称统一为 **reCameraLab**。「设置 → 界面语言」支持
   **English / 简体中文 / 한국어**，首次启动默认英文；切换后立即重启应用，
   界面、提示、日志与 CLI 全部切换。
4. **密码明文查看**：所有密码与令牌输入框增加“眼睛”按钮，可切换明文/暗文。
5. **固件配置克隆（批量部署核心）**：
   - 导出的固件包默认包含设备配置（`/userdata/.overlay_fs` + `/userdata/local`，
     即网络、主机名、登录设置、已安装应用与 Supervisor 状态）。
   - 烧录时默认把配置写入目标设备，多台设备烧同一个包后配置与导出设备一致，
     无需逐台手工修改。
   - 「烧录前清空用户数据（恢复出厂设置）」默认不勾选；勾选后设备恢复出厂，
     不应用固件配置。
   - 配置归档先在设备临时目录校验，损坏时保留原配置并中止，不会留下半套配置。
6. **构建与发行**：提供 Linux deb、Windows x86_64、macOS arm64 三种安装包，
   并开源全部源码与构建脚本。

## 安装包

| 平台 | 文件 |
| --- | --- |
| Ubuntu 22.04+ / Debian | `recameralab_1.0.2_amd64.deb` |
| Windows x86_64 | `reCameraLab-1.0.2-windows-x86_64.zip` |
| macOS Apple Silicon | `reCameraLab-1.0.2-macos-arm64.zip` |

```bash
sudo apt install ./recameralab_1.0.2_amd64.deb
recameralab
```

Windows 解压后运行 `reCameraLab\reCameraLab.exe`。macOS 解压后拖入“应用程序”，
未公证的构建首次打开请右键 → 打开，或执行
`xattr -dr com.apple.quarantine /Applications/reCameraLab.app`。

## 安全提示

包含配置的固件包会携带 `/etc/shadow`、SSH host key 与设备登录设置，请像对待
设备密码一样保管，不要公开上传。GitHub 仓库与发行包中不包含任何设备固件或
用户配置。

## 已知限制

- 配置归档需要设备 `/userdata` 有足够剩余空间；空间不足时导出会提前拒绝，
  可关闭“包含设备配置”后重试。
- USB-NCM 下行约 1 MB/s，导出 512 MB rootfs 约 8–10 分钟，配置会额外增加时间。
- macOS 构建未做 Apple 公证。
