"""Verify and repair local VC render tiles in a separate staging store."""
import argparse
import hashlib
import itertools
import json
import math
import re

import zarr
from pathlib import Path
import shutil
import subprocess
import sys
import uuid

STAMP = ".render-receipt.json"


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def inventory(root, *, output=False):
    if not root.is_dir():
        raise ValueError(f"Missing directory {root}")
    result = {}
    for entry in sorted(root.rglob("*")):
        if entry.is_symlink() or entry.is_junction():
            raise ValueError(f"Linked entry {entry}")
        if entry.is_dir() or (output and entry == root / STAMP):
            continue
        if not entry.is_file():
            raise ValueError(f"Unexpected entry {entry}")
        result[entry.relative_to(root).as_posix()] = digest(entry)
    if not result:
        raise ValueError("Empty store")
    return result


def complete(level):
    """Require every physical chunk, including edge chunks, in a dense v2 array."""
    meta = json.loads((level / ".zarray").read_bytes())
    if meta["zarr_format"] != 2 or len(meta["shape"]) != 3 or len(meta["chunks"]) != 3:
        raise ValueError("Expected a ZYX v2 array")
    sep = meta.get("dimension_separator", ".")
    if sep not in ("/", ".") or min(meta["shape"] + meta["chunks"]) < 1:
        raise ValueError("Invalid Zarr geometry")
    axes = [range((n - 1) // c + 1) for n, c in zip(meta["shape"], meta["chunks"])]
    for key in itertools.product(*axes):
        file = level / sep.join(map(str, key))
        if not file.is_file() or file.stat().st_size == 0:
            raise ValueError(f"Missing physical support {file}")
        if (meta["compressor"] is None and not meta.get("filters")
                and meta["dtype"] in ("|u1", "<u1")
                and file.stat().st_size != math.prod(meta["chunks"])):
            raise ValueError(f"Truncated input {file}")


def validate_render(out, slices, step):
    complete(out / "0")
    arr = zarr.open_array(str(out / "0"), mode="r")
    attrs = json.loads((out / ".zattrs").read_bytes())
    if arr.shape[0] != slices or attrs["num_slices"] != slices or attrs["slice_step"] != step:
        raise ValueError("Unexpected render geometry")
    # Read each physical tile back through a second decoder before accepting it.
    for index in itertools.product(*(range(0, n, c) for n, c in zip(arr.shape, arr.chunks))):
        _ = arr[tuple(slice(i, i + c) for i, c in zip(index, arr.chunks))]


def stage_trusted_tiles(out, tmp, observed, expected):
    def tile(name):
        return bool(re.fullmatch(r"0/[0-9]+/[0-9]+/[0-9]+", name))

    good = {key for key, value in observed.items() if expected.get(key) == value}
    if not {".zattrs", ".zgroup", "0/.zarray"} <= good:
        return 0
    if not all(name in good or tile(name) for name in expected):
        return 0
    valid = [name for name in good if tile(name)]
    if not valid:
        return 0
    for name in [".zattrs", ".zgroup", "0/.zarray", *valid]:
        dest = tmp / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(out / name, dest)
        if digest(dest) != expected[name]:
            raise RuntimeError("Render changed during staging")
    return len(valid)


def run(exe, flags):
    p = argparse.ArgumentParser(allow_abbrev=False)
    p.add_argument("-v", "--volume", required=True, type=Path)
    p.add_argument("-s", "--segmentation", required=True, type=Path)
    p.add_argument("-g", "--group-idx", required=True, type=int, choices=[0])
    p.add_argument("--scale", required=True, type=float)
    p.add_argument("-n", "--num-slices", default=1, type=int)
    p.add_argument("--slice-step", default=1, type=float)
    p.add_argument("--cache-gb", default=0, type=int, choices=[0])
    p.add_argument("--voxel-size", required=True, type=float)
    p.add_argument("--voxel-unit", required=True, choices=["micrometer"])
    p.add_argument("--pyramid", required=True, choices=["0"])
    p.add_argument("--zarr-output", required=True, type=Path)
    a = p.parse_args(flags)
    if a.num_slices < 1 or a.cache_gb < 0 or not all(
        math.isfinite(x) and x > 0 for x in (a.scale, a.slice_step, a.voxel_size)
    ):
        raise ValueError("Invalid render settings")
    exe = exe.resolve(strict=True)
    vol, mesh = (x.resolve(strict=True) for x in (a.volume, a.segmentation))
    if a.zarr_output.is_symlink() or a.zarr_output.is_junction():
        raise ValueError("Linked output")
    out = a.zarr_output.resolve()
    for path in (vol, mesh, exe, Path(__file__).resolve()):
        if path.is_relative_to(out) or out.is_relative_to(path):
            raise ValueError("Input and output must be disjoint")
    params = ["-v", str(vol), "-s", str(mesh), "--scale", str(a.scale), "-g", "0",
              "--cache-gb", str(a.cache_gb), "-n", str(a.num_slices),
              "--slice-step", str(a.slice_step), "--pyramid", "0",
              "--voxel-size", str(a.voxel_size), "--voxel-unit", a.voxel_unit]

    def provenance():
        # This version targets self-contained local crops, not remote whole volumes.
        for folder in (vol, mesh):
            size = 0
            for path in folder.rglob("*"):
                if path.is_file():
                    size += path.stat().st_size
                    if size > 2**30:
                        raise ValueError("Use a local crop no larger than 1 GiB")
        complete(vol / "0")
        dlls = {f.name: digest(f) for f in exe.parent.glob("*.dll")}
        return dict(version=2, exe=digest(exe), runtime=dlls, args=params,
                    volume=inventory(vol), mesh=inventory(mesh))

    out.parent.mkdir(parents=True, exist_ok=True)
    lock = out.with_name(out.name + ".lock")
    with lock.open("x") as f:
        f.write(str(out))
    try:
        prior = None
        repair = False
        before = provenance()
        if out.exists():
            receipt = out / STAMP
            if not receipt.is_file() or receipt.is_symlink():
                raise ValueError("Existing render has no trusted receipt, choose a new output")
            old = json.loads(receipt.read_bytes())
            if old.get("location") != str(out) or old.get("inputs", {}).get("version") != 2:
                raise ValueError("Unknown render owner")
            observed = inventory(out, output=True)
            repair = old["inputs"] == before
            if repair and observed == old["files"]:
                validate_render(out, a.num_slices, a.slice_step)
                return dict(action="reused", output=str(out))
            prior = out.with_name(out.name + ".previous-" + uuid.uuid4().hex)
        if shutil.disk_usage(out.parent).free < (15 if out.drive.upper()=="D:" else 11)*2**30:
            raise OSError("Insufficient disk reserve")
        tmp = out.with_name(out.name + ".staging-" + uuid.uuid4().hex + ".zarr")
        trusted = stage_trusted_tiles(out, tmp, observed, old["files"]) if repair else 0
        extra = ["--resume"] if trusted else []
        subprocess.run([str(exe), *params, "--zarr-output", str(tmp), *extra], check=True,
                       stdout=sys.stderr, timeout=100)
        validate_render(tmp, a.num_slices, a.slice_step)
        if provenance() != before:
            raise RuntimeError("Inputs changed during render")
        stamp = dict(location=str(out), inputs=before, files=inventory(tmp))
        with (tmp / STAMP).open("x", encoding="utf-8") as f:
            json.dump(stamp, f, sort_keys=True)
        if prior:
            out.rename(prior)
        try:
            tmp.rename(out)
        except BaseException:
            if prior and not out.exists():
                prior.rename(out)
            raise
        action = "repaired" if trusted else ("rebuilt" if prior else "rendered")
        return dict(action=action, output=str(out), reused_tiles=trusted,
                    backup=str(prior) if prior else None)
    finally:
        lock.unlink()


if __name__ == "__main__":
    if len(sys.argv) < 4 or sys.argv[2] != "--":
        raise SystemExit("safe_render.py EXE -- [render options]")
    print(json.dumps(run(Path(sys.argv[1]), sys.argv[3:])))
