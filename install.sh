#!/usr/bin/env bash
# Install runtime dependencies and the desktop entry (development install).
set -euo pipefail
cd "$(dirname "$0")"

python3 -m pip install --user -r requirements.txt

APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
cat > "$APPS/recameralab.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=reCameraLab
Comment=Batch discovery, flashing and firmware export for reCamera devices
Comment[zh_CN]=reCamera 设备批量发现、烧录与固件导出
Comment[ko]=reCamera 장치 일괄 검색, 플래시 및 펌웨어 내보내기
Exec=$(pwd)/run.sh
Icon=$(pwd)/assets/icon.png
Terminal=false
Categories=Utility;
StartupWMClass=reCameraLab
DESKTOP
chmod +x run.sh
echo "已安装 / Installed. 从应用菜单启动 reCameraLab，或运行 / launch from the app menu or run: ./run.sh"
