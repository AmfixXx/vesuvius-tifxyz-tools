"""Rebuild the pinned planner. Run the two frozen CPU benchmarks only on request."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen


ROOT = Path(__file__).resolve().parent
REV = "9adb258d71716921549a73e20a0c6a15cc195cf9"
MODULE = "vesuvius/src/vesuvius/ink_detection/inference/infer_full3d_tifxyz.py"
URL = f"https://raw.githubusercontent.com/ScrollPrize/villa/{REV}/{MODULE}"
BASE = "ca07d50c0f85639a2dccabc35fac8acb049ad49abb78080924795953ac6cbe37"
CANDIDATE = "f0625228f1e13b99434f5bf35d72f353d4be3f2a60d6f83ad1188719a649ae63"
PATCH = ROOT / "planner.patch"


def check(path, expected):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError(f"{path.name} SHA-256 mismatch: {digest}")
    return digest


def fetch(url, path, expected):
    with urlopen(url, timeout=90) as response, path.open("xb") as fp:
        shutil.copyfileobj(response, fp)
    check(path, expected)


def rebuild(work):
    base = work / "base.py"
    fetch(URL, base, BASE)
    print("Source", URL)
    print("Base SHA-256", BASE)
    print("Patch SHA-256", hashlib.sha256(PATCH.read_bytes()).hexdigest())
    print(subprocess.check_output(["git", "--version"], text=True).strip())
    with tempfile.TemporaryDirectory(dir=work) as folder:
        # Keep git apply independent of any repository enclosing this package.
        subprocess.run(["git", "init", "-q"], cwd=folder, check=True)
        target = Path(folder) / MODULE
        target.parent.mkdir(parents=True)
        shutil.copyfile(base, target)
        for args in (["--check"], []):
            command = ["git", "-c", "core.autocrlf=false", "apply", *args]
            subprocess.run([*command, str(PATCH)], cwd=folder, check=True)
            print(*command, PATCH.name, "OK")
        candidate = work / "candidate.py"
        shutil.copyfile(target, candidate)
    print("Candidate SHA-256", check(candidate, CANDIDATE))


def benchmark(work):
    for name in ("sources.json", "evaluate.py", "evaluate_full.py"):
        shutil.copyfile(ROOT / name, work / name)
    sources = json.loads((work / "sources.json").read_bytes())
    for s in sources:
        folder = work / "data" / s["field"]
        folder.mkdir(parents=True)
        for name, digest in s["hashes"].items():
            print("Fetching", s["field"], name, flush=True)
            fetch(s["mesh"] + name, folder / name, digest)
    for evaluator in ("evaluate.py", "evaluate_full.py"):
        status = subprocess.run([sys.executable, "-B", "-X", "utf8", evaluator], cwd=work)
        if status.returncode:
            raise SystemExit(status.returncode)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, help="new directory for inputs and benchmark results")
    args = parser.parse_args()
    for line in (ROOT / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        check(ROOT / name, digest)
    if args.run is None:
        with tempfile.TemporaryDirectory(dir=ROOT) as folder:
            rebuild(Path(folder))
    else:
        if sys.platform != "win32":
            parser.error("The full benchmark requires Windows peak_wset.")
        work = args.run.resolve()
        work.mkdir(parents=True, exist_ok=False)
        rebuild(work)
        benchmark(work)


if __name__ == "__main__":
    main()
