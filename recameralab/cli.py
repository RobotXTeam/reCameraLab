"""Headless CLI for the reCameraLab tools (also used by tests)."""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .config import Settings
from .devices import Device, discover, local_interfaces, ssh_probe
from .exporter import Exporter
from .firmware import FirmwareLibrary, GitHubClient, import_to_library, package_sha256
from .flash import Flasher


def _print(msg: str) -> None:
    print(msg, flush=True)


def cmd_discover(args) -> int:
    settings = Settings.load()
    if args.list_ifaces:
        ifaces = local_interfaces()
        if not ifaces:
            print("未检测到可用网卡")
            return 1
        print(f"{'网卡':<18}{'类型':<10}{'地址':<20}{'状态'}")
        for i in ifaces:
            print(f"{i.name:<18}{i.kind_label:<10}{i.ip + '/' + str(i.prefix):<20}{i.state}")
        return 0
    ifaces = None
    if args.iface:
        available = local_interfaces()
        known = {i.name for i in available} | {i.key for i in available}
        missing = [name for name in args.iface if name not in known]
        if missing:
            print("未找到网卡: " + ", ".join(missing))
            print("可用网卡: " + ", ".join(i.name for i in available))
            return 1
        ifaces = [i for i in available
                  if i.name in args.iface or i.key in args.iface]
    devices = discover(
        ifaces=ifaces,
        workers=settings.scan_workers,
        progress=lambda d, t: _print(f"\r扫描 {d}/{t}") if args.verbose else None,
        default_user=settings.default_user,
        default_password=settings.default_password,
    )
    if args.json:
        print(json.dumps([d.to_dict() for d in devices], ensure_ascii=False, indent=2))
    else:
        print(f"{'IP':<16}{'版本':<10}{'型号':<28}{'SN'}")
        for d in devices:
            print(f"{d.ip:<16}{d.version:<10}{d.model:<28}{d.sn}")
    return 0


def cmd_info(args) -> int:
    settings = Settings.load()
    user = args.user if args.user is not None else settings.default_user
    password = (args.password if args.password is not None
                else settings.default_password)
    dev = Device(ip=args.ip, user=user, password=password)
    info = ssh_probe(dev)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    return 0


def cmd_flash(args) -> int:
    settings = Settings.load()
    lib = FirmwareLibrary()
    path = Path(args.firmware)
    from .firmware import FirmwareError
    pkg = next((p for p in lib.packages if Path(p.path) == path.resolve()), None)
    if not pkg:
        try:
            pkg = import_to_library(path, lib)
        except FirmwareError as exc:
            print(f"固件包无效: {exc}")
            return 1
    if not pkg.sha256:
        _print("计算固件包 SHA256…")
        package_sha256(pkg, progress=lambda d, t: None)
        lib.save()
    user = args.user if args.user is not None else settings.default_user
    password = (args.password if args.password is not None
                else settings.default_password)
    dev = Device(
        ip=args.ip,
        user=user,
        password=password,
        version=args.old_version or "",
    )
    last = {"t": 0.0}

    def progress(pct: float, text: str) -> None:
        now = time.monotonic()
        if now - last["t"] > 0.5 or pct >= 100:
            last["t"] = now
            print(f"\r[{pct:5.1f}%] {text:<50}", end="", flush=True)

    flasher = Flasher(
        dev, pkg,
        wipe_userdata=not args.no_wipe,
        keep_backup=not args.no_backup,
        quiesce=not args.no_quiesce,
        progress=progress,
        log=lambda m: print(f"\n{m}"),
    )
    res = flasher.run()
    print()
    if args.json:
        print(json.dumps(res.__dict__, ensure_ascii=False, indent=2))
    else:
        print(f"{'成功' if res.ok else '失败'}: {res.message}")
    return 0 if res.ok else 1


def cmd_export(args) -> int:
    settings = Settings.load()
    user = args.user if args.user is not None else settings.default_user
    password = (args.password if args.password is not None
                else settings.default_password)
    dev = Device(ip=args.ip, user=user, password=password)
    last = {"t": 0.0}

    def progress(pct: float, text: str) -> None:
        now = time.monotonic()
        if now - last["t"] > 0.5 or pct >= 100:
            last["t"] = now
            print(f"\r[{pct:5.1f}%] {text:<50}", end="", flush=True)

    exp = Exporter(dev, output_dir=Path(args.out) if args.out else None,
                   progress=progress, log=lambda m: print(f"\n{m}"))
    res = exp.run()
    print()
    if res.ok and res.package:
        lib = FirmwareLibrary()
        lib.add(res.package)
        print(f"成功: {res.package.path}")
        print(f"版本: {res.package.version}  大小: {res.package.size}")
    else:
        print(f"失败: {res.message}")
    return 0 if res.ok else 1


def cmd_import(args) -> int:
    from .firmware import FirmwareError
    lib = FirmwareLibrary()
    try:
        pkg = import_to_library(args.path, lib)
    except FirmwareError as exc:
        print(f"导入失败: {exc}")
        return 1
    package_sha256(pkg)
    lib.save()
    print(f"已导入 {pkg.path}\n版本 {pkg.version}  类型 {pkg.kind}  大小 {pkg.size}")
    return 0


def cmd_github(args) -> int:
    settings = Settings.load()
    gh = GitHubClient(settings.github_repo, settings.github_token, settings.proxy)
    for rel in gh.releases(limit=args.limit):
        ota = [a for a in rel["assets"] if a["is_ota"]]
        print(f"{rel['tag']:<10} {rel['published'][:10]}  " +
              ", ".join(a["name"] for a in ota))
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="recameralab")
    sub = ap.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("discover")
    d.add_argument("--json", action="store_true")
    d.add_argument("--verbose", action="store_true")
    d.add_argument("--iface", action="append", default=[],
                   help="只扫描指定网卡（可重复，例如 wlp0s20f3）")
    d.add_argument("--list-ifaces", action="store_true", help="列出本机可用网卡后退出")
    d.set_defaults(func=cmd_discover)

    i = sub.add_parser("info")
    i.add_argument("ip")
    i.add_argument("--user", default=None, help="默认取设置中的用户名")
    i.add_argument("-p", "--password", help="默认取设置中的密码")
    i.set_defaults(func=cmd_info)

    f = sub.add_parser("flash")
    f.add_argument("ip")
    f.add_argument("--firmware", required=True)
    f.add_argument("--user", default=None, help="默认取设置中的用户名")
    f.add_argument("-p", "--password", help="默认取设置中的密码")
    f.add_argument("--old-version")
    f.add_argument("--no-wipe", action="store_true")
    f.add_argument("--no-backup", action="store_true")
    f.add_argument("--no-quiesce", action="store_true")
    f.add_argument("--json", action="store_true")
    f.set_defaults(func=cmd_flash)

    e = sub.add_parser("export")
    e.add_argument("ip")
    e.add_argument("--user", default=None, help="默认取设置中的用户名")
    e.add_argument("-p", "--password", help="默认取设置中的密码")
    e.add_argument("-o", "--out")
    e.set_defaults(func=cmd_export)

    imp = sub.add_parser("import")
    imp.add_argument("path")
    imp.set_defaults(func=cmd_import)

    g = sub.add_parser("github")
    g.add_argument("--limit", type=int, default=10)
    g.set_defaults(func=cmd_github)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())