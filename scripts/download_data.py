"""Download large data assets from Google Drive into ./data/.

Run with: `uv run scripts/download_data.py`

Each asset is a (google_drive_file_id, filename) pair. If the filename
ends in `.zip`, the archive is extracted next to itself: a zip with a
single top-level file produces just that file in `data/`; otherwise
contents go into `data/<stem>/`. Existing outputs are left alone, so
re-running is cheap.
"""

from __future__ import annotations

import pathlib
import shutil
import sys
import zipfile

import gdown

ASSETS: list[tuple[str, str]] = [
    ("18rWfF7MobqxTc8NQzZOoMzZxuxiTUHAv", "unreal.fold.zip"),
]


def fetch(data_dir: pathlib.Path, file_id: str, filename: str) -> pathlib.Path:
    target = data_dir / filename
    if target.exists():
        print(f"[skip] {target.name} already downloaded")
        return target
    print(f"[download] {target.name}")
    gdown.download(id=file_id, output=str(target), quiet=False)
    return target


def extract_zip(archive: pathlib.Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        files = [n for n in zf.namelist() if not n.endswith("/")]

        if len(files) == 1 and "/" not in files[0] and "\\" not in files[0]:
            target = archive.parent / files[0]
            if target.is_file():
                print(f"[skip] {target.name} already extracted")
                return
            print(f"[extract] {archive.name} -> {target.name}")
            with zf.open(files[0]) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            return

        extract_dir = archive.with_suffix("")
        if extract_dir.is_dir():
            print(f"[skip] {extract_dir.name}/ already extracted")
            return
        print(f"[extract] {archive.name} -> {extract_dir.name}/")
        zf.extractall(extract_dir)


def main() -> int:
    project_root = pathlib.Path(__file__).resolve().parent.parent
    data_dir = project_root / "data"
    data_dir.mkdir(exist_ok=True)

    for file_id, filename in ASSETS:
        archive = fetch(data_dir, file_id, filename)
        if archive.suffix.lower() == ".zip":
            extract_zip(archive)

    return 0


if __name__ == "__main__":
    sys.exit(main())
