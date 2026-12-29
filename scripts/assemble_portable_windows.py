#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble the Windows 64-bit portable MTools directory layout."""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

PORTABLE_FLAG_TEXT = (
    "MTools portable mode flag.\n"
    "Keep this file to store all configuration, logs, caches, models, and user data in ./Data.\n"
    "Delete this file to fall back to the system user directory.\n"
)
COMPRESS_SCRIPT_NAME = "compress_portable.bat"
COMPRESS_SCRIPT_SOURCE = Path(__file__).resolve().parent / COMPRESS_SCRIPT_NAME


def _verify_x64_gui_pe(exe_path: Path) -> None:
    if not exe_path.is_file():
        raise RuntimeError(f"Missing executable: {exe_path}")
    with exe_path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise RuntimeError(f"Invalid MZ header in {exe_path}")
        f.seek(0x3C)
        pe_offset = int.from_bytes(f.read(4), "little")
        f.seek(pe_offset)
        if f.read(4) != b"PE\x00\x00":
            raise RuntimeError(f"Invalid PE header in {exe_path}")
        machine = int.from_bytes(f.read(2), "little")
        if machine != 0x8664:
            raise RuntimeError(f"Expected x64 PE (0x8664) for {exe_path}, got 0x{machine:04x}")
        f.seek(pe_offset + 4 + 20)
        opt_magic = int.from_bytes(f.read(2), "little")
        if opt_magic != 0x20B:
            raise RuntimeError(f"Expected PE32+ optional header in {exe_path}, got 0x{opt_magic:04x}")
        f.seek(pe_offset + 4 + 20 + 68)
        subsystem = int.from_bytes(f.read(2), "little")
        if subsystem != 2:
            raise RuntimeError(f"Expected Windows GUI subsystem (2) for {exe_path}, got {subsystem}")


def assemble_portable_windows(
    *,
    build_dir: Path,
    launcher_exe: Path,
    out_dir: Path,
    verify_pe: bool = True,
) -> Path:
    build_dir = build_dir.resolve()
    launcher_exe = launcher_exe.resolve()
    out_dir = out_dir.resolve()

    if not build_dir.is_dir():
        raise FileNotFoundError(f"Windows build directory does not exist: {build_dir}")
    if not (build_dir / "MTools.exe").is_file():
        raise FileNotFoundError(f"Inner MTools.exe missing in {build_dir}")
    if not (build_dir / "flutter_windows.dll").is_file():
        raise FileNotFoundError(f"flutter_windows.dll missing in {build_dir}")
    if not launcher_exe.is_file():
        raise FileNotFoundError(f"Launcher executable does not exist: {launcher_exe}")

    if verify_pe:
        _verify_x64_gui_pe(launcher_exe)

    if out_dir.exists():
        shutil.rmtree(out_dir)

    out_dir.mkdir(parents=True, exist_ok=True)
    program_dir = out_dir / "Program"
    data_dir = out_dir / "Data"

    shutil.copytree(build_dir, program_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(launcher_exe, out_dir / "MTools.exe")
    (out_dir / "portable").write_text(PORTABLE_FLAG_TEXT, encoding="utf-8")
    if not COMPRESS_SCRIPT_SOURCE.is_file():
        raise FileNotFoundError(f"Missing portable compress script: {COMPRESS_SCRIPT_SOURCE}")
    shutil.copy2(COMPRESS_SCRIPT_SOURCE, out_dir / COMPRESS_SCRIPT_NAME)

    # Strict layout verification
    if not (out_dir / "MTools.exe").is_file():
        raise RuntimeError("Root launcher MTools.exe missing after assembly")
    if verify_pe:
        _verify_x64_gui_pe(out_dir / "MTools.exe")
    if not (out_dir / "portable").is_file():
        raise RuntimeError("Root portable flag file missing after assembly")
    if not (out_dir / "Data").is_dir():
        raise RuntimeError("Root Data/ directory missing after assembly")
    if not (out_dir / COMPRESS_SCRIPT_NAME).is_file():
        raise RuntimeError(f"Root {COMPRESS_SCRIPT_NAME} missing after assembly")
    if not (program_dir / "MTools.exe").is_file():
        raise RuntimeError("Program/MTools.exe missing after assembly")
    if not (program_dir / "flutter_windows.dll").is_file():
        raise RuntimeError("Program/flutter_windows.dll missing after assembly")

    top_entries = {p.name for p in out_dir.iterdir()}
    expected = {"MTools.exe", "portable", "compress_portable.bat", "Data", "Program"}
    if top_entries != expected:
        raise RuntimeError(f"Unexpected root entries {sorted(top_entries)} != {sorted(expected)}")

    print(f"✅ Assembled Windows 64-bit portable layout at: {out_dir}")
    return out_dir


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assemble MTools Windows 64-bit portable directory")
    parser.add_argument("--build-dir", type=Path, required=True, help="Flet Windows build output (build/windows)")
    parser.add_argument("--launcher", type=Path, required=True, help="Compiled root launcher MTools.exe")
    parser.add_argument("--out-dir", type=Path, required=True, help="Target portable root directory")
    args = parser.parse_args(argv)
    assemble_portable_windows(
        build_dir=args.build_dir,
        launcher_exe=args.launcher,
        out_dir=args.out_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
