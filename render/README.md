# Verified reuse of VC3D render tiles

Use [safe_render.py](safe_render.py) when trying different slice spacings on the **same local crop**. It runs the original Windows executable. It checks the source, renderer, settings and completed output before letting an existing tile participate in a new run.

## Reproduce the comparison

Use a fresh checkout in a short path, 64-bit Windows, Python 3.12.10 and PowerShell. Extract the [official VC3D c8f4980 Windows ZIP](https://github.com/ScrollPrize/villa/releases/download/vc3d-archive-latest-498488819/VC3D-c8f4980-2026-12-26-win64.zip) with its DLLs intact. The tested archive SHA-256 is `33cf728eb8375309b775166e8923f4d10449ae2d4322c122b46c8627acc4a28f`. The test checks the executable SHA-256 against `2ae178874a0a99b7bf92c6d3b8caa741448e53dceb6dfc032f68f431bfb94ce6`.

From the repository root, adjust the executable location and run these commands. The renderer wrapper requires 11 GiB free on the output disk, or 15 GiB on drive D. The example actually uses a small fraction of that reserve.

```powershell
$env:VC_RENDER_EXE = 'C:\VC3D\bin\vc_render_tifxyz.exe'
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r render\requirements.txt
.\.venv\Scripts\python.exe -B render\prepare_public.py
.\.venv\Scripts\python.exe -B render\verify.py
.\.venv\Scripts\python.exe -B render\visual\plates.py
```

[Preparation](prepare_public.py) checks [13 pinned public files](source_sha256.json). It copies eight complete CT chunks into three nonoverlapping blocks, shifts XYZ by integer origins, and verifies that the original coordinates are recoverable exactly. Each 6×6 mesh has at least eight source voxels of margin. The fixed grid windows begin at row/column (217,214), (226,194), (228,209). No labels are used. The data come from one [PHerc. 9B acquisition](https://scrollprize.org/data_browser/PHerc0009B), reconstruction 20250521125136 at 8.64 µm, segment 20250919125754. The windows were chosen from available geometry before comparing the renders. They are small technical test cases.

[Verification](verify.py) creates its own `render/evaluation` directory. It intentionally damages selected **test copies** and refuses an existing test directory. A successful run prints `KEEP` and creates `render/evaluation/result.json`. Its time limit is 480 s. [The figures](visual/README.md) can then be regenerated. Use another clean checkout to repeat the procedure.

## Use the wrapper

For the first downloaded field, run the command below twice. The second call should report `reused`. Change `--slice-step 1` to `--slice-step 2` and run it again to obtain `rebuilt`.

```powershell
.\.venv\Scripts\python.exe -B render\safe_render.py $env:VC_RENDER_EXE -- -v render\fixtures\0\volume.zarr -s render\fixtures\0\mesh.tifxyz --scale 2 -g 0 --cache-gb 0 -n 3 --slice-step 1 --pyramid 0 --voxel-size 8.64 --voxel-unit micrometer --zarr-output sample.zarr
```

Read **`sample.zarr/0`** as Zarr v2. Check the final JSON status and the return code. For data of your own, supply the true level-zero pitch in micrometres. The test only covers integer steps 1 and 2, three slices, scale 2 and a dense uint8 input.

| State | Action |
|---|---|
| New destination | Render in a staging folder, check that each tile is present, decode the array and record file hashes. |
| Matching inputs and output | Recheck the stored files and decode the array without another render. |
| Source, mesh, settings, executable or adjacent DLLs changed | Render from scratch and retain the prior store as a sibling backup. |
| One or more damaged or absent output tiles, settings unchanged | Copy verified tiles to staging with their timestamps, let the native renderer fill gaps and validate the replacement. If no reusable tiles remain, rebuild. |
| Missing physical input or unknown output owner | Stop. Supply a complete crop or choose a new output directory. |

The receipt covers local files and records absolute paths. Treat it as a record of a trusted run. Use one writer, stable input files and a local disk. If a process stops during replacement, inspect the lock, staging folder and `.previous-*` siblings before retrying. Backups accumulate. Keep Zarr stores, logs and receipts private because they contain local paths. The two directory renames are separate operations and do not provide crash-atomic replacement.

## Results and limitations

[Native resume](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/apps/src/vc_render_tifxyz.cpp#L455-L460) skips existing chunks. The [metadata writer](https://github.com/ScrollPrize/villa/blob/c8f4980/volume-cartographer/apps/src/vc_render_tifxyz.cpp#L1716-L1722) can then describe new settings. In each field the step-2 request left the exact step-1 pixels under step-2 metadata. Increasing the spacing moved the two outer slices from ±8.64 to ±17.28 µm. The middle slice did not move. In-plane sampling was nominally 4.32 µm.

| Field | Native values different from fresh step 2 | After rebuild | Views |
|---|---:|---:|---|
| 1 | 77,544 / 172,800 | 0 | [Render](visual/field-1-render.png) · [Offsets](visual/field-1-offsets.png) · [XY, XZ, YZ](visual/field-1-sections.png) |
| 2 | 77,653 / 172,800 | 0 | [Render](visual/field-2-render.png) · [Offsets](visual/field-2-offsets.png) · [XY, XZ, YZ](visual/field-2-sections.png) |
| 3 | 78,035 / 172,800 | 0 | [Render](visual/field-3-render.png) · [Offsets](visual/field-3-offsets.png) · [XY, XZ, YZ](visual/field-3-sections.png) |

Each denominator includes the unchanged central slice and empty canvas margins. We separately truncated one tile to four bytes and removed another on a distinct run. Stock resume filled the absent tile correctly with unchanged settings, but left the truncated one unreadable. The wrapper repaired both cases in all three fields, preserving bytes and modification times of three healthy tiles per case. Removing an input tile caused refusal. [Two runs](evidence.json) agreed on the decoded array hashes and figures.

Hashing and validating the files adds overhead. In the two runs, median elapsed time was 1.01 s for verified reuse and 1.48 s for repair. The median for all native invocations across these tiny test cases was 0.125 s. The tool targets consistency. It offers no speed advantage on these small renders.

- The wrapper expects local, dense, level-zero Zarr v2 volumes and tifxyz folders, each up to 1 GiB. Input inventory reads every file. Sparse stores that omit valid empty chunks can trigger a refusal. A missing file cannot be inferred to mean zero. The wrapper checks presence and hashes, but cannot certify the original source or detect all pre-existing corruption.
- This Windows build was tested with `--cache-gb 0`. The wrapper limits the native call to 100 s. A separate cache-enabled launch did not exit within the test budget. No claim is made for other builds, remote sources, GPU rendering, TIFF output or pyramids.
- Read only the level-zero array. Even with `--pyramid 0`, the upstream root metadata can list absent levels 1–5. The wrapper preserves the native metadata. Decimal steps subject to float rounding can trigger a conservative refusal.
- The example verifies values relative to fresh renders and registered CT sections. It does not assess ink, identify letters, or establish that a mesh follows the correct sheet.

Source images and derived views are licensed under [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). [Full data credit](visual/README.md#data-credit). Code is [MIT](../LICENSE).
