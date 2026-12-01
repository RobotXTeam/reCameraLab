#!/usr/bin/env bash
# Install runtime dependencies and the desktop entry.
set -euo pipefail
cd "$(dirname "$0")"

python3 -m pip install --user -r requirements.txt

APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
cat > "$APPS/recameralab.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=reCameraLab
Name[zh_CN]=reCameraLab 批量部署工具
Comment=Batch discovery, flashing and firmware export for reCamera devices
Comment[zh_CN]=reCamera 设备批量发现、烧录与固件导出
Exec=$(pwd)/run.sh
Icon=$(pwd)/assets/icon.png
Terminal=false
Categories=Utility;
DESKTOP
chmod +x run.sh
echo "已安装。可从应用菜单启动 reCameraLab，或运行 ./run.sh"
