"""Fetch only the pinned public PHerc0009B source files for three test windows."""
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from itertools import product
from pathlib import Path
from urllib.request import urlopen
import numpy as np
import tifffile

ROOT = Path(__file__).resolve().parent
CT = "https://vesuvius-challenge-open-data.s3.amazonaws.com/PHerc0009B/volumes/20250521125136-8.640um-1.2m-116keV-masked.zarr/0/"
MESH = "https://vesuvius-challenge-open-data.s3.amazonaws.com/PHerc0009B/segments/20250919125754-auto_grown_20250919055754487_inp_hr/mesh/20250919125754-on-20250521125136-8.64um.tifxyz/"
SOURCES = ROOT / "source_sha256.json"
# Fixed before inspecting the official volume. Row/column and first/last chunk box.
WINDOWS = [[217, 214, [5888, 3968, 3328], [256, 128, 256]], [226, 194, [6016, 4096, 3712], [256, 128, 128]], [228, 209, [6144, 3968, 3328], [128, 128, 256]]]
work = ROOT / "public"
dest = ROOT / "fixtures"


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def save(path, value):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(value, f, indent=2, allow_nan=False)
        f.write("\n")


def key(t):
    return "/".join(map(str, t))


def fetch(name):
    category, item = name.split("/", 1)
    url = (CT if category == "ct" else MESH) + item
    path = work / name
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with urlopen(url, timeout=40) as rsp:
            b = rsp.read(8 * 2**20 + 1)
        if not 0 < len(b) <= 8 * 2**20:
            raise ValueError(url)
        if hashlib.sha256(b).hexdigest() != pins[name]:
            raise ValueError("Unexpected content at " + url)
        with path.open("xb") as f:
            f.write(b)
    if sha(path) != pins[name]:
        raise ValueError("Source changed at " + url)


def main():
    if dest.exists():
        raise FileExistsError("Use a fresh directory")
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(fetch, pins))
    mesh = work / "mesh"
    pts = np.stack([tifffile.imread(mesh / (k + ".tif")) for k in "zyx"], -1)
    meta = json.loads((mesh / "meta.json").read_bytes())
    arr = json.loads((work / "ct/.zarray").read_bytes())
    assert arr["shape"] == [9598, 7837, 7837] and arr["chunks"] == [128]*3
    assert arr["compressor"] is None and not arr["filters"] and arr["dtype"] == "|u1"
    assert arr["order"] == "C" and arr["dimension_separator"] == "/"
    dest.mkdir()
    manifest = dict(source_ct=CT, source_mesh=MESH, input_sha256=pins,
                    spacing_um=8.64, margin_voxels=8, cases=[])
    for i, (row, col, start, size) in enumerate(WINDOWS):
        folder = dest / str(i)
        vol, surf = folder / "volume.zarr", folder / "mesh.tifxyz"
        (vol / "0").mkdir(parents=True)
        surf.mkdir()
        offset, shape = np.array(start), np.array(size)
        assert not np.any(offset % 128) and not np.any(shape % 128)
        assert np.all(offset >= 0) and np.all(offset + shape <= arr["shape"])
        b = pts[row:row+6, col:col+6]
        local = (b-offset).astype("float32")
        assert b.shape == (6,6,3) and np.array_equal(local+offset,b)
        assert np.all(local>=8) and np.all(local<=shape-9)
        save(vol / ".zgroup", {"zarr_format":2})
        save(vol / ".zattrs", {"multiscales":[dict(version="0.4",name=f"PHerc0009B-{i}",
             axes=[dict(name=k,type="space",unit="micrometer") for k in "zyx"],
             datasets=[dict(path="0",coordinateTransformations=[dict(type="scale",scale=[8.64]*3)])])]})
        save(vol / "0/.zarray",dict(arr,shape=shape.tolist()))
        hashes = {}
        for t in product(*(range(n//128) for n in size)):
            source = key(np.array(t)+offset//128)
            target = vol / "0" / key(t)
            target.parent.mkdir(parents=True,exist_ok=True)
            data = (work / "ct" / source).read_bytes()
            assert len(data) == 128**3 and any(data)
            target.write_bytes(data)
            hashes[source] = sha(target)
            assert hashes[source] == pins["ct/" + source]
        for j,k in enumerate("zyx"):
            tifffile.imwrite(surf/(k+".tif"),local[...,j],photometric="minisblack",metadata=None)
        save(surf/"meta.json",dict(meta,uuid=f"PHerc0009B-{i}",
             bbox=[v[:,::-1].tolist()[0] for v in (local.min((0,1))[None],local.max((0,1))[None])]))
        manifest["cases"].append(dict(id=i,grid_start_rc=[row,col],grid_shape=[6,6],valid_nodes=36,
                    offset_zyx=start,shape_zyx=size,source_chunk_sha256=hashes,
                    margin_low_zyx=local.min((0,1)).tolist(),margin_high_zyx=(shape-1-local.max((0,1))).tolist(),
                    output_sha256={f.relative_to(folder).as_posix():sha(f) for f in sorted(folder.rglob("*")) if f.is_file()}))
    save(dest / "manifest.json", manifest)


if __name__ == "__main__":
    pins = json.loads(SOURCES.read_bytes())
    main()
