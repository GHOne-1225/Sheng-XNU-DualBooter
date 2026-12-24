#!/usr/bin/env python3
"""Create unixnu-root.img locally with .vroot hash tables, without compiling boot.

Requires Python 3.11+, macOS `hdiutil`, and the official UniXNU / UniXNU-sheng
checkouts.  If the IPSW ships AEA-encrypted disk images, the `ipsw` CLI is also
needed to fetch their decryption keys.

The .vroot tables are deterministic: for each 4096-byte block of the window's
raw disk image, store SHA-256(block).  The signed policy header shipped in
UniXNU-sheng/scripts/policies/<profile>/<window>/manifest.header.bin contains
the image digest and the digest of the complete table, so every generated table
is verified against the official signed header before the official
`unixnu build userdata` command embeds it as an --object.
"""
from __future__ import annotations

import argparse
import hashlib
import shlex
import shutil
import struct
import sys
from pathlib import Path

BLOCK = 4096
HEADER_BYTES = 544
MIN_PARTITION_GIB = 64
DEFAULT_PARTITION_GIB = 128
HEADER_STRUCT = struct.Struct("<8s4I2Q16s32s32s32sQ")
HEADER_MAGIC = b"VROOT01\0"


def partition_bytes(gib: int) -> int:
    if gib < MIN_PARTITION_GIB:
        raise SystemExit(f"--partition-gib must be at least {MIN_PARTITION_GIB} GiB, got {gib}")
    return gib << 30


def parse_header(header: bytes) -> dict:
    if len(header) != HEADER_BYTES:
        raise SystemExit(f"policy header must be {HEADER_BYTES} bytes, got {len(header)}")
    (
        magic,
        version,
        header_size,
        block_bytes,
        flags,
        image_bytes,
        block_count,
        volume_uuid,
        image_sha256,
        table_sha256,
        anchor_sha256,
        generation,
    ) = HEADER_STRUCT.unpack_from(header, 0)
    if magic != HEADER_MAGIC or version != 1 or header_size != 160 or block_bytes != BLOCK:
        raise SystemExit("unsupported verified-root policy header")
    return {
        "image_bytes": image_bytes,
        "block_count": block_count,
        "volume_uuid": volume_uuid,
        "image_sha256": image_sha256.hex(),
        "table_sha256": table_sha256.hex(),
        "anchor_sha256": anchor_sha256.hex(),
        "generation": generation,
    }


def hash_chunks(chunks, table_file=None) -> tuple[int, int, str, str]:
    """Hash raw image chunks into the per-block table; return size/count/sha256s."""
    image_hash = hashlib.sha256()
    table_hash = hashlib.sha256()
    count = 0
    total = 0
    buffer = bytearray()
    for chunk in chunks:
        if not chunk:
            continue
        total += len(chunk)
        image_hash.update(chunk)
        buffer.extend(chunk)
        usable = len(buffer) - (len(buffer) % BLOCK)
        if not usable:
            continue
        view = memoryview(buffer)
        try:
            for offset in range(0, usable, BLOCK):
                digest = hashlib.sha256(view[offset : offset + BLOCK]).digest()
                table_hash.update(digest)
                if table_file is not None:
                    table_file.write(digest)
                count += 1
        finally:
            view.release()
        del buffer[:usable]
    if buffer:
        digest = hashlib.sha256(buffer).digest()
        table_hash.update(digest)
        if table_file is not None:
            table_file.write(digest)
        count += 1
    return total, count, image_hash.hexdigest(), table_hash.hexdigest()


def load_policy(policy_dir: Path, window: str, board_root: dict) -> dict:
    directory = policy_dir / window
    header_path = directory / "manifest.header.bin"
    key_path = directory / "trusted-key.bin"
    record_path = directory / "verification.json"
    if not header_path.is_file() or not key_path.is_file():
        raise SystemExit(f"missing shipped root policy for {window}: {directory}")
    header = parse_header(header_path.read_bytes())
    key = key_path.read_bytes()
    if len(key) != 395 or hashlib.sha256(key).hexdigest() != header["anchor_sha256"]:
        raise SystemExit(f"{window}: trusted-key.bin does not match the signed header anchor")
    prefix = window.lower()
    pinned_image = board_root.get(prefix + "_image_sha256")
    pinned_uuid = board_root.get(prefix + "_volume_uuid")
    if pinned_image and pinned_image != header["image_sha256"]:
        raise SystemExit(f"{window}: signed header image digest differs from the OS profile pin")
    if pinned_uuid:
        actual_uuid = str(__import__("uuid").UUID(bytes=header["volume_uuid"])).upper()
        if actual_uuid != str(pinned_uuid).upper():
            raise SystemExit(f"{window}: signed header volume UUID differs from the OS profile pin")
    if record_path.is_file():
        import json

        record = json.loads(record_path.read_text())
        if (record.get("image_sha256") != header["image_sha256"]
                or str(record.get("volume_uuid", "")).upper() != str(__import__("uuid").UUID(bytes=header["volume_uuid"])).upper()
                or record.get("trusted_key_sha256") != hashlib.sha256(key).hexdigest()):
            raise SystemExit(f"{window}: verification.json disagrees with the shipped signed policy header")
    return header


def find_policy_dir(unixnu: Path, device: Path, profile_name: str | None, build_id: str | None) -> Path:
    candidates = []
    for base in (device, unixnu):
        if profile_name:
            candidates.append(base / "scripts" / "policies" / profile_name)
        if build_id:
            candidates.extend(sorted(base.glob(f"scripts/policies/*{build_id}*")))
    for candidate in candidates:
        if (candidate / "OS" / "manifest.header.bin").is_file():
            return candidate
    raise SystemExit(
        "shipped root policies not found under UniXNU-sheng/scripts/policies or UniXNU/scripts/policies"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--unixnu", type=Path, default=Path("UniXNU"), help="UniXNU checkout (default: ./UniXNU)")
    parser.add_argument("--device", type=Path, default=Path("UniXNU-sheng"), help="UniXNU-sheng checkout (default: ./UniXNU-sheng)")
    parser.add_argument("--os", default="macos-27", help="OS profile passed to unixnu build userdata (default: macos-27)")
    parser.add_argument("--ipsw", help="IPSW path or https URL (default: board/profile IPSW URL)")
    parser.add_argument("--partition-gib", type=int, help="unixnu GPT partition size in GiB (minimum 64, default 128); output is a full-partition Android sparse image of exactly this logical size")
    parser.add_argument("--raw", action="store_true", help="write the raw root image (~16-17 GiB) instead of the full-partition Android sparse image")
    parser.add_argument("--output", type=Path, default=Path("unixnu-root.img"), help="output image path (default: ./unixnu-root.img)")
    parser.add_argument("--vroot-dir", type=Path, help="directory for generated .vroot tables (default: under UniXNU/out)")
    args = parser.parse_args(argv)
    partition_gib = args.partition_gib if args.partition_gib is not None else DEFAULT_PARTITION_GIB
    partition = partition_bytes(partition_gib)

    if sys.version_info < (3, 11):
        raise SystemExit("Python 3.11 or newer is required")
    unixnu = args.unixnu.resolve()
    device = args.device.resolve()
    if not (unixnu / "unixnu").is_file():
        raise SystemExit(f"not a UniXNU checkout: {unixnu}")
    if not (device / "board.toml").is_file():
        raise SystemExit(f"not a UniXNU-sheng checkout: {device}")

    sys.path.insert(0, str(unixnu / "scripts"))
    from unixnu import userdata
    from unixnu.cli import parser as cli_parser
    from unixnu.config import Context
    from unixnu.ipsw import Ipsw
    from unixnu.util import Error as UnixnuError

    context_args = ["build", "userdata", "-D", str(device), "--os", args.os]
    if args.ipsw:
        context_args += ["--ipsw", args.ipsw]
    ctx = Context(cli_parser().parse_args(context_args))
    source = Ipsw(ctx)

    profile_name = None
    os_root = getattr(ctx, "profile_roots", {}).get("os")
    if os_root is not None:
        profile_name = Path(os_root).name
    policy_dir = find_policy_dir(unixnu, device, profile_name, ctx.board.get("ipsw", {}).get("build"))
    print(f"policy headers: {policy_dir}", flush=True)

    vroot_dir = (args.vroot_dir or (ctx.work / "vroot-objects")).resolve()
    vroot_dir.mkdir(parents=True, exist_ok=True)
    board_root = ctx.board.get("root", {})
    objects = []
    for window in ctx.board.get("userdata", {}).get("windows", []):
        name = window["name"]
        try:
            image = source.disk_image(window["component"])
        except UnixnuError as error:
            if window.get("optional"):
                print(f"{name}: skipped ({error})", flush=True)
                continue
            raise
        header = load_policy(policy_dir, name, board_root)
        size = userdata.image_size(image)
        if size != header["image_bytes"] or header["block_count"] != (size + BLOCK - 1) // BLOCK:
            raise SystemExit(f"{name}: raw image size {size} does not match the signed policy header")
        table_path = vroot_dir / f"{name}.vroot"
        print(f"{name}: hashing {image.name} ({size / (1 << 30):.2f} GiB) -> {table_path}", flush=True)
        with table_path.open("wb") as table:
            total, count, image_sha, table_sha = hash_chunks(userdata.disk_blocks(image, size), table)
        if (total != header["image_bytes"] or count != header["block_count"]
                or image_sha != header["image_sha256"] or table_sha != header["table_sha256"]):
            table_path.unlink(missing_ok=True)
            raise SystemExit(
                f"{name}: raw disk image does not match the shipped signed policy header "
                "(wrong IPSW or UniXNU-sheng version?)"
            )
        print(f"{name}: verified {count} blocks, table sha256 {table_sha}", flush=True)
        objects.append(f"{name}.vroot={table_path}")

    command = [
        sys.executable, str(unixnu / "unixnu"), "build", "userdata",
        "-D", str(device), "--os", args.os,
    ]
    if args.ipsw:
        command += ["--ipsw", args.ipsw]
    for obj in objects:
        command += ["--object", obj]
    print("+", " ".join(shlex.quote(part) for part in command), flush=True)
    import subprocess

    subprocess.run(command, cwd=unixnu, check=True)

    root_image = ctx.work / "userdata" / "userdata-root.img"
    if not root_image.is_file():
        candidates = sorted(
            (unixnu / "out" / "sheng").glob("*/macos-*/*/userdata/userdata-root.img"),
            key=lambda path: path.stat().st_mtime,
        )
        if not candidates:
            raise SystemExit("unixnu build userdata finished but userdata-root.img was not found")
        root_image = candidates[-1]
    output = args.output.resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    if root_image.stat().st_size > partition:
        raise SystemExit(
            f"root image ({root_image.stat().st_size} bytes) is larger than "
            f"the requested {partition_gib} GiB partition"
        )
    if args.raw:
        shutil.move(str(root_image), str(output))
        print(f"wrote {output} ({output.stat().st_size} bytes raw image)", flush=True)
    else:
        helper = device / "scripts" / "make-userdata-full.py"
        if not helper.is_file():
            raise SystemExit(f"UniXNU-sheng checkout lacks {helper}")
        print(f"writing full-partition Android sparse image ({partition_gib} GiB logical)...", flush=True)
        subprocess.run(
            [sys.executable, str(helper), "--raw", str(root_image), str(partition), str(output)],
            check=True,
        )
        root_image.unlink(missing_ok=True)
        print(f"wrote {output} (Android sparse, logical size {partition} bytes = {partition_gib} GiB)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
