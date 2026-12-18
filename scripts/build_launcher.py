#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Compile the native Windows x64 GUI launcher (MTools.exe)."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
APP_CONFIG_FILE = PROJECT_ROOT / "src" / "constants" / "app_config.py"
LAUNCHER_CPP = PROJECT_ROOT / "launcher" / "mtools_launcher.cpp"
LAUNCHER_MANIFEST = PROJECT_ROOT / "launcher" / "mtools_launcher.manifest"
ICON_FILE = PROJECT_ROOT / "src" / "assets" / "icon.ico"


def _read_app_version() -> str:
    text = APP_CONFIG_FILE.read_text(encoding="utf-8")
    match = re.search(r'APP_VERSION[^"\']*["\']([^"\']+)["\']', text)
    return match.group(1) if match else "0.0.0"


def _to_four_part_version(version: str) -> tuple[int, int, int, int]:
    clean = re.split(r"[-+]", version.lstrip("vV"))[0]
    parts: list[int] = []
    for raw in clean.split("."):
        digits = re.match(r"^\d+", raw.strip())
        parts.append(int(digits.group(0)) if digits else 0)
    while len(parts) < 4:
        parts.append(0)
    return (parts[0], parts[1], parts[2], parts[3])


def _find_vs_installation() -> Path | None:
    pf86 = Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"))
    vswhere = pf86 / "Microsoft Visual Studio" / "Installer" / "vswhere.exe"
    if not vswhere.is_file():
        return None
    cp = subprocess.run(
        [
            str(vswhere),
            "-latest",
            "-products",
            "*",
            "-requires",
            "Microsoft.VisualStudio.Component.VC.Tools.x86.x64",
            "-property",
            "installationPath",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if cp.returncode != 0:
        return None
    out = cp.stdout.strip().splitlines()
    if not out:
        return None
    p = Path(out[0].strip())
    return p if p.is_dir() else None


def _get_msvc_env() -> dict[str, str] | None:
    if shutil.which("cl.exe") and shutil.which("rc.exe"):
        return os.environ.copy()

    vs_path = _find_vs_installation()
    if vs_path is None:
        return None

    vcvars64 = vs_path / "VC" / "Auxiliary" / "Build" / "vcvars64.bat"
    if not vcvars64.is_file():
        return None

    import tempfile

    fd, bat_str = tempfile.mkstemp(prefix="mtools_vcvars_", suffix=".bat")
    bat_path = Path(bat_str)
    try:
        os.close(fd)
        bat_path.write_text(
            f'@echo off\r\ncall "{vcvars64}" >nul 2>&1 || exit /b 1\r\nset\r\n',
            encoding="utf-8",
        )
        cp = subprocess.run(
            ["cmd.exe", "/d", "/c", str(bat_path)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if cp.returncode != 0:
            raise RuntimeError(
                f"vcvars64.bat failed (rc={cp.returncode}): {cp.stderr.strip() or cp.stdout.strip()}"
            )
    finally:
        bat_path.unlink(missing_ok=True)
    env: dict[str, str] = {}
    for line in cp.stdout.splitlines():
        if "=" not in line:
            continue
        k, v = line.split("=", 1)
        env[k] = v
    return env


def _write_rc_file(rc_path: Path, version_str: str, *, include_manifest: bool) -> None:
    v1, v2, v3, v4 = _to_four_part_version(version_str)
    comma_ver = f"{v1},{v2},{v3},{v4}"
    dot_ver = f"{v1}.{v2}.{v3}.{v4}"

    manifest_line = f'1 24 "{LAUNCHER_MANIFEST.as_posix()}"\n' if include_manifest else ""
    rc_content = f"""#include <windows.h>

1 ICON "icon.ico"
{manifest_line}
VS_VERSION_INFO VERSIONINFO
 FILEVERSION {comma_ver}
 PRODUCTVERSION {comma_ver}
 FILEFLAGSMASK 0x3fL
 FILEFLAGS 0x0L
 FILEOS 0x40004L
 FILETYPE 0x1L
 FILESUBTYPE 0x0L
BEGIN
    BLOCK "StringFileInfo"
    BEGIN
        BLOCK "080404b0"
        BEGIN
            VALUE "CompanyName", "MTools"
            VALUE "FileDescription", "MTools Launcher"
            VALUE "FileVersion", "{dot_ver}"
            VALUE "InternalName", "MTools"
            VALUE "OriginalFilename", "MTools.exe"
            VALUE "ProductName", "MTools"
            VALUE "ProductVersion", "{version_str}"
        END
    END
    BLOCK "VarFileInfo"
    BEGIN
        VALUE "Translation", 0x0804, 1200
    END
END
"""
    rc_path.write_text(rc_content, encoding="utf-8")


def verify_x64_gui_pe(exe_path: Path) -> None:
    """Verify the built executable is a valid x64 Windows GUI PE binary."""
    if not exe_path.is_file():
        raise RuntimeError(f"Launcher binary not found: {exe_path}")

    with exe_path.open("rb") as f:
        if f.read(2) != b"MZ":
            raise RuntimeError(f"Invalid MZ signature: {exe_path}")
        f.seek(0x3C)
        pe_offset = int.from_bytes(f.read(4), "little")
        f.seek(pe_offset)
        if f.read(4) != b"PE\x00\x00":
            raise RuntimeError(f"Invalid PE signature: {exe_path}")
        machine = int.from_bytes(f.read(2), "little")
        if machine != 0x8664:
            raise RuntimeError(f"Expected x64 PE (0x8664), got 0x{machine:04x}")
        # Skip rest of IMAGE_FILE_HEADER (18 bytes) to reach IMAGE_OPTIONAL_HEADER
        f.seek(pe_offset + 4 + 20)
        opt_magic = int.from_bytes(f.read(2), "little")
        if opt_magic != 0x20B:
            raise RuntimeError(f"Expected PE32+ optional header (0x20b), got 0x{opt_magic:04x}")
        # Subsystem field is at offset 68 inside PE32+ OptionalHeader
        f.seek(pe_offset + 4 + 20 + 68)
        subsystem = int.from_bytes(f.read(2), "little")
        if subsystem != 2:
            raise RuntimeError(f"Expected Windows GUI subsystem (2), got {subsystem}")


def build_launcher(out_exe: Path) -> Path:
    if not LAUNCHER_CPP.is_file():
        raise FileNotFoundError(f"Missing launcher source: {LAUNCHER_CPP}")
    if not LAUNCHER_MANIFEST.is_file():
        raise FileNotFoundError(f"Missing launcher manifest: {LAUNCHER_MANIFEST}")
    if not ICON_FILE.is_file():
        raise FileNotFoundError(f"Missing icon file: {ICON_FILE}")

    out_exe = out_exe.resolve()
    out_exe.parent.mkdir(parents=True, exist_ok=True)
    obj_dir = out_exe.parent / "_launcher_obj"
    if obj_dir.exists():
        shutil.rmtree(obj_dir)
    obj_dir.mkdir(parents=True, exist_ok=True)

    shutil.copy2(ICON_FILE, obj_dir / "icon.ico")
    version_str = _read_app_version()

    try:
        msvc_env = _get_msvc_env()
        if msvc_env is not None:
            msvc_path = next((v for k, v in msvc_env.items() if k.upper() == "PATH"), "")
            rc_exe = shutil.which("rc.exe", path=msvc_path)
            cl_exe = shutil.which("cl.exe", path=msvc_path)
            link_exe = shutil.which("link.exe", path=msvc_path)
            if not rc_exe or not cl_exe or not link_exe:
                raise RuntimeError(
                    f"MSVC tools incomplete in PATH (rc={rc_exe}, cl={cl_exe}, link={link_exe})"
                )

            rc_file = obj_dir / "launcher.rc"
            res_file = obj_dir / "launcher.res"
            obj_file = obj_dir / "mtools_launcher.obj"
            _write_rc_file(rc_file, version_str, include_manifest=False)

            subprocess.run(
                [rc_exe, "/nologo", "/fo", str(res_file), str(rc_file)],
                cwd=str(obj_dir),
                env=msvc_env,
                check=True,
            )
            subprocess.run(
                [
                    cl_exe,
                    "/nologo",
                    "/std:c++17",
                    "/O2",
                    "/MT",
                    "/EHsc",
                    "/DUNICODE",
                    "/D_UNICODE",
                    "/utf-8",
                    "/c",
                    f"/Fo{obj_file}",
                    str(LAUNCHER_CPP),
                ],
                cwd=str(obj_dir),
                env=msvc_env,
                check=True,
            )
            subprocess.run(
                [
                    link_exe,
                    "/nologo",
                    f"/OUT:{out_exe}",
                    "/SUBSYSTEM:WINDOWS",
                    "/MANIFEST:EMBED",
                    f"/MANIFESTINPUT:{LAUNCHER_MANIFEST}",
                    str(obj_file),
                    str(res_file),
                    "kernel32.lib",
                    "user32.lib",
                    "shell32.lib",
                ],
                cwd=str(obj_dir),
                env=msvc_env,
                check=True,
            )
        else:
            gxx = shutil.which("x86_64-w64-mingw32-g++") or shutil.which("g++")
            windres = shutil.which("x86_64-w64-mingw32-windres") or shutil.which("windres")
            if not gxx or not windres:
                raise RuntimeError("Neither MSVC (cl.exe/rc.exe) nor MinGW-w64 (g++/windres) was found.")

            rc_file = obj_dir / "launcher.rc"
            res_file = obj_dir / "launcher_res.o"
            _write_rc_file(rc_file, version_str, include_manifest=True)

            subprocess.run(
                [windres, "-i", str(rc_file), "-O", "coff", "-o", str(res_file)],
                cwd=str(obj_dir),
                check=True,
            )
            subprocess.run(
                [
                    gxx,
                    "-std=c++17",
                    "-O2",
                    "-municode",
                    "-mwindows",
                    "-DUNICODE",
                    "-D_UNICODE",
                    "-static",
                    "-static-libgcc",
                    "-static-libstdc++",
                    str(LAUNCHER_CPP),
                    str(res_file),
                    "-o",
                    str(out_exe),
                    "-luser32",
                    "-lshell32",
                ],
                cwd=str(obj_dir),
                check=True,
            )
    finally:
        shutil.rmtree(obj_dir, ignore_errors=True)

    verify_x64_gui_pe(out_exe)
    print(f"✅ Built Windows x64 GUI launcher: {out_exe} ({out_exe.stat().st_size} bytes)")
    return out_exe


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build native MTools Windows x64 launcher")
    parser.add_argument(
        "--out",
        type=Path,
        default=PROJECT_ROOT / "build" / "launcher" / "MTools.exe",
        help="Output launcher executable path",
    )
    args = parser.parse_args(argv)
    build_launcher(args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
