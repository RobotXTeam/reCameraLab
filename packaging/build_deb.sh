#!/usr/bin/env bash
# Build a self-contained Debian package (PyInstaller one-dir + dpkg-deb).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

VERSION="$(python3 -c 'from recameralab.config import APP_VERSION; print(APP_VERSION)')"
ARCH="$(dpkg --print-architecture)"
NAME="recameralab_${VERSION}_${ARCH}"

python3 -m PyInstaller --noconfirm --clean --onedir \
    --name reCameraLab \
    --icon assets/icon.png \
    --add-data "assets:assets" \
    --collect-submodules paramiko \
    --collect-submodules cryptography \
    --collect-submodules psutil \
    app.py

STAGE="$ROOT/build/deb/$NAME"
rm -rf "$STAGE"
mkdir -p "$STAGE/DEBIAN" \
         "$STAGE/opt/recameralab" \
         "$STAGE/usr/bin" \
         "$STAGE/usr/share/applications" \
         "$STAGE/usr/share/icons/hicolor/512x512/apps" \
         "$STAGE/usr/share/doc/recameralab"

cp -a "$ROOT/dist/reCameraLab/." "$STAGE/opt/recameralab/"
ln -s /opt/recameralab/reCameraLab "$STAGE/usr/bin/recameralab"
cp packaging/linux/recameralab.desktop "$STAGE/usr/share/applications/recameralab.desktop"
cp assets/icon.png "$STAGE/usr/share/icons/hicolor/512x512/apps/recameralab.png"
if [ -f "docs/RELEASE-v${VERSION}.md" ]; then
    cp "docs/RELEASE-v${VERSION}.md" "$STAGE/usr/share/doc/recameralab/changelog.md"
else
    printf 'reCameraLab %s\n' "$VERSION" > "$STAGE/usr/share/doc/recameralab/changelog.md"
fi

INSTALLED_SIZE="$(du -sk "$STAGE/opt" | awk '{print $1}')"
cat > "$STAGE/DEBIAN/control" <<CONTROL
Package: recameralab
Version: ${VERSION}
Section: utils
Priority: optional
Architecture: ${ARCH}
Installed-Size: ${INSTALLED_SIZE}
Maintainer: reCameraLab contributors <recameralab@users.noreply.github.com>
Depends: libc6 (>= 2.35), libgl1, libglib2.0-0, libfontconfig1, fonts-noto-cjk, libx11-6, libx11-xcb1, libxcb1, libxcb-xinerama0, libxkbcommon0, libxkbcommon-x11-0, libdbus-1-3, libegl1
Homepage: https://github.com/RobotXTeam/reCameraLab
Description: Batch deployment console for Seeed reCamera
 reCameraLab discovers Seeed reCamera (SG2002/eMMC) units on the LAN or USB,
 flashes OTA/full firmware packages with read-back verification, exports a
 running device's firmware and configuration for cloning, and manages a local
 firmware library. The UI supports English, Simplified Chinese and Korean.
CONTROL

mkdir -p "$ROOT/dist"
DEB="$ROOT/dist/${NAME}.deb"
rm -f "$DEB"
dpkg-deb --root-owner-group --build "$STAGE" "$DEB"
# A truncated archive still has a valid control member; verify the full data
# listing and size before declaring success.
dpkg-deb --contents "$DEB" >/dev/null
SIZE="$(stat -c %s "$DEB")"
if [ "$SIZE" -lt 1048576 ]; then
    echo "ERROR: deb is suspiciously small ($SIZE bytes)" >&2
    exit 1
fi
echo "Built: $DEB ($((SIZE / 1024 / 1024)) MB)"
