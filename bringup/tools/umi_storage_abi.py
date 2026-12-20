#!/usr/bin/env python3
"""Bootstrap the umi storage ABI qualification inputs.

Produces the two artifacts the native UFS provider requires and the repository
does not ship:

  out/umi/storage-abi/include/**        public IOStorageFamily headers
  out/umi/storage-abi/interface-audit.json  live-qualified block-storage ABI

The audit needs a prelinked candidate that preserves the donor's original
IOStorageFamily extents plus a QEMU live observation at bsd_init. Both are
rebuilt here from public inputs; nothing is copied from a private archive.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
DONOR_BASE = "https://github.com/neowiseq/UniXNU-umi/releases/download/donor-21H461"
DONOR_PINS = {
    "kernelcache.decompressed": "f18b4df865405f2a287b84977d7aca745e056d656d9fc9df1662970ce2969de7",
    "DeviceTree.j120ap.im4p": "3f612f64819fbf6a8aacc03fabeda08ba897c4bf5385df995c59815c0c80c8f0",
    "044-76040-038.dmg.trustcache": "4563bdbf6ed8f72237d45dbba3ccde432634338f95c10d79d5d4631678a97c7c",
    "044-76034-038.dmg.trustcache": "9742f3d566369e6c48f63b3dc0740b06c243d13c6650e25bbf44616e13d6d097",
}
IOSTORAGE_REV = "e45fbe30a7879e0b16e26dddb78538f1b00e0bff"
CANDIDATE = ROOT / "out/umi-xnu/umi/kernel/qemu-storage-apfs.macho"
STATIC = ROOT / "out/umi/storage-abi/static-audit.json"
AUDIT = ROOT / "out/umi/storage-abi/interface-audit.json"
SNAPSHOT_DIR = ROOT / "out/umi-qemu/30-storage-abi"


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(command, **kwargs):
    print("+ " + " ".join(str(part) for part in command), flush=True)
    subprocess.run([str(part) for part in command], check=True, **kwargs)


def donor():
    folder = ROOT / "out/umi-xnu/ipsw/21H461"
    folder.mkdir(parents=True, exist_ok=True)
    for name, pin in DONOR_PINS.items():
        path = folder / name
        if not path.is_file() or sha(path) != pin:
            run(["curl", "-fL", f"{DONOR_BASE}/{name}", "-o", path])
        if sha(path) != pin:
            raise SystemExit(f"donor component hash mismatch: {name}")


def iostorage():
    source = ROOT / "out/umi-xnu/IOStorageFamily"
    if not (source / ".git").exists():
        run(["git", "clone", "https://github.com/apple-oss-distributions/IOStorageFamily.git", source])
    run(["git", "-C", source, "checkout", IOSTORAGE_REV])
    head = subprocess.check_output(["git", "-C", str(source), "rev-parse", "HEAD"], text=True).strip()
    if head != IOSTORAGE_REV:
        raise SystemExit("unexpected public IOStorageFamily revision")


def qemu_kernel(jobs):
    status = ROOT / "out/umi-xnu/umi/qemu-prelink-source-build-status.json"
    if status.is_file():
        print("qemu source kernel already built")
        return
    run([sys.executable, TOOLS / "build_umi_xnu.py", "--stage", "all", "--profile", "qemu",
         "--crypto-bootstrap", "prelinked", "--jobs", jobs],
        env=dict(os.environ, UMI_STORAGE_ABI_BOOTSTRAP="1"))


def candidate():
    kernel = ROOT / "out/umi-xnu/umi/kernel/qemu-prelink-source-kernel.macho"
    prelinked = ROOT / "out/umi-xnu/ipsw/21H461/kernelcache.decompressed"
    if CANDIDATE.is_file() and CANDIDATE.with_suffix(".json").is_file():
        print("storage candidate already emitted")
        return
    if not kernel.is_file():
        raise SystemExit(f"missing qemu source kernel: {kernel}")
    run([sys.executable, ROOT / "sources/UniXNU/kits/NativePrelink/emit_prelink.py",
         "--kernel", kernel, "--prelinked", prelinked, "--slide=-0x1000000",
         "--output", CANDIDATE,
         "--early-security-init", "com.apple.driver.AppleMobileFileIntegrity=0xfffffff005ab4ae0",
         "--root", "com.apple.driver.AppleMobileFileIntegrity",
         "--root", "com.apple.security.sandbox",
         "--root", "com.apple.filesystems.apfs",
         "--root", "com.apple.AppleFSCompression.AppleFSCompressionTypeZlib",
         "--root", "com.apple.iokit.IOStorageFamily"])


def static_audit():
    if STATIC.is_file():
        print("static storage audit already present")
        return
    run([sys.executable, TOOLS / "audit_umi_storage.py", "--candidate", CANDIDATE])


def qemu_firmware():
    firmware = ROOT / "out/umi-qemu/firmware"
    if (firmware / "build/DarwinBoot/DEBUG_CLANGPDB/AARCH64/DarwinBoot.efi").is_file():
        print("generic QEMU firmware already built")
        return
    if shutil.which("qemu-system-aarch64") is None:
        run(["brew", "install", "qemu"])
    edk = ROOT / "sources/uefi-umi/Mu_Basecore"
    run(["make", "-C", edk / "BaseTools/Source/C", f"-j{os.cpu_count() or 4}"])
    conf = firmware / "Build/Conf"
    conf.mkdir(parents=True, exist_ok=True)
    for name in ("target", "tools_def", "build_rule"):
        shutil.copyfile(edk / "BaseTools/Conf" / f"{name}.template", conf / f"{name}.txt")
    run([sys.executable, TOOLS / "build_umi_qemu_firmware.py"])


def live_snapshot(timeout):
    if (SNAPSHOT_DIR / "gdb-stop.json").is_file():
        print("live storage observation already captured")
        return SNAPSHOT_DIR
    static = json.loads(STATIC.read_text())
    run([sys.executable, TOOLS / "run_umi_qemu.py",
         "--kernel", CANDIDATE, "--out", SNAPSHOT_DIR,
         "--stop", "_bsd_init", "--accel", "tcg", "--timeout", timeout,
         "--read-address", f'{static["original_metaclass"]}:50',
         "--read-address", f'{static["source_ioservice_metaclass"]}:50'])
    return SNAPSHOT_DIR


def interface_audit(snapshot):
    run([sys.executable, TOOLS / "audit_umi_storage.py",
         "--candidate", CANDIDATE, "--snapshot", snapshot / "gdb-stop.json"])
    if not AUDIT.is_file():
        raise SystemExit("interface audit did not produce its report")


def main():
    if AUDIT.is_file():
        print(f"storage ABI already qualified: {AUDIT}")
        return 0
    jobs = os.environ.get("JOBS", "4")
    timeout = int(os.environ.get("UMI_QEMU_TIMEOUT", "900"))
    donor()
    iostorage()
    qemu_kernel(jobs)
    candidate()
    static_audit()
    qemu_firmware()
    snapshot = live_snapshot(timeout)
    interface_audit(snapshot)
    print(f"storage ABI qualified: {AUDIT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
