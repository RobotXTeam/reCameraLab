# reCameraLab v1.0.2

**English** · [简体中文](https://github.com/RobotXTeam/reCameraLab/blob/v1.0.2/docs/RELEASE-v1.0.2.zh-CN.md)

### Turn “configure one camera” into “ship a batch ready to run”

reCameraLab is a deployment console for Seeed reCamera (SG2002 / eMMC).
v1.0.2 delivers the missing piece for real batch deployment: **clone firmware
and configuration together**. Configure one golden sample, export it with its
network, login, applications and Supervisor state, then flash the rest of the
batch — no per-unit setup.

---

## Highlights

### 01 · Firmware *is* configuration

- Export bundles device configuration by default: `/userdata/.overlay_fs`
  (network, hostname, login settings, installed apps, Node-RED flows) and
  `/userdata/local` (Supervisor app state, models, camera.conf, add-ons, NAS).
- Flashing applies it automatically, so every unit matches the golden sample.
  Logs, caches, swap file and browser sessions are excluded.
- The archive is staged and validated on-device before replacing the old
  configuration; a corrupt archive keeps the original config and aborts safely.

### 02 · Safer defaults

- **“Erase user data before flashing (factory reset)” is off by default.** Enable
  it only when you need a factory-fresh unit; the overlay cleanup happens before
  the new firmware boots.
- Package SHA256, per-image MD5 read-back and A/B boot-slot verification. Any
  failure stops the flash and leaves the original firmware bootable.
- A confirmation dialog lists devices, firmware, wipe and configuration choices
  before anything is written.

### 03 · A cleaner desktop experience

- **Device Library** replaces “Device Discovery”: scan, status refresh, details
  and single-device flashing in one place.
- An **eye button** on every password and token field reveals the current value.
- The application is simply **reCameraLab** — simpler and more professional.

### 04 · English / 简体中文 / 한국어

- First launch defaults to **English**; switch in
  **Settings → Interface language** and restart to apply it across the UI,
  dialogs, logs and CLI.
- 457 strings translated into English and Korean, with placeholder, newline and
  format validation.
- Qt standard dialog buttons (OK / Cancel / Yes / No) are localized as well.

### 05 · Three platforms, one workflow

| Platform | Package |
| --- | --- |
| Ubuntu 22.04+ / Debian | `recameralab_1.0.2_amd64.deb` |
| Windows x86_64 | `reCameraLab-1.0.2-windows-x86_64.zip` |
| macOS Apple Silicon | `reCameraLab-1.0.2-macos-arm64.zip` |

Windows and macOS use `psutil` for NIC enumeration; Linux uses `ip`. Discovery,
flashing and export behave the same on all three.

---

## Who it is for

- **Production lines / OEMs**: configure a sample once, flash the batch.
- **Channel partners / integrators**: preload the network and apps per project.
- **Labs / education**: deploy models and parameters with zero drift.
- **RMA / replacement**: flash the same firmware; configuration returns.

## Install

```bash
# Ubuntu / Debian
sudo apt install ./recameralab_1.0.2_amd64.deb
recameralab
```

Windows: unzip and run `reCameraLab.exe`; if SmartScreen appears, choose
**More info → Run anyway**.

macOS: unzip and drag `reCameraLab.app` to Applications. The build is not
notarized; right-click → Open, or run:

```bash
xattr -dr com.apple.quarantine /Applications/reCameraLab.app
```

## Upgrade notes

- From v1.0.1: packages exported by the old version do not contain the
  `/userdata` configuration archive. Their built-in rootfs configuration is
  still applied when flashing. To clone the full runtime configuration,
  re-export once with v1.0.2.
- Existing settings and device lists are preserved. The first launch defaults to
  English; change it in Settings.
- “Erase user data” now defaults to off. Scripts that relied on the old default
  should pass `--wipe` explicitly.

## Security

A configuration-carrying package contains `/etc/shadow`, SSH host keys and
device login settings. Treat it like a device password and never upload it
publicly. This repository and its release assets contain no firmware or user
configuration.

## Known limitations

- Targets SG2002 / eMMC reCamera (8M BOOT / 2×512M ROOTFS / USERDATA).
- USB-NCM downlink is about 1 MB/s; a 512 MB rootfs export takes 8–10 minutes.
  Bundling configuration adds time; turn it off when not needed.
- Configuration archiving needs enough free `/userdata` space; the exporter
  rejects early when space is insufficient.
- Windows builds are not code-signed; macOS builds are not notarized.

## Quality assurance

- 47 unit tests covering config-package round trips, wipe defaults, translation
  coverage/placeholders and cross-platform NIC enumeration.
- Offscreen UI screenshots and static text checks in all three languages.
- The Linux deb is launched and rendered locally; Windows and macOS are built
  natively by GitHub Actions, with architecture and dependencies verified.

---

**Source, build scripts and full changelog:**
https://github.com/RobotXTeam/reCameraLab

MIT License · Made for the reCamera community.