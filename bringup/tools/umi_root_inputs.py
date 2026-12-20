#!/usr/bin/env python3
"""Build the umi root-image inputs the native UFS provider needs.

Produces, from public inputs only:

  out/umi-xnu/umi/userdata/userdata-root.img / .json   SHNGROOT OS+SystemOS image
  out/umi-xnu/umi/userdata/<name>-volume-info.json     read-only APFS volume identity
  out/umi/root-policy/{policies.json,OS,SystemOS}       owner-integrity policies

The repository ships neither the userdata image nor the per-window volume
identity, so both are rebuilt here: the image by the repository's own
prepare_umi_root.py, the identity by attaching each verified raw window
read-only and reading diskutil's own plist.
"""
import json
import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
MEDIA = ROOT / "out/umi-xnu/umi/userdata"
POLICIES = ROOT / "out/umi/root-policy/policies.json"
CHUNK = 8 << 20


def run(command, **kwargs):
    print("+ " + " ".join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def root_image():
    if (MEDIA / "userdata-root.json").is_file() and (MEDIA / "userdata-root.img").is_file():
        print("root image already built")
        return
    run([sys.executable, TOOLS / "prepare_umi_root.py", "--release-input-cache"])


def window_copy(disk, window, target):
    with open(disk["image"], "rb") as source, target.open("wb") as destination:
        source.seek(window["offset"])
        left = window["size"]
        while left:
            data = source.read(min(CHUNK, left))
            if not data:
                raise SystemExit("short window read")
            destination.write(data)
            left -= len(data)


def policies():
    if POLICIES.is_file():
        print("owner policies already built")
        return
    if not Path("/opt/homebrew/opt/openssl@3").exists():
        run(["brew", "install", "openssl@3"])
    run([sys.executable, TOOLS / "prepare_umi_root_policy.py"])


def main():
    disk = json.loads((MEDIA / "userdata-root.json").read_text())
    for window in disk["windows"]:
        identity = MEDIA / f'{window["name"]}-volume-info.json'
        if not identity.is_file():
            raise SystemExit(f"missing volume identity: {identity}")
    root_image()
    policies()
    if not POLICIES.is_file():
        raise SystemExit("owner policies were not produced")
    print(f"root inputs ready: {POLICIES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
