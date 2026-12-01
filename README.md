# reCameraLab

面向 Seeed **reCamera（SG2002）** 的桌面端批量部署工具。浅色界面，覆盖
「发现设备 → 选择固件 → 一键批量烧录 → 清空数据 → 重启校验」以及
「从设备导出当前固件 → 复制到其它设备」的完整闭环。

当前版本：**v1.0.1**（2026-11-30）

![设备发现](docs/screenshots/discovery.png)

![批量烧录](docs/screenshots/flash.png)

## v1.0.1 更新

- **扫描网卡可选**：设备发现页新增网卡下拉菜单，按有线网口 / USB 网口 /
  Wi-Fi / 虚拟网卡分组列出本机地址，可多选、全选或只选某一块网卡。
- **单台直接烧录**：设备列表每一行新增「详情」「烧录」按钮。点击「烧录」
  弹出基础配置（固件包、登录凭据、清空用户数据、备份 fip/boot、暂停应用），
  无需跳转到批量烧录页即可烧录这一台设备；登录凭据默认填入设置页的默认值，
  可直接修改并「保存凭据」（无需先烧录）。
- **在线状态自动刷新**：设备发现页每 20 秒探测一次已保存设备的在线状态，
  新增「刷新状态」按钮可立即刷新；批量烧录页的「刷新设备」也会重新探测。
  离线设备重新上线后会自动变回在线，无需重新扫描网段。
- **导出固件可直接烧录**：导出时自动计算整包 SHA256；旧导出包缺少 SHA256
  时，烧录线程会自动补算并保存，不会再提示“请重新导入”。
- **设备凭据修正**：新发现的设备现在会使用「设置」中的默认用户名/密码；
  已发现设备仍保留各自保存的凭据。默认凭据入口已移到「批量烧录 → 默认凭据」
  （与设置页共用同一组值），可一次应用到设备列表；单台设备也可在「烧录」
  弹窗中直接保存凭据。
- **设备详情有反馈**：`设备详情` 会弹出窗口，通过 SSH 读取主机名、内核、
  `/etc/issue`、根分区、A/B 启动槽、用户数据空间、eMMC 设备与固件构建信息；
  失败时在窗口内直接显示原因（如密码错误）。
- **固件库多选删除**：每个固件包前增加复选框，勾选后整行保持绿色高亮，
  右上角「删除已选」一次删除一个或多个固件包。

## 功能

| 模块 | 能力 |
| --- | --- |
| 设备发现 | 自动扫描所选网卡的 /24 网段（默认全部物理网卡）；每 20 秒自动刷新已保存设备的在线状态，也可手动刷新；支持 USB-NCM 直连（192.168.42.1）；支持手动添加 IP；可读取型号 / 版本 / SN；每行可直接查看 SSH 详情或单台烧录 |
| 固件库 | 导入本地 OTA / 整包 ZIP；从 GitHub `Seeed-Studio/reCamera-OS` 拉取官方 release 列表并下载；显示版本、来源、大小、SHA256；复选框多选删除 |
| 批量烧录 | 多选设备 + 选择固件，并发烧录（1–8）；逐台显示上传、写入、校验、重启进度；可选清空用户数据、烧录前备份原机 fip/boot |
| 固件导出 | 输入 IP / 账号 / 密码，只读抽取设备的 `fip.bin`、`boot.emmc`、`rootfs_ext4.emmc` 并打包为可再次烧录的 OTA 包 |
| 运行日志 | 全流程日志落盘（`~/work/reCameraLab/logs/recameralab.log`） |

## 设备识别方式

设备发现不是只凭“IP 能 ping 通”或“22 端口开放”就认定设备，而是按以下顺序
访问 HTTP 80 端口并校验：

1. `GET /api/deviceMgr/queryDeviceInfo`，返回 JSON 的 `data.osName` 存在时，
   认定为 reCamera（识别方式记为 `supervisor-api`）；
2. 否则 `GET /api/version`，返回 `data`（字符串或含 `version` 的对象）时，
   认定为 reCamera（`version-api`）；
3. 最后 `GET /`，首页前 4 KB 含 `recamera` 关键字时才认定（`web-page`）；
4. 只有 22 端口开放、或以上三项都不匹配的主机 **不会** 被加入列表。

扫描范围是所选网卡各自的 /24 网段。GUI 默认选中所有物理网卡（USB-NCM
接口的 /24 已覆盖 `192.168.42.1`）；CLI 不带 `--iface` 时还会额外探测
`192.168.42.1`。设备详情窗口中的「识别方式」会显示该设备是通过哪一步被识别的。

## 网卡选择

- 下拉菜单会列出：有线网口、USB 网口、Wi-Fi、虚拟网卡（例如 VPN），
  每一项显示地址与连接状态；
- 支持多选、`全选（所有网卡）`、`仅物理网卡`；
- 默认只选物理网卡，VPN / 虚拟网卡需手动勾选；
- 手动调整后会保存在 `config/settings.json`（`scan_ifaces`），下次启动继续使用；
- 扫描按网卡所在 /24 探测，不绑定源地址；同一台主机有多个地址时会分条列出。

## 烧录流程（与官方 OTA 一致）

1. SSH 连接设备（默认 `recamera` / `recamera`），`sudo` 提权；
2. 预检：确认 reCamera、eMMC 分区、目标分区容量、`/userdata` 空间、必要工具；
3. 可选暂停设备上的相机应用与 supervisor（释放 CPU，上传速度提升数倍）；
4. 上传固件包并校验 SHA256（走 SSH 执行通道流式写入，比 SFTP 快 5–10 倍）；
5. 可选备份原机 `fip` / `boot` 到 `~/work/reCameraLab/device-backups/`；
6. 依次写入：`rootfs_ext4.emmc → 非活动 rootfs（p3/p4）`，
   再写 `fip.bin → /dev/mmcblk0boot0`、`boot.emmc → /dev/mmcblk0p1`
   （把共享的 boot/fip 放到最后，尽量缩短“新内核 + 旧 rootfs”窗口）；
7. 每个镜像写入后按包内 MD5 回读校验；
8. `fw_setenv use_part_b` 切换到新槽位（`boot_cnt=0`、`boot_failed_limits=5`）；
9. 可选清空 `/userdata`（恢复出厂状态）；
10. 重启，等待设备以目标版本稳定上线（supervisor ≥ 25s）后判定成功。

A/B 双分区结构保证：写入失败时设备仍从原分区启动；新固件连续启动失败 5 次
也会自动回滚。

## 固件包格式

支持两种 ZIP：

- **OTA**：`fip.bin` + `boot.emmc` + `rootfs_ext4.emmc` + `md5sum.txt`；
- **整包**：同上三个镜像（可含 `META/`），无 `md5sum.txt` 时由本工具计算 MD5。

导出的固件包与 OTA 完全一致，可直接烧录到其它同型号设备。
导出时会自动计算整包 SHA256；旧导出包若缺少该记录，烧录线程会自动补算并
写回固件库，不需要重新导入。若补算失败，请检查 ZIP 是否完整、文件是否可读。

## 运行

```bash
cd ~/work/reCameraLab
python3 app.py          # 或 ./run.sh
```

桌面入口：应用菜单中的 **reCameraLab**（已安装到
`~/.local/share/applications/recameralab.desktop`）。

依赖：Python 3.10+、PyQt5、paramiko、requests。

## 命令行（无界面，便于自动化/回归）

```bash
python3 -m recameralab.cli discover --list-ifaces   # 查看本机网卡
python3 -m recameralab.cli discover --iface wlp0s20f3
python3 -m recameralab.cli discover                 # 全部网卡
python3 -m recameralab.cli info 192.168.42.1 -p recamera
python3 -m recameralab.cli flash 192.168.42.1 -p recamera \
        --firmware ~/固件/release-0.4.13/sg2002_reCamera_0.4.13_emmc_ota.zip
python3 -m recameralab.cli export 192.168.42.1 -p recamera
python3 -m recameralab.cli github --limit 5
```

## 数据与安全

- 默认凭据 `recamera / recamera`，可在「设置」页修改，也可在「批量烧录 →
  默认凭据」修改；两处共用同一组值。
  每台设备的凭据保存在 `~/work/reCameraLab/config/devices.json`（权限 0600）。
- **凭据作用范围**：默认凭据只用于**新发现或手动添加**的设备；
  已发现设备使用 `devices.json` 中各自保存的密码。修改单台设备请用设备行
  「烧录」弹窗中的「保存凭据」；批量修改请到「批量烧录 → 默认凭据」并
  勾选“同时应用到当前列表中的所有设备”（会列出将被覆盖的设备并二次确认）。
- 烧录前弹出确认框，列明设备与固件；烧录中禁止退出（需二次确认）。
- 所有写操作都经过 MD5 回读校验，校验失败立即中止并保留原启动分区。
- 导出只做只读 `dd`，不会修改设备。

## 提示“用户名或密码错误”怎么办

1. 确认设备当前 SSH 密码确实可用（可用 `info` 命令或网页终端验证）。
2. 单台修复：在设备发现页点击该行的「烧录」，修改“登录凭据”后点「保存凭据」。
3. 批量修复：到「批量烧录」页点击「默认凭据」，填入密码并勾选
   “同时应用到当前列表中的所有设备”，确认覆盖后重试。
4. 注意：仅在「设置」页修改默认密码不会自动覆盖已发现设备；设置页与
   「批量烧录 → 默认凭据」共用同一组默认值。

## 版本判定

烧录成功以「设备已稳定上线 + 启动分区等于新写入槽位」为准。部分官方镜像的
supervisor API 会返回厂商内部包名（例如 0.2.6 镜像自报 0.2.4），因此工具同时
读取 `/etc/issue`，两者任一匹配即视为版本正确，不一致时只给出告警。

## 已知限制

- USB-NCM 直连的下行带宽约 **1 MB/s**（设备→主机），因此导出 512 MB rootfs
  约需 8–10 分钟；上行约 5 MB/s，烧录上传较快。
- 不同批次的设备出厂密码可能不同，可在设备行的「烧录」弹窗或「批量烧录 →
  默认凭据」中逐台/批量指定。
- 目前仅面向 SG2002 / eMMC 版 reCamera（分区布局 8M BOOT / 128K ENV /
  2×512M ROOTFS / 256M RESERVED / USERDATA）。

## 测试

```bash
python3 -m unittest discover -s tests -v
```

实机回归记录见 `docs/TEST-LOG.md`。