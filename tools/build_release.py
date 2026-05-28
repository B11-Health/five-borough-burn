#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:  # pragma: no cover
    tomllib = None


ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
STAGE = ROOT / ".release-stage"
INCLUDE = [
    "README.md",
    "pyproject.toml",
    "app.py",
    "main.py",
    "online_core.py",
    "online_tui.py",
    "roomd.py",
    "requirements.txt",
    "tools/build_release.py",
]


def project_version() -> str:
    if tomllib is None:
        return "0.1.0"
    payload = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return str(payload["project"]["version"])


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_source_tree(version: str) -> Path:
    folder = STAGE / f"five-borough-burn-{version}"
    if folder.exists():
        shutil.rmtree(folder)
    folder.mkdir(parents=True, exist_ok=True)
    for rel in INCLUDE:
        src = ROOT / rel
        dst = folder / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
    return folder


def build_archives(folder: Path, version: str) -> list[Path]:
    DIST.mkdir(parents=True, exist_ok=True)
    zip_path = DIST / f"five-borough-burn-{version}-source.zip"
    tar_path = DIST / f"five-borough-burn-{version}-source.tar.gz"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted(folder.rglob("*")):
            if path.is_file():
                bundle.write(path, path.relative_to(folder.parent))

    with tarfile.open(tar_path, "w:gz") as bundle:
        bundle.add(folder, arcname=folder.name)

    return [zip_path, tar_path]


def maybe_build_wheel() -> list[Path]:
    try:
        import build  # noqa: F401
    except ModuleNotFoundError:
        return []
    before = set(DIST.glob("*"))
    subprocess.run([sys.executable, "-m", "build", "--outdir", str(DIST), str(ROOT)], check=True)
    return sorted(set(DIST.glob("*")) - before)


def write_checksums(paths: list[Path]) -> Path:
    checksum_path = DIST / "SHA256SUMS.txt"
    lines = [f"{sha256(path)}  {path.name}" for path in sorted(paths)]
    checksum_path.write_text("\n".join(lines) + "\n")
    return checksum_path


def main() -> int:
    version = project_version()
    subprocess.run([sys.executable, str(ROOT / "main.py"), "--smoke"], check=True)
    folder = build_source_tree(version)
    built = build_archives(folder, version)
    built.extend(maybe_build_wheel())
    built.append(write_checksums(built))
    print("Built release artifacts:")
    for path in built:
        print(path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
