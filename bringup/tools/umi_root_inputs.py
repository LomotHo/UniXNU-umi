#!/usr/bin/env python3
"""Build the umi root-image inputs the native UFS provider needs.

Produces, from public inputs only:

  out/umi-xnu/umi/userdata/userdata-root.img / .json   SHNGROOT OS+SystemOS image
  out/umi-xnu/umi/userdata/<name>-volume-info.json     read-only APFS volume identity
  out/umi/root-policy/{policies.json,OS,SystemOS}       owner-integrity policies

The repository ships neither the userdata image nor the per-window volume
identity. The image comes from the repository's own prepare_umi_root.py, which
now records each window's read-only volume identity while its verified DMG is
still attached.
"""
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
MEDIA = ROOT / "out/umi-xnu/umi/userdata"
POLICIES = ROOT / "out/umi/root-policy/policies.json"


def run(command, **kwargs):
    print("+ " + " ".join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def root_image():
    if (MEDIA / "userdata-root.json").is_file() and (MEDIA / "userdata-root.img").is_file():
        print("root image already built")
        return
    run([sys.executable, TOOLS / "prepare_umi_root.py", "--release-input-cache"])


def volume_identity():
    disk = json.loads((MEDIA / "userdata-root.json").read_text())
    for window in disk["windows"]:
        identity = MEDIA / f'{window["name"]}-volume-info.json'
        if not identity.is_file():
            raise SystemExit(f"missing volume identity: {identity}")
        volumes = json.loads(identity.read_text())
        apfs = [v for v in volumes if v.get("FilesystemType") == "apfs" and v.get("VolumeUUID")]
        print(f'{window["name"]}: {len(volumes)} volumes, {len(apfs)} apfs, '
              f'writable={apfs[0].get("Writable") if apfs else None}')


def policies():
    if POLICIES.is_file():
        print("owner policies already built")
        return
    if not Path("/opt/homebrew/opt/openssl@3").exists():
        run(["brew", "install", "openssl@3"])
    run([sys.executable, TOOLS / "prepare_umi_root_policy.py"])


def main():
    root_image()
    volume_identity()
    policies()
    if not POLICIES.is_file():
        raise SystemExit("owner policies were not produced")
    print(f"root inputs ready: {POLICIES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
