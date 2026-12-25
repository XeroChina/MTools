#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Safely prune strictly non-runtime files from the packaged Windows bundle."""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

# Top-level pywin32 directories/files that are IDE/demo/help utilities unused at runtime.
_PYWIN32_PRUNE_DIRS = ("pythonwin", "isapi", "adodbapi")
_PRUNE_NESTED_DIRS = {
    "selftest",
    "demos",
    "demo",
    "benchmarks",
    "examples",
    "docs",
    "doc",
    "tests",
    "__pycache__",
}
_SKIP_TEST_PRUNE_ROOTS = ("flet", "pydantic")
_PRUNE_EXTENSIONS = {
    ".pyi",
    ".h",
    ".hpp",
    ".c",
    ".cpp",
    ".pxd",
    ".pyx",
    ".lib",
    ".a",
    ".pdb",
    ".exp",
    ".def",
    ".chm",
}


def _dir_size(root: Path) -> int:
    total = 0
    for dirpath, _, filenames in os.walk(root):
        for name in filenames:
            fp = Path(dirpath) / name
            try:
                if not fp.is_symlink():
                    total += fp.stat().st_size
            except OSError:
                pass
    return total


def _remove_path(path: Path) -> tuple[int, int]:
    """Remove file or directory, returning (removed_files_count, freed_bytes)."""
    if path.is_dir() and not path.is_symlink():
        count = 0
        size = 0
        for dirpath, _, filenames in os.walk(path):
            for name in filenames:
                fp = Path(dirpath) / name
                try:
                    if not fp.is_symlink():
                        size += fp.stat().st_size
                        count += 1
                except OSError:
                    pass
        shutil.rmtree(path, ignore_errors=True)
        return count, size
    try:
        size = path.stat().st_size if not path.is_symlink() else 0
        path.unlink(missing_ok=True)
        return (1, size) if not path.exists() else (0, 0)
    except OSError:
        return 0, 0


def prune_site_packages(sp_dir: Path) -> tuple[int, int]:
    removed_files = 0
    freed_bytes = 0

    for rel in _PYWIN32_PRUNE_DIRS:
        candidate = sp_dir / rel
        if candidate.is_dir():
            c, b = _remove_path(candidate)
            removed_files += c
            freed_bytes += b

    for dirpath, dirnames, filenames in os.walk(sp_dir, topdown=True):
        cur = Path(dirpath)
        rel_parts = cur.relative_to(sp_dir).parts
        top_pkg = rel_parts[0].lower() if rel_parts else ""
        skip_test_prune = any(top_pkg.startswith(prefix) for prefix in _SKIP_TEST_PRUNE_ROOTS)

        kept_dirs: list[str] = []
        for d in dirnames:
            dl = d.lower()
            should_prune = False
            if dl == "__pycache__":
                should_prune = True
            elif dl in _PRUNE_NESTED_DIRS:
                if dl == "tests" and skip_test_prune:
                    should_prune = False
                elif dl in ("doc", "docs", "examples", "benchmarks", "demos", "demo", "selftest", "tests"):
                    should_prune = True
            if should_prune:
                c, b = _remove_path(cur / d)
                removed_files += c
                freed_bytes += b
            else:
                kept_dirs.append(d)
        dirnames[:] = kept_dirs

        for fn in filenames:
            fp = cur / fn
            if fp.suffix.lower() in _PRUNE_EXTENSIONS:
                c, b = _remove_path(fp)
                removed_files += c
                freed_bytes += b

    return removed_files, freed_bytes


def prune_windows_bundle(build_dir: Path) -> dict[str, int]:
    build_dir = build_dir.resolve()
    if not build_dir.is_dir():
        raise FileNotFoundError(f"Windows build directory does not exist: {build_dir}")

    before = _dir_size(build_dir)
    sp_dirs = sorted(p for p in build_dir.rglob("site-packages") if p.is_dir())
    if not sp_dirs:
        print(f"No site-packages found under {build_dir}, skip pruning.")
        return {"before": before, "after": before, "saved": 0, "files": 0}

    total_files = 0
    total_saved = 0
    for sp in sp_dirs:
        files, saved = prune_site_packages(sp)
        total_files += files
        total_saved += saved
        print(f"[prune] {sp.relative_to(build_dir)}: removed {files} files ({saved / (1024 * 1024):.2f} MB)")

    after = _dir_size(build_dir)
    print(
        f"[prune] Bundle size: {before / (1024 * 1024):.2f} MB -> {after / (1024 * 1024):.2f} MB "
        f"(saved {(before - after) / (1024 * 1024):.2f} MB)"
    )
    return {"before": before, "after": after, "saved": before - after, "files": total_files}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prune non-runtime files from Windows build bundle")
    parser.add_argument("--build-dir", type=Path, required=True, help="Flet Windows build dir (build/windows)")
    args = parser.parse_args(argv)
    prune_windows_bundle(args.build_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
