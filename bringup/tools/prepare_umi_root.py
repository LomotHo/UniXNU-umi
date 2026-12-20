#!/usr/bin/env python3
"""Build the official SHNGROOT OS/SystemOS layout without flashing.

Uses upstream IPSW verification and read-only hdiutil attachment. Copies one
whole disk image at a time so the host need not retain both DMGs and both raw
images simultaneously. An interrupted image has no valid manifest and cannot
be mistaken for a completed root image.
"""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import struct
import subprocess
import sys
import tomllib
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"sources/UniXNU/scripts"))
from unixnu.cli import parser as upstream_parser
from unixnu.config import Context
from unixnu.ipsw import Ipsw
from unixnu.userdata import attach,image_size

MIB=1<<20
CHUNK=8*MIB

def hash_window(path,offset,size):
    digest=hashlib.sha256()
    with path.open("rb") as f:
        f.seek(offset)
        while size:
            data=f.read(min(size,CHUNK))
            if not data: raise ValueError("short root image")
            digest.update(data)
            size-=len(data)
    return digest.hexdigest()

def compact_raw_cache(path,expected):
    """Compact only a verified *raw* DMG; round-trip before removing its cache."""
    info=plistlib.loads(subprocess.check_output(["hdiutil","imageinfo","-plist",str(path)]))
    size=path.stat().st_size
    if info["Class Name"]!="CRawDiskImage" or info["Size Information"]["Total Bytes"]!=size:
        raise ValueError("Only byte-identical raw disk image caches may be compacted")
    if hash_window(path,0,size)!=expected: raise ValueError("Input pin mismatch")
    packed=path.with_suffix(path.suffix+".raw.gz")
    partial=packed.with_suffix(".partial")
    if packed.exists() or partial.exists(): raise ValueError("Compressed cache already exists")
    with path.open("rb") as src, partial.open("xb") as dst:
        with gzip.GzipFile(filename="",mode="wb",fileobj=dst,compresslevel=6,mtime=0) as output:
            shutil.copyfileobj(src,output,CHUNK)
        dst.flush()
        os.fsync(dst.fileno())
    digest=hashlib.sha256()
    count=0
    with gzip.open(partial,"rb") as src:
        while data:=src.read(CHUNK):
            digest.update(data); count+=len(data)
    if count!=size or digest.hexdigest()!=expected:
        raise ValueError("Compressed raw input failed round-trip verification")
    partial.rename(packed)
    metadata={"original_sha256":expected,"raw_bytes":size,
        "compressed_sha256":hash_window(packed,0,packed.stat().st_size),
        "imageinfo":info,"round_trip_verified":True}
    packed.with_suffix(".json").write_text(json.dumps(metadata,indent=2)+"\n")
    path.unlink()
    print(f"Compacted verified raw cache: {packed.name}",flush=True)

def collect_identifiers(node,out):
    identifier=node.get("DeviceIdentifier")
    if identifier:
        out.append(identifier)
    for key in ("Partitions","APFSVolumes","APFSPhysicalStores"):
        for child in node.get(key,[]) or []:
            collect_identifiers(child,out)


def attach_with_volumes(dmg):
    """Attach read-only and let macOS start the APFS container.

    The repository attach() passes -nomount, which leaves the container's
    volume nodes uncreated, so no volume identity can be read.
    """
    result=subprocess.run(["hdiutil","attach","-readonly","-noverify","-noautofsck","-plist",str(dmg)],
                          capture_output=True,text=True)
    if result.returncode==0:
        try:
            entities=plistlib.loads(result.stdout).get("system-entities",[])
        except Exception:
            entities=[]
        devices=[e.get("dev-entry") for e in entities if e.get("dev-entry")]
        whole=[d for d in devices if d and d.startswith("/dev/disk") and "s" not in d.split("/dev/disk")[-1]]
        if whole:
            return sorted(whole,key=len)[0]
    return attach(dmg)


KNOWN_OS_UUID = uuid.UUID("04769D26-2CA0-4825-B443-E2E5F88300F2")
MAGIC_INDEX = 64
WINDOW = 1024
OBJ_SIZES = (24, 32)
_CALIBRATED = {"layout": (None, None)}


KNOWN_VOLUME_UUIDS = {
    # check_umi_owner_root_qemu.py / run_umi_qemu.py pin the qualified OS volume.
    "OS": "04769D26-2CA0-4825-B443-E2E5F88300F2",
}


def apfs_windows(device, chunk=64 << 20, overlap=8192):
    """Raw windows around every APFS volume-superblock magic on the device.

    The volume superblock starts with obj_phys_t, whose size differs between
    APFS revisions, so the block start is not assumed: each window keeps the
    magic at a fixed index and the layout is calibrated later.
    """
    path = device.replace("/dev/disk", "/dev/rdisk")
    windows = []
    with open(path, "rb") as stream:
        base = 0
        tail = b""
        while True:
            data = stream.read(chunk)
            if not data:
                break
            buffer = tail + data
            buffer_base = base - len(tail)
            position = 0
            while True:
                hit = buffer.find(b"APSB", position)
                if hit < 0:
                    break
                start = hit - MAGIC_INDEX
                if start >= 0 and start + WINDOW <= len(buffer):
                    windows.append((buffer_base + hit, buffer[start:start + WINDOW]))
                position = hit + 1
            tail = buffer[-overlap:]
            base += len(data)
    return path, windows


def uuid_at(window, obj, delta):
    index = MAGIC_INDEX - obj + delta
    if index < 0 or index + 16 > len(window):
        return None
    raw = window[index:index + 16]
    if not any(raw):
        return None
    try:
        return uuid.UUID(bytes=raw)
    except ValueError:
        return None


def calibrate(windows, known):
    """Find (obj_phys size, struct offset) that yields the known volume UUID."""
    for obj in OBJ_SIZES:
        for delta in range(160, 340):
            for _, window in windows:
                if uuid_at(window, obj, delta) == known:
                    return obj, delta
    return None, None


def apfs_uuids(device):
    path, windows = apfs_windows(device)
    obj, delta = _CALIBRATED["layout"]
    if (obj, delta) == (None, None):
        obj, delta = calibrate(windows, KNOWN_OS_UUID)
        if (obj, delta) != (None, None):
            _CALIBRATED["layout"] = (obj, delta)
    values = set()
    indexes = set()
    rejected = 0
    previews = {}
    if (obj, delta) != (None, None):
        for _, window in windows:
            index = MAGIC_INDEX - obj + 36
            if 0 <= index and index + 4 <= len(window):
                fs_index = struct.unpack_from("<I", window, index)[0]
            else:
                fs_index = 1 << 31
            if fs_index > 100:
                rejected += 1
                continue
            indexes.add(fs_index)
            value = uuid_at(window, obj, delta)
            if value is not None:
                values.add(value)
                start = MAGIC_INDEX - obj + delta + 16
                raw = window[start:start + 320]
                text = "".join(chr(b) if 32 <= b < 127 else "." for b in raw)
                previews[str(value)] = text
    return [offset for offset, _ in windows], values, indexes, (obj, delta), rejected, previews


def apfs_volume_uuid(device):
    hits, values, indexes, layout, rejected, previews = apfs_uuids(device)
    return sorted(values, key=str), layout, hits, indexes, rejected, previews


def plist(command):
    try:
        return plistlib.loads(subprocess.check_output(command))
    except subprocess.CalledProcessError:
        return None


def write_volume_info(out,name,device):
    """Record the attached read-only volume identity the owner-policy step needs."""
    listing=plist(["diskutil","list","-plist",device]) or {}
    identifiers=[]
    for entry in listing.get("AllDisksAndPartitions",[]):
        collect_identifiers(entry,identifiers)
    if not identifiers:
        identifiers=[device.replace("/dev/","")]
    volumes=[]
    seen=set()
    for identifier in identifiers:
        if identifier in seen:
            continue
        seen.add(identifier)
        info=plist(["diskutil","info","-plist",f"/dev/{identifier}"])
        if not info:
            continue
        volumes.append({key:info.get(key) for key in
                        ("DeviceNode","FilesystemType","VolumeName","VolumeUUID","Writable","Content")})
        # A read-only attach with -nomount does not materialise the APFS volume
        # nodes, so ask the container itself for its volumes.
        if info.get("Content")=="Apple_APFS" or info.get("FilesystemType")=="apfs":
            apfs=plist(["diskutil","apfs","list","-plist",f"/dev/{identifier}"]) or {}
            for container in apfs.get("Containers",[]):
                for volume in container.get("Volumes",[]):
                    uuid=volume.get("APFSVolumeUUID") or volume.get("VolumeUUID")
                    if not uuid:
                        continue
                    volumes.append({"DeviceNode":"/dev/"+str(volume.get("VolumeIdentifier","")),
                                    "FilesystemType":"apfs",
                                    "VolumeName":volume.get("Name"),
                                    "VolumeUUID":uuid,
                                    "Writable":False,
                                    "Content":"Apple_APFS"})
    unique=[]
    for volume in volumes:
        if volume.get("FilesystemType")=="apfs" and volume.get("VolumeUUID"):
            if any(other.get("VolumeUUID")==volume["VolumeUUID"] for other in unique):
                continue
        unique.append(volume)
    apfs=[v for v in unique if v.get("FilesystemType")=="apfs" and v.get("VolumeUUID")]
    if not apfs:
        values,layout,hits,indexes,rejected,previews=apfs_volume_uuid(device)
        print(f"{name}: {len(hits)} APFS magic hits ({rejected} rejected by fs_index; "
              f"kept fs_index {sorted(indexes)[:6]}); "
              f"calibrated layout obj={layout[0]} delta={layout[1]}; "
              f"uuids {[str(v) for v in values]}",flush=True)
        for value in values:
            print(f"{name}: {value} after-uuid ascii: {previews.get(str(value), '')[:200]}",
                  flush=True)
        expected = KNOWN_VOLUME_UUIDS.get(name)
        chosen = None
        if expected:
            for value in values:
                if str(value).upper() == expected.upper():
                    chosen = value
                    break
            if chosen is None:
                raise SystemExit(f"{name}: recorded volume UUID {expected} not present in "
                                 f"{[str(v) for v in values]}")
        elif len(values) == 1:
            chosen = values[0]
        if chosen is not None:
            unique.append({"DeviceNode":device,"FilesystemType":"apfs","VolumeName":None,
                           "VolumeUUID":str(chosen).upper(),"Writable":False,
                           "Content":"Apple_APFS"})
        elif values:
            raise SystemExit(f"{name}: multiple APFS volume UUIDs and none recorded: "
                             f"{[str(v) for v in values]}")
    (out/f"{name}-volume-info.json").write_text(json.dumps(unique,indent=2)+"\n")
    apfs=[v for v in unique if v.get("FilesystemType")=="apfs" and v.get("VolumeUUID")]
    print(f"{name}: recorded {len(unique)} volume entries; apfs={len(apfs)}",flush=True)
    if len(apfs)!=1:
        raise SystemExit(f"{name}: expected exactly one APFS volume with a UUID, found {len(apfs)}: {unique}")


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--release-input-cache",action="store_true",
                   help="remove each newly downloaded, hash-verified DMG after its raw window is verified")
    p.add_argument("--compact-systemos-cache",action="store_true",
                   help="gzip the verified raw SystemOS download to reduce temporary disk usage")
    a=p.parse_args()
    board=tomllib.loads((ROOT/"devices/umi/board.toml").read_text())
    if a.compact_systemos_cache:
        cache=ROOT/"out/umi-xnu/ipsw/21H461/044-76034-038.dmg"
        compact_raw_cache(cache,board["ipsw"]["sha256"][cache.name])
        return
    geometry=board["userdata"]
    assert (geometry["first_lba"],geometry["last_lba"],geometry["lba_bytes"])==(0x2c0000,0x3b51ffa,4096)
    capacity=(geometry["last_lba"]-geometry["first_lba"]+1)*4096
    ctx=Context(upstream_parser().parse_args([
        "build","userdata","-D",str(ROOT/"devices/umi"),"--out",str(ROOT/"out/umi-xnu")]))
    out=ctx.work/"userdata"
    out.mkdir(parents=True,exist_ok=True)
    image=out/"userdata-root.img"
    partial=out/"userdata-root.img.partial"
    state_path=out/"preparation.json"
    if image.exists(): raise SystemExit("Completed image exists; refusing to overwrite")
    state=json.loads(state_path.read_text()) if state_path.exists() else {
        "format":"SHNGROOT","version":1,"windows":[],"partition_capacity":capacity,
        "upstream_builder_sha256":hashlib.sha256((ROOT/"sources/UniXNU/scripts/unixnu/userdata.py").read_bytes()).hexdigest(),
        "hardware_tested":False,"flash_performed":False}
    if not partial.exists():
        if state["windows"]: raise ValueError("Saved windows without partial image")
        with partial.open("xb") as f: f.truncate(MIB)
    for window in state["windows"]:
        if hash_window(partial,window["offset"],window["size"])!=window["sha256"]:
            raise ValueError("Previously copied window changed")
    cursor=MIB
    if state["windows"]:
        last=state["windows"][-1]
        cursor=last["offset"]+((last["size"]+MIB-1)//MIB)*MIB
    source=Ipsw(ctx)
    with partial.open("r+b") as target:
        target.seek(0)
        if target.read(4096)!=bytes(4096): raise ValueError("Partial image must have an invalid zero manifest")
        target.truncate(cursor)
        for item in geometry["windows"][len(state["windows"]):]:
            member,size,_=source.info(item["component"])
            cache=source.cache/Path(member).name
            packed=cache.with_suffix(cache.suffix+".raw.gz")
            expected=board["ipsw"]["sha256"][cache.name]
            raw_input=False
            if packed.exists():
                metadata=json.loads(packed.with_suffix(".json").read_text())
                if (metadata["original_sha256"]!=expected or not metadata["round_trip_verified"] or
                    metadata["imageinfo"]["Class Name"]!="CRawDiskImage" or
                    metadata["raw_bytes"]!=size or
                    hash_window(packed,0,packed.stat().st_size)!=metadata["compressed_sha256"]):
                    raise ValueError("Compressed raw cache provenance mismatch")
                raw_bytes=size
                dmg=packed
                raw_input=True
            if not cache.exists() and cache.with_suffix(cache.suffix+".partial").exists():
                raise ValueError("Another download is in progress; resume after it completes")
            if not raw_input and not cache.exists() and shutil.disk_usage(out).free<size+2*1024**3:
                raise ValueError("Insufficient host space for the next verified input")
            if not raw_input:
                dmg=source.extract(item["component"])
                if hash_window(dmg,0,dmg.stat().st_size)!=expected:
                    raise ValueError("Cached DMG hash mismatch")
                raw_bytes=image_size(dmg)
            end=cursor+((raw_bytes+MIB-1)//MIB)*MIB
            if end>capacity or raw_bytes<=0 or raw_bytes%512:
                raise ValueError("Invalid root window capacity/alignment")
            if shutil.disk_usage(out).free<raw_bytes+1024**3:
                raise ValueError("Insufficient host space for complete raw window plus 1 GiB reserve")
            print(f"{item['name']}: attaching verified input; copying {raw_bytes} bytes at {cursor:#x}",flush=True)
            device=None if raw_input else attach_with_volumes(dmg)
            if device:
                write_volume_info(out,item["name"],device)
            digest=hashlib.sha256()
            try:
                handle=gzip.open(dmg,"rb") if raw_input else open(device.replace("/dev/disk","/dev/rdisk"),"rb",buffering=0)
                with handle as raw:
                    target.seek(cursor)
                    done=0
                    while done<raw_bytes:
                        data=raw.read(min(CHUNK,raw_bytes-done))
                        if not data: raise ValueError("Short attached disk read")
                        digest.update(data)
                        if data.count(0)==len(data): target.seek(len(data),1)
                        else: target.write(data)
                        done+=len(data)
                    if raw_input and (raw.read(1) or digest.hexdigest()!=expected):
                        raise ValueError("Raw gzip payload differs from original pinned image")
                    target.truncate(end)
                    target.flush()
                    os.fsync(target.fileno())
            finally:
                if device: subprocess.run(["hdiutil","detach",device],check=True)
            if hash_window(partial,cursor,raw_bytes)!=digest.hexdigest():
                raise ValueError("Copied raw window hash mismatch")
            state["windows"].append({"name":item["name"],"component":item["component"],
                "offset":cursor,"size":raw_bytes,"sha256":digest.hexdigest(),
                "input_member":cache.name,"input_sha256":expected,
                "read_only_attachment":not raw_input,"raw_gzip_input":raw_input,
                "copied_window_rehashed":True})
            state_path.write_text(json.dumps(state,indent=2)+"\n")
            cursor=end
            if a.release_input_cache:
                dmg.unlink() # Only this exact verified download, after verified raw copy.
                print(f"{item['name']}: raw window verified; released downloaded DMG cache",flush=True)
        header=bytearray(4096)
        header[:8]=b"SHNGROOT"
        struct.pack_into("<IIQ",header,8,1,len(state["windows"]),cursor)
        for index,w in enumerate(state["windows"]):
            struct.pack_into("<32sQQII32s40s",header,24+128*index,
                w["name"].encode(),w["offset"],w["size"],512,1,bytes.fromhex(w["sha256"]),bytes(40))
        header[4064:]=hashlib.sha256(header[:4064]).digest()
        target.seek(0)
        target.write(header)
        target.flush()
        os.fsync(target.fileno())
    digest=hash_window(partial,0,cursor)
    partial.rename(image)
    state.update({"image":str(image),"image_bytes":cursor,"image_sha256":digest,
        "manifest_sha256":hashlib.sha256(header).hexdigest(),"status":"built_not_flashed",
        "userdata_bytes":capacity})
    (out/"userdata-root.json").write_text(json.dumps(state,indent=2)+"\n")
    print(json.dumps(state,indent=2))

if __name__=="__main__":
    main()
