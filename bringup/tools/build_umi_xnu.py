#!/usr/bin/env python3
"""Build the source-only umi XNU baseline; no prelink, boot image or device writes."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "sources/UniXNU/scripts"))
from unixnu import feeds, tree
from unixnu.cli import parser as upstream_parser
from unixnu.config import Context
from unixnu.kernel import version_env, xnu_env

REFERENCES = {
    "xnu", "libplatform", "libdispatch", "AvailabilityVersions",
    "corecrypto-2023", "libpthread", "xnu-driverkit", "xnu-trustcache",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "out/umi-xnu")
    parser.add_argument("--stage", choices=("all", "bootstrap", "libraries", "kernel"), default="all")
    parser.add_argument("--early-trace", action="store_true",
                        help="build a separate umi entry diagnostic kernel with RAM-console markers")
    parser.add_argument("--profile", choices=("phone", "qemu"), default="phone",
                        help="qemu preserves the phone baseline and disables physical RAM-console tracing")
    parser.add_argument("--crypto-bootstrap", choices=("source", "prelinked"),
                        help="explicit provider mode for a separately named prelink input")
    parser.add_argument("--pmgr", action="store_true",
                        help="link umi's guarded original PMGR service integration")
    parser.add_argument("--gic-diagnostics", action="store_true",
                        help="observe original ArmCpu GIC and real timer IRQ milestones")
    parser.add_argument("--screen-diagnostics", action="store_true",
                        help="build the complete official sheng diagnostic with umi provider adaptation")
    parser.add_argument("--ufs-probe", action="store_true",
                        help="include gated umi UFS inspection and read-only storage bring-up")
    parser.add_argument("--native-ufs", action="store_true",
                        help="include official NativeUfsBlock with umi transport and full signed policies")
    parser.add_argument("--owner-root", choices=("off", "audit", "trust"), default="off",
                        help="official mounted-media binding with NativeAES and verified VirtIO/UFS")
    parser.add_argument("--systemos", action="store_true",
                        help="official readonly SystemOS union, authenticated cache startup and 4K code hashes")
    parser.add_argument("--data-ramdisk", type=Path,
                        help="original packed APFS Data seed with its adjacent JSON identity")
    parser.add_argument("--legacy-display", action="store_true",
                        help="sheng's original Legacy framebuffer and IOSurface-to-GOP backend")
    parser.add_argument("--reuse-storage-from", type=int, help="reuse source-unchanged storage archives from retained phone attempt 55")
    parser.add_argument("--fts-touch", action="store_true", help="Mi 10 ST FTS with original HID event stack")
    parser.add_argument("--touch-qualification", type=Path, default=ROOT / "out/umi/attempt-56-preparation/host-tests.json")
    parser.add_argument("-j", "--jobs", type=int, default=6)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("jobs must be positive")
    if args.profile == "qemu" and args.early_trace:
        parser.error("umi physical RAM-console tracing must not be enabled in QEMU")
    if args.pmgr and args.crypto_bootstrap != "prelinked":
        parser.error("PMGR requires --crypto-bootstrap prelinked")
    if args.gic_diagnostics and args.profile == "phone" and not args.early_trace:
        parser.error("phone GIC diagnostics require --early-trace")
    if args.screen_diagnostics and not args.gic_diagnostics:
        parser.error("screen diagnostics require the qualified GIC observer")
    if args.ufs_probe and args.profile == "phone" and not args.early_trace:
        parser.error("phone UFS inspection requires --early-trace")
    if args.native_ufs and (args.ufs_probe or args.crypto_bootstrap != "prelinked"):
        parser.error("native UFS requires prelinked crypto and exclusive ownership of the transport")
    if args.owner_root != "off" and not args.native_ufs:
        parser.error("owner root requires the complete verified storage configuration")
    if args.systemos and args.owner_root != "trust":
        parser.error("SystemOS requires the complete authenticated owner-root profile")
    if (args.data_ramdisk or args.legacy_display) and not args.systemos:
        parser.error("Data/display require the complete SystemOS profile")
    if args.legacy_display and not args.screen_diagnostics:
        parser.error("Legacy display requires the full diagnostic scanout handoff")
    if args.fts_touch and (args.profile != "phone" or not args.legacy_display):
        parser.error("FTS requires the phone display profile")
    data_input = None
    if args.data_ramdisk:
        sys.path.insert(0, str(ROOT / "devices/umi/package/data-store"))
        from packed_ramdisk import inspect
        seed = args.data_ramdisk.resolve()
        identity = json.loads(seed.with_suffix(".json").read_text())
        actual, header = inspect(seed)
        if not actual.get("packed") or header[32:36] != b"NXSB" or any(actual[k] != identity[k] for k in actual):
            parser.error("Data seed differs from its actual packed APFS identity")
        data_input = {**identity, "path": str(seed), "identity_sha256": hashlib.sha256(seed.with_suffix(".json").read_bytes()).hexdigest()}
    if args.native_ufs and os.environ.get("UMI_STORAGE_ABI_BOOTSTRAP") != "1":
        audit = ROOT / "out/umi/storage-abi/interface-audit.json"
        if not audit.is_file():
            print("storage ABI inputs missing; bootstrapping them from public sources", flush=True)
            subprocess.run([sys.executable, str(ROOT / "tools/umi_storage_abi.py")], check=True)

    if args.native_ufs and os.environ.get("UMI_STORAGE_ABI_BOOTSTRAP") != "1":
        policies = ROOT / "out/umi/root-policy/policies.json"
        if not policies.is_file():
            print("root policy inputs missing; building them from the pinned IPSW", flush=True)
            subprocess.run([sys.executable, str(ROOT / "tools/umi_root_inputs.py")], check=True)

    # Bring-up profile: the phone early-trace build always carries the GIC
    # observer, and the prelinked phone build always links the guarded PMGR
    # integration the qualified configuration requires. The pre-pass that
    # seeds the provider inventory must stay free of both.
    if os.environ.get("UMI_PREPASS") != "1":
        if args.early_trace and args.profile == "phone" and not args.gic_diagnostics:
            args.gic_diagnostics = True
        if (args.early_trace and args.profile == "phone"
                and args.crypto_bootstrap == "prelinked" and not args.pmgr):
            args.pmgr = True
        if args.gic_diagnostics and args.profile == "phone" and not args.screen_diagnostics:
            args.screen_diagnostics = True

    ctx = Context(upstream_parser().parse_args([
        "build", "kernel", "-D", str(ROOT / "devices/umi"),
        "--out", str(args.out.resolve()), "-j", str(args.jobs),
    ]))
    ctx.work.mkdir(parents=True, exist_ok=True)
    if not ctx.config_path.exists():
        shutil.copyfile(ctx.device / "configs/umi_defconfig", ctx.config_path)
        ctx = Context(ctx.args)
    modules = feeds.resolve(ctx)
    commits = feeds.fetch(ctx, modules, only=REFERENCES)
    feeds.lock_write(ctx, {**feeds.lock_read(ctx), **commits})
    tree.assemble(ctx, modules)
    # Only modify the assembled COPY, never the pinned upstream repository.
    # The original guard concerns mandatory telemetry imports, not pixels:
    # umi keeps the full implementation but guards absent providers explicitly.
    script = ctx.tree / "scripts/build-xnu-4k-baseline.sh"
    upstream_script = ctx.root / "scripts/build-xnu-4k-baseline.sh"
    script.write_bytes(upstream_script.read_bytes())
    if args.screen_diagnostics:
        text = script.read_text()
        start = text.index('  if [ "${XNU_NATIVE_UFS:-0}" != 1 ]')
        end = text.index("  python3 scripts/build-boot-progress.py", start)
        text = text[:start] + (
            '  if [ "${UMI_FULL_BOOT_PROGRESS:-0}" != 1 ]; then\n'
            "    echo 'Explicit complete umi diagnostic implementation required' >&2\n"
            "    exit 1\n  fi\n") + text[end:]
        script.write_text(text)
    env = dict(os.environ)
    settings = {**xnu_env(ctx), **version_env(modules), "JOBS": str(args.jobs),
                "UMI_EARLY_TRACE": str(int(args.early_trace)),
                "UMI_PMGR": str(int(args.pmgr)),
                "UMI_UFS_PROBE": str(int(args.ufs_probe)),
                "UMI_FULL_BOOT_PROGRESS": str(int(args.screen_diagnostics)),
                "XNU_BOOT_PROGRESS": str(int(args.screen_diagnostics))}
    if args.pmgr:
        settings["XNU_EXTRA_LD_ARCHIVES"] = str(ctx.tree / "build/umi-platform-power/libUmiPlatformPower.a")
    if args.ufs_probe:
        settings["XNU_EXTRA_LD_ARCHIVES"] = (
            settings.get("XNU_EXTRA_LD_ARCHIVES", "") + " " +
            "-Wl,-force_load," + str(ctx.tree / "build/umi-ufs-probe/libUmiUfsProbe.a")).strip()
    settings["XNU_NATIVE_UFS"] = str(int(args.native_ufs))
    settings["XNU_VERIFIED_ROOT_PROBE"] = str(int(args.native_ufs))
    if args.native_ufs:
        settings["XNU_VERIFIED_ROOT_ARCHIVE"] = str(ctx.tree / "build/umi-root-policy/libVerifiedRootProbe.a")
    settings["XNU_OWNER_ROOT_AUDIT"] = str(int(args.owner_root != "off"))
    settings["XNU_OWNER_ROOT_TRUST"] = str(int(args.owner_root == "trust"))
    settings["XNU_TRUST_CACHE_RUNTIME"] = str(int(args.owner_root != "off"))
    settings["XNU_NATIVE_AES"] = settings["XNU_NATIVE_VIRTIO_BLOCK"] = str(int(args.owner_root != "off"))
    for option in ("OWNER_CACHE_MOUNT", "OWNER_CACHE_STARTUP", "OWNER_BOOT_MANIFEST",
                   "OWNER_UNION_SYSTEMOS", "NATIVE_CS_HASH_CACHE"):
        settings["XNU_" + option] = str(int(args.systemos))
    settings["XNU_NATIVE_RAM_BLOCK"] = settings["XNU_OWNER_DATA_MOUNT"] = str(int(bool(data_input)))
    settings["XNU_SOURCE_MOCKFS"] = str(int(bool(data_input)))
    if data_input:
        settings["XNU_OWNER_DATA_VOLUME_UUID"] = data_input["volume_uuid"]
    settings["UMI_FTS_TOUCH"] = str(int(args.fts_touch))
    if args.fts_touch:
        settings["UMI_FTS_QUALIFICATION"] = str(args.touch_qualification.resolve(strict=True))
    if args.fts_touch:
        settings["XNU_EXTRA_LD_ARCHIVES"] = (settings.get("XNU_EXTRA_LD_ARCHIVES", "") + " " + str(ctx.tree / "build/umi-touch/libUmiTouch.a")).strip()
    settings["XNU_NATIVE_LEGACY_DISPLAY"] = str(int(args.legacy_display))
    settings["XNU_NATIVE_MOBILE_DISPLAY"] = "0"
    if args.owner_root != "off":
        providers = ctx.tree / "build/umi-storage-providers"
        settings["XNU_NATIVE_AES_ARCHIVE"] = str(providers / "libNativeAES.a")
        settings["XNU_NATIVE_VIRTIO_BLOCK_ARCHIVE"] = str(providers / "libNativeVirtioBlock.a")
    if args.crypto_bootstrap:
        settings["XNU_CRYPTO_BOOTSTRAP"] = args.crypto_bootstrap
    if settings.get("XNU_DT_PANIC_REGION") != "1":
        raise SystemExit("umi requires CONFIG_XNU_DT_PANIC_REGION=y; disabling it "
                         "uses the BCM2837 fixed panic address. Update the saved .config.")
    if args.owner_root != "off" and settings.get("XNU_NATIVE_PAN") != "1":
        raise SystemExit("umi user-space boot requires CONFIG_XNU_NATIVE_PAN=y on SM8250")
    env.update(settings)
    ctx.logs.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    logdir = ctx.logs / stamp
    logdir.mkdir()
    (logdir / "environment.json").write_text(json.dumps(settings, indent=2) + "\n")
    report = {"stage": args.stage, "log_directory": str(logdir), "steps": [],
              "prelinked": False, "hardware_tested": False, "early_trace": args.early_trace,
              "profile": args.profile, "crypto_bootstrap": settings["XNU_CRYPTO_BOOTSTRAP"],
              "pmgr": args.pmgr, "gic_diagnostics": args.gic_diagnostics,
              "screen_diagnostics": args.screen_diagnostics, "ufs_probe": args.ufs_probe}
    report["native_ufs"] = args.native_ufs
    report["owner_root"] = args.owner_root
    report["trust_cache_runtime"] = args.owner_root != "off"
    report["native_pan"] = settings.get("XNU_NATIVE_PAN") == "1"
    report["systemos"] = args.systemos
    report["data_ramdisk"] = data_input
    report["legacy_display"] = args.legacy_display
    report["fts_touch"] = args.fts_touch
    report["persistent_data"] = bool(data_input and data_input.get("persistent_ufs_store"))
    user_inputs = [ROOT / "devices/umi/scripts/umi-userspace-api.h",
                   ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzzzzzz-umi-persistent-data-userspace.patch",
                   ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzzzzzzz-umi-protected-open-observation.patch",
                   ROOT / "devices/umi/package/boot-progress/UmiUserspaceProbe.c",
                   ROOT / "devices/umi/package/boot-progress/UmiUserWire.h",
                   ROOT / "devices/umi/package/boot-progress/BootUiTraceProbe.c",
                   ROOT / "devices/umi/package/boot-progress/UmiWaitTrace.h"]
    report["userspace_observers"] = {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in user_inputs}
    prelink_input = settings["XNU_CRYPTO_BOOTSTRAP"] == "prelinked"
    prefix = ("qemu-" if args.profile == "qemu" else "") + ("prelink-" if prelink_input else "")
    status = ctx.work / (prefix + "source-build-status.json")
    if (args.pmgr or args.screen_diagnostics) and os.environ.get("UMI_PREPASS") != "1":
        inventory = ctx.work / "kernel/kernel.macho"
        if not inventory.is_file():
            print("provider inventory kernel missing; running a pre-pass build", flush=True)
            pre = [sys.executable, str(ROOT / "tools/build_umi_xnu.py"), "--stage", "all",
                   "--profile", args.profile, "--jobs", str(args.jobs)]
            if args.early_trace:
                pre.append("--early-trace")
            if args.crypto_bootstrap:
                pre += ["--crypto-bootstrap", args.crypto_bootstrap]
            if args.ufs_probe:
                pre.append("--ufs-probe")
            if args.native_ufs:
                pre.append("--native-ufs")
            subprocess.run(pre, check=True, env=dict(os.environ, UMI_PREPASS="1"))
            pre_status = json.loads(status.read_text())
            import tomllib
            sys.path.insert(0, str(ROOT / "tools"))
            import umi_storage_abi
            umi_storage_abi.donor()
            board = tomllib.loads((ROOT / "devices/umi/board.toml").read_text())
            spec = board["kernel"]["prelink"]
            donor = ROOT / "out/umi-xnu/ipsw/21H461/kernelcache.decompressed"
            inventory.parent.mkdir(parents=True, exist_ok=True)
            command = [sys.executable, str(ROOT / "sources/UniXNU" / spec["tool"]),
                       "--kernel", pre_status["kernel"], "--prelinked", donor,
                       f'--slide={spec["slide"]}', "--output", inventory,
                       "--early-security-init", spec["early_security_init"]]
            for component in spec["roots"] + ["com.apple.driver.ApplePMGR"]:
                command += ["--root", component]
            subprocess.run(command, check=True)
            print(f"provider inventory kernel: {inventory} (+{inventory.with_suffix('.json').name})", flush=True)

    def run(name, command, overrides=None):
        if name in ("bootstrap", "kernel"):
            # This is a generated clone, separate from both reference trees.
            # Device and upstream hooks overlap, so selective reversal can leave
            # half of a series behind after a context change. Save its exact
            # state, then replay all patches from the pinned clean base.
            work = ctx.tree / ".cache/xnu-work"
            if (work / ".git").exists():
                assert work.resolve() == (ctx.tree / ".cache/xnu-work").absolute()
                head = subprocess.check_output(["git", "-C", work, "rev-parse", "HEAD"])
                reference = subprocess.check_output(["git", "-C", ctx.tree / "refer/xnu", "rev-parse", "HEAD"])
                if head != reference:
                    raise ValueError("Generated XNU clone differs from its pinned reference")
                (logdir / "source-before-rebuild.patch").write_bytes(subprocess.check_output(
                    ["git", "-C", work, "diff", "--binary", "HEAD"]))
                (logdir / "source-before-rebuild-status.txt").write_bytes(subprocess.check_output(
                    ["git", "-C", work, "status", "--porcelain"]))
                subprocess.run(["git", "-C", work, "restore", "--source=HEAD", "--worktree", "--staged", "--", "."], check=True)
                tracked = set(subprocess.check_output(["git", "-C", work, "ls-files", "-z"]).decode().split("\0"))
                created = set()
                patches = [*(ctx.tree / "patches/xnu").glob("*.patch"),
                           *(ctx.tree / "kits/NativePrelink/patches").glob("*.patch"),
                           *(ctx.device / "patches/umi-xnu").glob("*.patch")]
                for patch in patches:
                    lines = patch.read_text().splitlines()
                    for before, after in zip(lines, lines[1:]):
                        if before == "--- /dev/null" and after.startswith("+++ b/"):
                            created.add(after[6:])
                removed = []
                for relative in sorted(created - tracked):
                    source = work / relative
                    if not source.exists():
                        continue
                    assert source.is_file() and not source.is_symlink() and source.resolve().is_relative_to(work.resolve())
                    data = source.read_bytes()
                    backup = logdir / "source-before-rebuild-created-files" / relative
                    backup.parent.mkdir(parents=True, exist_ok=True)
                    backup.write_bytes(data)
                    assert backup.read_bytes() == source.read_bytes()
                    removed.append({"path": relative, "sha256": hashlib.sha256(data).hexdigest(), "backup": str(backup)})
                    source.unlink()
                (logdir / "source-before-rebuild-created-files.json").write_text(json.dumps(removed, indent=2)+"\n")
            obj = ctx.tree / "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837"
            # Trace mode and bootstrap/provider flags are not Make prerequisites.
            for relative in ("osfmk/DEVELOPMENT/start.o", "osfmk/DEVELOPMENT/arm_init.o",
                             "osfmk/DEVELOPMENT/startup.o", "pexpert/DEVELOPMENT/pe_init.o",
                             "osfmk/DEVELOPMENT/machine_routines.o", "osfmk/DEVELOPMENT/debug.o",
                             "osfmk/DEVELOPMENT/prng_random.o",
                             "iokit/DEVELOPMENT/IOPlatformExpert.cpo",
                             "iokit/DEVELOPMENT/IOKitBSDInit.cpo",
                             "iokit/DEVELOPMENT/KernelConfigTables.cpo",
                             "bsd/DEVELOPMENT/bsd_init.o",
                             "mach.development.bcm2837.unstripped.noctf"):
                (obj / relative).unlink(missing_ok=True)
        print(f"{name}: {logdir / (name + '.log')}", flush=True)
        with (logdir / (name + ".log")).open("w") as stream:
            result = subprocess.run(command, cwd=ctx.tree, env={**env, **(overrides or {})},
                                    stdout=stream, stderr=subprocess.STDOUT)
        report["steps"].append({"name": name, "exit_code": result.returncode})
        status.write_text(json.dumps(report, indent=2) + "\n")
        if result.returncode:
            print("\n".join((logdir / (name + ".log")).read_text(errors="replace").splitlines()[-25:]))
            raise SystemExit(result.returncode)

    console_mode = os.environ.get("UMI_CONSOLE_PATCH")
    if not console_mode:
        selector = ctx.device / "patches/variants/SELECT"
        console_mode = selector.read_text().strip() if selector.is_file() else "full"
    if console_mode != "full":
        original = ctx.device / "patches/umi-xnu/zzzzzzzzzzzzzzzz-umi-console-output.patch"
        original.unlink(missing_ok=True)
        if console_mode != "none":
            variant = ctx.device / f"patches/variants/umi-console-{console_mode}.patch"
            if not variant.is_file():
                raise SystemExit(f"unknown console patch variant: {console_mode}")
            shutil.copyfile(variant, ctx.device /
                            f"patches/umi-xnu/zzzzzzzzzzzzzzzzz-umi-console-{console_mode}.patch")
        print(f"console patch variant: {console_mode}", flush=True)

    build = ["bash", "scripts/build-xnu-4k-baseline.sh"]
    if args.stage in ("all", "bootstrap"):
        # This pass supplies compile records and symbol tables for the real providers.
        # It is not a runnable kernel and is never packaged as a payload.
        # The compile-record pass never links a provider archive, so every
        # option whose call site only resolves in the real pass is off here too.
        run("bootstrap", build, {k: "0" for k in (
            "XNU_SOURCE_CORECRYPTO14", "XNU_SOURCE_PTHREAD", "XNU_ARM_DT_PLATFORM",
            "XNU_ARMCPU", "XNU_NATIVE_ARCH_TIMER", "XNU_BOOT_PROGRESS",
            "UMI_UFS_PROBE", "UMI_PMGR",
            "XNU_NATIVE_UFS", "XNU_VERIFIED_ROOT_PROBE", "XNU_OWNER_ROOT_AUDIT",
            "XNU_OWNER_ROOT_TRUST", "XNU_TRUST_CACHE_RUNTIME")})
    if args.stage in ("all", "libraries"):
        run("corecrypto-plain", ["python3", "scripts/build-corecrypto-14.py"])
        run("corecrypto-namespace", ["python3", "scripts/build-corecrypto-14.py", "--namespace"])
        run("pthread", ["python3", "scripts/build-libpthread-kernel.py"])
        run("ArmDTPlatform", ["python3", "scripts/build-umi-arm-driver.py", "ArmDTPlatform"])
    if args.stage in ("all", "libraries", "kernel"):
        # Always rebuild: a previous profile's archive may contain phone-only
        # tracing or a diagnostic overlay that is not a kernel Make prerequisite.
        run("ArmCpu", [sys.executable, "scripts/build-umi-arm-driver.py", "ArmCpu",
                      *(["--gic-diagnostics", args.profile] if args.gic_diagnostics else [])])
    if args.stage in ("all", "kernel"):
        if args.reuse_storage_from:
            if not (args.native_ufs and args.owner_root == "trust" and data_input):
                parser.error("Storage reuse requires the complete phone storage profile")
            from reuse_umi_storage import restore
            report["storage_reuse"] = restore(args.reuse_storage_from, ctx.tree)
        if args.native_ufs and not args.reuse_storage_from:
            run("native-ufs", [sys.executable, str(ROOT / "tools/build_umi_native_ufs.py"),
                              "--profile", args.profile])
            run("root-policy", [sys.executable, str(ROOT / "tools/build_umi_root_bundle.py")])
        if args.owner_root != "off" and not args.reuse_storage_from:
            run("storage-providers", [sys.executable, str(ROOT / "tools/build_umi_storage_providers.py"),
                "--snapshot", str(ROOT / "out/umi-qemu/29-aes-live-metadata/gdb-stop.json")])
        for component, selected in (("ram", bool(data_input) and not args.reuse_storage_from), ("display", args.legacy_display)):
            if selected:
                run("original-" + component, [sys.executable, str(ROOT / "tools/build_umi_data_display.py"), "--component", component])
        if args.fts_touch:
            run("fts-touch", [sys.executable, str(ROOT / "tools/build_umi_touch.py")])
        if data_input:
            run("original-mockfs", [sys.executable, "scripts/build-mockfs-fixture.py"])
        if args.ufs_probe:
            run("ufs-probe", [sys.executable, "scripts/build-umi-ufs-probe.py"])
        if args.pmgr:
            # Only refresh this compile-time mode for the library. Device
            # patches must be reversed as a series before reapplying them;
            # the kernel recipe and prepare hook handle that below.
            (ctx.tree / ".cache/xnu-work/osfmk/arm64/umi_early_trace_config.h").write_text(
                f"#define UMI_EARLY_TRACE {int(args.early_trace)}\n")
            run("pmgr", [sys.executable, "scripts/build-umi-platform-power.py",
                         "--candidate", str(ROOT / "out/umi-xnu/umi/kernel/kernel.macho"),
                         "--donor", str(ROOT / "out/umi-xnu/ipsw/21H461/kernelcache.decompressed")])
        run("kernel", build)
        kernel = ctx.tree / "build/xnu/ios-obj/DEVELOPMENT_ARM64_BCM2837/mach.development.bcm2837.unstripped.noctf"
        data = kernel.read_bytes()
        if struct.unpack_from("<4I", data) != (0xfeedfacf, 0x100000c, 0, 2):
            raise SystemExit("Unexpected source-kernel Mach-O header")
        destination = ctx.work / "kernel" / (prefix + (
            "entry-trace-kernel.macho" if args.early_trace else "source-kernel.macho"))
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(kernel, destination)
        report.update(kernel=str(destination), bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
        if args.pmgr:
            report["pmgr_build"] = json.loads((ctx.tree / "build/umi-platform-power/build-report.json").read_text())
        report["armcpu_build"] = json.loads((ctx.tree / "build/armcpu/build-report.json").read_text())
        if args.screen_diagnostics:
            report["screen_build"] = json.loads((ctx.tree / "build/boot-progress/build-report.json").read_text())
        if args.ufs_probe:
            report["ufs_probe_build"] = json.loads((ctx.tree / "build/umi-ufs-probe/build-report.json").read_text())
        if args.native_ufs:
            report["native_ufs_build"] = json.loads((ctx.tree / "build/native-ufs/build-report.json").read_text())
            report["root_policy_build"] = json.loads((ctx.tree / "build/umi-root-policy/build-report.json").read_text())
        if args.owner_root != "off":
            report["storage_providers_build"] = json.loads((ctx.tree / "build/umi-storage-providers/build-report.json").read_text())
        if data_input:
            report["ram_block_build"] = json.loads((ctx.tree / "build/native-ram-block/build-report.json").read_text())
        if args.fts_touch:
            report["touch_build"] = json.loads((ctx.tree / "build/umi-touch/build-report.json").read_text())
        if args.legacy_display:
            report["legacy_display_build"] = json.loads((ctx.tree / "build/native-legacy-display/build-report.json").read_text())
        lock_inputs = [
            ctx.device / "scripts/umi-lock-trace.h",
            ctx.device / "patches/umi-xnu/zzzzzzzzz-umi-lock-trace.patch",
        ]
        if all(p.is_file() for p in lock_inputs):
            report["lock_failure_trace"] = {
                str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in lock_inputs
            }
    exec_inputs = [ROOT / "devices/umi/scripts/umi-exec-trace.h",
                   ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzz-umi-exec-trace.patch",
                   ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzzz-umi-exec-retry-trace.patch"]
    report["execution_trace"] = {
        str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in exec_inputs
    }
    exit_patch = ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzzzz-umi-critical-exit-trace.patch"
    report["critical_exit_trace"] = {str(exit_patch.relative_to(ROOT)):
                                   hashlib.sha256(exit_patch.read_bytes()).hexdigest()}
    if args.systemos:
        inputs = [ROOT / "devices/umi/patches/umi-xnu/zzzzzzzzzzzzz-umi-systemos-trace.patch"]
        inputs += [ROOT / "sources/UniXNU/patches/xnu" / name for name in (
            "offline-owner-systemos-mount.patch", "offline-owner-boot-manifest.patch",
            "native-4k-signature-hash-cache.patch")]
        report["systemos_sources"] = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                                     for p in inputs}
    report["success"] = True
    status.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
