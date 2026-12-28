# Faster CPU patch planning for tifxyz surfaces

Patch and test package for [ScrollPrize/villa at 9adb258](https://github.com/ScrollPrize/villa/blob/9adb258d71716921549a73e20a0c6a15cc195cf9/vesuvius/src/vesuvius/ink_detection/inference/infer_full3d_tifxyz.py). AI-assisted implementation and packaging.

**2.77× geometric mean speedup** for `build_native_plan` across three full coordinate fields. All compared plan signatures matched, including ordered patch starts, chunk sets and per-target contribution counts. Only CPU planning was timed. No CT reads, model inference, GPU work, output writing, ink accuracy or end-to-end speed were evaluated.

| Full tifxyz field | In bounds | Targets | Patches | Baseline (s) | Patched (s) | Speedup | Peak ratio |
|---|---:|---:|---:|---:|---:|---:|---:|
| PHerc0139 w029 | 1,713,552 | 160,891 | 214,580 | 12.560 | 4.664 | 2.69× | 0.970 |
| PHerc0814 46527 | 175,568 | 20,359 | 27,996 | 1.460 | 0.478 | 3.05× | 0.992 |
| PHerc1667 w029 | 2,530,040 | 228,905 | 301,630 | 18.625 | 7.170 | 2.60× | 0.969 |

Times are medians of two fresh processes per version and field, alternating order. Peak ratio compares maximum Windows process peak working sets through planning (patched / baseline), including setup. The small sample and single machine limit generalization. [Full trials](reference/result_full.json) include a boundary case on PHerc1667 with 682 otherwise valid points outside the volume and 472 targets with contribution counts other than eight.

**Label correction.** The frozen manifest and reports use the local key `pherc0139-w016`. Its public segment is **PHerc0139/20250108000004-w029_2025010827**. Use the mesh URLs and SHA-256 values in [sources.json](sources.json) to identify the inputs.

## What changes

[The patch](planner.patch) deduplicates in-bounds ZYX chunk indices as linear IDs, falling back to row-wise uniqueness when the grid exceeds the platform index range. For a full patch grid, every combination of intersecting starts on the three axes hits the target chunk. Caching these lists and multiplying their lengths gives the count directly. The planner sorts distinct start tuples before constructing patch objects. The general counter for arbitrary patch subsets stays unchanged.

## Reproduce on Windows

Use Git and 64-bit CPython 3.12.10 in a short, writable folder. Preserve file bytes when copying. From the package root in PowerShell, check package hashes, download only the pinned Python source and verify the patch in a temporary Git repository.

```powershell
py -3.12 -B -X utf8 reproduce.py
```

[Recorded patch check](reference/apply.txt) includes the commit, Git version and SHA-256 values before and after applying the patch. To run both frozen evaluators, use a fresh output directory.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -B -X utf8 reproduce.py --run run01
```

This rebuilds `run01/base.py` and `run01/candidate.py`, downloads and verifies only x/y/z TIFFs and meta.json from each public S3 mesh (~61 MiB total), and writes `result.json` and `result_full.json` under `run01`. Volume URLs identify the geometry only. The full run follows a successful crop run. Each evaluator has a 600 s limit. Exit codes are 0 for KEEP, 1 for REVERT and 2 for ABSTAIN in the evaluator reports.

## Protocol and limits

- Windows 11, Ryzen 5 3600, [pinned packages](requirements.txt). Both scripts extract planner definitions with Python's AST. The [upstream package](https://github.com/ScrollPrize/villa/blob/9adb258d71716921549a73e20a0c6a15cc195cf9/vesuvius/pyproject.toml) requires Python 3.14. Full package integration and performance under 3.14 remain unverified.
- Level-0 XYZ, finite nonnegative coordinates, 128³ chunks, 256³ patches, 50% overlap, halo 1, expanded region, no target cap. [Crop trials](reference/result.json) use a highest-support 160×160 crop per field, three timings per version and seeds 20261228–20261230. Geometric mean speedup was 2.98×. Checks include 36 exhaustive cases, 10 invalid cases, shifts, permutations and mask degradation. Full-field controls cover masks and grid overflow.
- Each stage requires ≥1.10× per field and ≥1.50× geometric mean. The memory ceiling per field is the larger of 1.5× baseline and baseline + 1 MiB. Crops use tracemalloc. Full fields use process peaks. Exact outputs, input hashes and timings are recorded separately.

## Clean replay

A second download and patch application reproduced every compared plan signature. The geometric mean speedup was [2.98× on the small fields](reference/replay_result.json) and [2.73× on the full fields](reference/replay_result_full.json). Timing can vary with other host activity. The archived results use P01 as a short label for this benchmark.

## Attribution

The [upstream MIT license](https://github.com/ScrollPrize/villa/blob/9adb258d71716921549a73e20a0c6a15cc195cf9/LICENSE) is included in [LICENSE](LICENSE). Data credit goes to G. Angelotti et al., *Vesuvius Challenge – CT Scans of Herculaneum Papyri*, Vesuvius Challenge. [Dataset attribution and terms](https://scrollprize.org/data#licenses) specify [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/) unless an asset states otherwise. No scroll data are bundled.
