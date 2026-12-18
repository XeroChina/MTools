# -*- coding: utf-8 -*-
"""Portable mode detection and path resolution utilities.

This module intentionally avoids importing ``services`` or ``flet`` at import
time so it can be loaded safely during early bootstrap in ``utils.patch`` and
``main.py`` without circular dependencies.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional


def _get_native_process_exe() -> Optional[Path]:
    """Return the current process executable path via OS APIs when available."""
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            kernel32 = ctypes.windll.kernel32
            get_module_filename = kernel32.GetModuleFileNameW
            get_module_filename.argtypes = [wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
            get_module_filename.restype = wintypes.DWORD

            buf = ctypes.create_unicode_buffer(32768)
            length = get_module_filename(None, buf, len(buf))
            if length > 0 and buf.value:
                p = Path(buf.value)
                if p.exists():
                    return p
        except Exception:
            pass

    if sys.executable:
        try:
            return Path(sys.executable)
        except Exception:
            return None
    return None


def _is_packaged_runtime() -> bool:
    """Return True when running inside a packaged executable/bundle."""
    if getattr(sys, "frozen", False):
        return True
    if os.environ.get("FLET_ASSETS_DIR") or os.environ.get("FLET_APP_CONSOLE"):
        return True
    if os.environ.get("SERIOUS_PYTHON_SITE_PACKAGES"):
        return True
    if sys.argv and sys.argv[0]:
        try:
            if Path(sys.argv[0]).suffix.lower() == ".exe":
                return True
        except Exception:
            pass
    if sys.platform == "darwin" and ".app/" in str(Path(sys.executable).resolve()):
        return True
    return False


def resolve_portable_root() -> Optional[Path]:
    """Resolve the portable installation root directory, or None if disabled/inactive."""
    flag_env = os.environ.get("MTOOLS_PORTABLE", "").strip()
    if flag_env == "0":
        return None

    if flag_env == "1":
        root_env = os.environ.get("MTOOLS_PORTABLE_ROOT", "").strip()
        if root_env:
            return Path(root_env).resolve()
        data_env = os.environ.get("MTOOLS_DATA_DIR", "").strip()
        if data_env:
            return Path(data_env).resolve().parent

    if _is_packaged_runtime():
        proc_exe = _get_native_process_exe()
        if proc_exe is not None:
            try:
                exe_dir = proc_exe.resolve().parent
            except Exception:
                exe_dir = proc_exe.parent
            if exe_dir.name.lower() == "program" and (exe_dir.parent / "portable").exists():
                return exe_dir.parent
            if (exe_dir / "portable").exists():
                return exe_dir

    return None


def is_portable_mode() -> bool:
    """Return True if MTools is currently running in portable mode."""
    return resolve_portable_root() is not None


def get_portable_data_dir(create: bool = True) -> Optional[Path]:
    """Return the ``Data`` directory in portable mode, or None otherwise."""
    flag_env = os.environ.get("MTOOLS_PORTABLE", "").strip()
    if flag_env == "0":
        return None

    if flag_env == "1":
        data_env = os.environ.get("MTOOLS_DATA_DIR", "").strip()
        if data_env:
            data_dir = Path(data_env).resolve()
            if create:
                data_dir.mkdir(parents=True, exist_ok=True)
            return data_dir

    root = resolve_portable_root()
    if root is None:
        return None

    data_dir = (root / "Data").resolve()
    if create:
        data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def get_app_install_root() -> Optional[Path]:
    """Return the installation root directory for packaged runs, or None in dev mode."""
    app_root_env = os.environ.get("MTOOLS_APP_ROOT", "").strip()
    if app_root_env:
        p = Path(app_root_env).resolve()
        if p.is_dir():
            return p

    portable_root = resolve_portable_root()
    if portable_root is not None:
        return portable_root

    if _is_packaged_runtime():
        proc_exe = _get_native_process_exe()
        if proc_exe is not None:
            try:
                exe_dir = proc_exe.resolve().parent
            except Exception:
                exe_dir = proc_exe.parent
            if exe_dir.name.lower() == "program" and (exe_dir.parent / proc_exe.name).is_file():
                return exe_dir.parent
            return exe_dir

    return None
