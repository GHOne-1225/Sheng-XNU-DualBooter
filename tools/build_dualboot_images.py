#!/usr/bin/env python3
"""Wrap every official UniXNU boot-<ram>gb.img with the DualBooter selector.

The official boot image is read with tools/pack_dual_boot.py; the stock HyperOS
boot image supplies the untouched kernel bytes and Android v4 header. Outputs:
  boot-dualboot-<ram>gb.img, boot-dualboot-<ram>gb.json, SHA256SUMS,
  unixnu-patch.json (when supplied) and dualboot-build.json.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKER = ROOT / "tools" / "pack_dual_boot.py"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def boot_sort_key(path: Path) -> tuple[int, str]:
    match = re.search(r"(\d+)gb", path.name)
    return (int(match.group(1)) if match else 0, path.name)


def output_name(path: Path) -> str:
    stem = path.stem
    if stem.startswith("boot-") and stem != "boot-":
        return f"boot-dualboot-{stem[len('boot-'):]}.img"
    return "boot-dualboot.img"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--boot-dir", type=Path, required=True, help="official output .../boot directory")
    ap.add_argument("--stock-boot", type=Path, required=True, help="stock HyperOS boot.img")
    ap.add_argument("--selector", type=Path, default=ROOT / "firmware/selector/build/selector.bin")
    ap.add_argument("--output-dir", type=Path, required=True)
    ap.add_argument("--patch-report", type=Path, help="copy unixnu-patch.json into output")
    args = ap.parse_args(argv)

    boot_dir = args.boot_dir.resolve()
    stock_boot = args.stock_boot.resolve()
    selector = args.selector.resolve()
    output_dir = args.output_dir.resolve()
    if not boot_dir.is_dir():
        raise SystemExit(f"official boot directory not found: {boot_dir}")
    if not stock_boot.is_file():
        raise SystemExit(f"stock boot.img not found: {stock_boot}")
    if not selector.is_file():
        raise SystemExit(f"selector.bin not found: {selector} (run make selector first)")

    boots = sorted((p for p in boot_dir.glob("boot-*gb.img") if p.is_file()), key=boot_sort_key)
    if not boots:
        fallback = boot_dir / "boot.img"
        if fallback.is_file():
            boots = [fallback]
    if not boots:
        raise SystemExit(f"no boot-<ram>gb.img or boot.img found in {boot_dir}")

    output_dir.mkdir(parents=True, exist_ok=True)
    for stale in output_dir.glob("boot-dualboot-*"):
        if stale.is_file():
            stale.unlink()
    for stale_name in ("SHA256SUMS", "dualboot-build.json"):
        (output_dir / stale_name).unlink(missing_ok=True)

    entries = []
    for official in boots:
        out_img = output_dir / output_name(official)
        report_path = out_img.with_suffix(".json")
        cmd = [
            sys.executable, str(PACKER), "pack",
            "--stock-boot", str(stock_boot),
            "--official-boot", str(official),
            "--selector", str(selector),
            "-o", str(out_img),
            "--report", str(report_path),
        ]
        subprocess.run(cmd, check=True)
        entries.append({
            "official_boot": official.name,
            "official_sha256": sha256_file(official),
            "dualboot_image": out_img.name,
            "dualboot_sha256": sha256_file(out_img),
            "dualboot_bytes": out_img.stat().st_size,
            "report": report_path.name,
        })

    patch_copy = None
    if args.patch_report and args.patch_report.is_file():
        patch_copy = output_dir / "unixnu-patch.json"
        shutil.copyfile(args.patch_report, patch_copy)

    files = sorted(p for p in output_dir.iterdir() if p.is_file() and p.name != "SHA256SUMS")
    (output_dir / "SHA256SUMS").write_text(
        "".join(f"{sha256_file(p)}  {p.name}\n" for p in files), encoding="utf-8"
    )
    summary = {
        "stock_boot": str(stock_boot),
        "stock_boot_sha256": sha256_file(stock_boot),
        "selector": str(selector),
        "selector_sha256": sha256_file(selector),
        "patch_report": patch_copy.name if patch_copy else None,
        "images": entries,
    }
    (output_dir / "dualboot-build.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(f"built {len(entries)} dual-boot image(s) in {output_dir}")
    for entry in entries:
        print(f"  {entry['dualboot_image']} ({entry['dualboot_bytes']} bytes) sha256 {entry['dualboot_sha256']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
