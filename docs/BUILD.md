# Reproducing the umi development workspace

This is the source snapshot used for the Mi 10 bring-up through attempt 80. The
public `board.toml` and `umi_defconfig` still select the small source-only baseline.
The Hello configuration is assembled by the explicit bring-up tools; running
`unixnu build` with the default board file does not produce that configuration.

The tested host is macOS arm64 with Xcode command-line tools, Python 3.11 or newer,
Git, LLVM/LLD, device-tree-compiler and mtools. Host protocol tests use Clang's
AddressSanitizer and UndefinedBehaviorSanitizer. Linux builds are not qualified.

## Source checkouts

```sh
git clone https://github.com/reAAAq/UniXNU-umi
git clone https://github.com/reAAAq/uefi-umi
git clone https://github.com/UniXNU/UniXNU
git clone https://github.com/UniXNU/UniXNU-sheng
```

Use the commits in `UniXNU-umi/source-lock.json`. In each checkout, run
`git checkout <the-corresponding-commit>`; initialize the UEFI submodules needed
by the build (`Mu_Basecore`, `Common/Mu`, `Common/Mu_OEM_Sample`, `Silicium-ACPI`
and the OpenSSL submodule). Do not substitute current upstream `main`: upstream
has since split its drivers into repositories and changed several interfaces.

Create a separate workspace next to the clones:

```sh
python3 UniXNU-umi/bringup/setup-workspace.py \
  --workspace umi-work \
  --unixnu UniXNU --uefi uefi-umi --sheng UniXNU-sheng
cd umi-work
python3 devices/umi/scripts/check-umi-repository.py \
  --unixnu sources/UniXNU --out out/repository-check
python3 -m unittest discover -s tests -p 'test_umi_touch_trace.py'
```

The setup tool refuses an existing output directory or mismatched source pins.
It copies host scripts and tests, then links the three source checkouts and this
device repository. Firmware staging modifies the supplied UEFI checkout, so use
a dedicated checkout. Generated outputs stay under `umi-work/out/`.

## Source kernel baseline

```sh
python3 tools/build_umi_xnu.py --stage all --profile phone -j 6
```

This fetches the pinned public source dependencies, builds the support archives
and source kernel. It does not prelink Apple components or produce a complete
Hello image. The base is XNU `10063.141.1` / Darwin `23.6.0`; the original donor
kernel is `10063.142.1.703.8`. They are distinct version pins.

## Hello configuration and required local inputs

The tested phone profile adds prelinked crypto, PMGR service integration, GIC
diagnostics, eight-core startup, native UFS, authenticated OS/SystemOS mounting,
persistent Data, legacy display and the ST FTS/HID path. The source
entry points are `build_umi_xnu.py`, `build_umi_prelink.py`,
`build_umi_data_display.py`, `prepare_umi_uefi.py` and `build_umi_uefi.py`.

Full reproduction is not yet a single clean-clone command. These tools still
consume local generated records, including:

- Extracted iPad7,1 / 17.7.11 / 21H461 inputs, matching `ipsw-inputs.json`.
- ABI metadata under `out/umi/storage-abi/`, verified policy/trust-cache inputs,
  and matching reference Mach-O files used by the original driver bindings.
- A packed APFS Data seed and its adjacent identity JSON; OS/SystemOS image
  metadata; the corresponding root, prelink and ADT provenance records.
- The phone's measured boot/DTBO/FDT evidence and verified XBL import manifest.

Some archive recipes retain paths named `qemu-*` from the earlier ABI research.
These are input records, not a requirement to run QEMU for each phone build.
`--reuse-storage-from 55` is a local incremental-build shortcut and is not a
fresh-clone build instruction. Packaging those provenance-generation steps into
a self-contained build flow remains follow-up work.

For the currently tested firmware path, use `--display-profile inherited
--input-profile buttons --payload-profile ram --loader-profile darwinboot`.
The final root profile uses a 124 MiB payload and a `0x130000000` owned-memory
window on the tested 12 GiB handset, rather than the baseline board's 64 MiB
payload and 256 MiB window.

IPSW contents, trust caches, Data seeds, vendor firmware, generated kernels and
device dumps are intentionally absent. The original one-device partition-write
scripts are also absent: their serial and partition assumptions are not a
general installer. Re-measure another handset before any partition operation.

## Touch and log checks

Attempt 80 uses `umi-fts-gpi=1` for native GPI DMA I²C. The startup path enables
the board's native always-on PM8150B GPIO5 rail before the FTS supply/reset
sequence, requiring the tested PMIC/pin profile and EE0 ownership and verifying
the enable readback after 4 ms. Do not reuse these board constants on other devices.
The native reference is the
[LineageOS SM8250 kernel at 71b13e6](https://github.com/LineageOS/android_kernel_xiaomi_sm8250/tree/71b13e62f057a649b77fe4062feb73ee72ad609c);
source hashes are recorded under `package/touch/*-reference.json`.
Those reference files retain their build-time status for provenance; current
hardware results are recorded separately in `docs/validation.json`.

`tools/check_umi_touch.py --attempt <number>` runs the C++ protocol/fault tests,
CRC decoder checks and RAM-console budget check. Its final layout audit requires
the original public ST parser at the path used by
`tools/check_umi_fts_sysinfo_layout.py`. Obtain `ftsCore.c` and `ftsCore.h` from
[MiCode umi-q-oss at db67ca6](https://github.com/MiCode/Xiaomi_Kernel_OpenSource/tree/db67ca6001320efc1f945c270635434fc403a9d4/drivers/input/touchscreen/fts_521/fts_lib);
the script verifies the parser hash before using it.

`tools/decode_umi_xnu_trace.py` and the `umi_*_trace.py` modules decode retained
RAM logs. Incomplete records remain incomplete; a successful HID attachment is
not counted as a physical touch report. Tests that consume generated payloads
or device evidence require those local inputs and are not clean-clone smoke tests.

## Local Mac native-UFS chain (2026-12-21)

The phone root path can be built and qualified locally on macOS arm64; one full
iteration is about three minutes instead of 20–40 minutes on CI. The storage-ABI
qualification alone runs in ~3 minutes locally.

One-time host setup:

```sh
brew install llvm lld qemu cmake
git -C sources/uefi-umi submodule update --init --recursive \
    Mu_Basecore Common/Mu Common/Mu_OEM_Sample Silicium-ACPI
python3 -m pip install -r sources/uefi-umi/pip-requirements.txt   # edk2toollib / edk2toolext
```

Chain:

```sh
python tools/umi_storage_abi.py            # QEMU storage-ABI qualification
python tools/build_umi_xnu.py --stage all --jobs 6 --early-trace \
       --crypto-bootstrap prelinked --native-ufs
python tools/build_umi_prelink.py --profile phone --early-trace \
       --output out/umi-xnu/umi/kernel/prelinked-kernel.macho
# minimal APFS root (link proof) -> out/umi/root/volume-uuid.txt
python devices/umi/scripts/make-umi-adt.py ... \
       --root-match-volume-uuid "$(cat out/umi/root/volume-uuid.txt)"
UMI_ALLOW_UNQUALIFIED_PRELINK=1 \
UMI_PAYLOAD_BOOT_ARGS="native-ufs-root=1 native-ufs-diagnostics=1" \
python tools/build_umi_uefi.py --firmware local-inputs --evidence local-inputs/evidence \
       --display-profile inherited --input-profile buttons --payload-profile ram \
       --loader-profile darwinboot --ram-check xnu-prelink -j 6
```

`--early-trace` plus `UMI_CONSOLE_PATCH=nofb` is the forensics configuration: the
panel console is dropped and the kernel mirrors its console into the ramoops ring,
which is read back by temporarily booting TWRP (`fastboot boot`, no flashing) and
dumping `/sys/fs/pstore/console-ramoops-0`.

### Writing the root image to userdata

`prepare_umi_root.py` builds `out/umi-xnu/umi/userdata/userdata-root.img` and
records `status: built_not_flashed`; no repository tool flashes it. On umi the
target is `/dev/block/bootdevice/by-name/userdata` -> `/dev/block/sda34`; verify
`blockdev --getsize64` equals `userdata_bytes` in `userdata-root.json` before
writing. Do not pipe the image through `adb shell` (not binary-safe from a Windows
host): push 1 GiB chunks, verify `sha256sum` on the device, `dd ... seek=...
conv=notrunc`, then delete the chunk. The write destroys the Android user data in
the covered range.

### owner-root prerequisites

`--owner-root audit|trust` runs `build_umi_storage_providers.py`, which needs
`out/umi-xnu/umi/kernel/qemu-native-ufs-trace.macho` (plus its plan) and
`--snapshot out/umi-qemu/29-aes-live-metadata/gdb-stop.json`. Those records have no
producer in this repository and are not published; `check_umi_native_ufs_qemu.py`
only validates `out/umi-qemu/25-native-ufs-policy` and `26-native-ufs-screen`.
A clean checkout therefore cannot build the owner-root profile, which is what
carries the root past `rootvp not authenticated after mounting`.

### Payload budget

The native-UFS payload volume is 124 MiB because the handset boot partition is
128 MiB including the UEFI/DTB/header, and the prelinked kernel must leave 4 MiB.
The local build produces a 119.1 MiB kernel; CI produces 121.2 MiB and fails with
`kernel leaves less than 4 MiB in the selected FAT volume`.
