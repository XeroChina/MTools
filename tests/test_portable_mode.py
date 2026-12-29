# -*- coding: utf-8 -*-
"""Portable mode, layout assembly, template patching, and updater safety tests."""

from __future__ import annotations

import os
import struct
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _make_minimal_x64_gui_pe(path: Path) -> None:
    """Create a minimal PE32+ (x64, GUI subsystem=2) stub file for layout tests."""
    buf = bytearray(0x200)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, 0x80)
    buf[0x80:0x84] = b"PE\x00\x00"
    struct.pack_into("<H", buf, 0x84, 0x8664)  # IMAGE_FILE_MACHINE_AMD64
    struct.pack_into("<H", buf, 0x98, 0x020B)  # PE32+ magic
    struct.pack_into("<H", buf, 0x98 + 68, 2)  # IMAGE_SUBSYSTEM_WINDOWS_GUI
    path.write_bytes(bytes(buf))


def test_portable_detection_via_env_vars(tmp_path: Path, monkeypatch):
    from utils.portable import get_portable_data_dir, is_portable_mode, resolve_portable_root

    root = tmp_path / "PortableMTools"
    root.mkdir()

    monkeypatch.setenv("MTOOLS_PORTABLE", "1")
    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root))
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)

    assert is_portable_mode() is True
    assert resolve_portable_root() == root.resolve()
    data_dir = get_portable_data_dir()
    assert data_dir == (root / "Data").resolve()
    assert data_dir.is_dir()

    # Explicit MTOOLS_DATA_DIR overrides default <root>/Data
    custom_data = tmp_path / "CustomData"
    monkeypatch.setenv("MTOOLS_DATA_DIR", str(custom_data))
    assert get_portable_data_dir() == custom_data.resolve()
    assert custom_data.is_dir()

    # MTOOLS_PORTABLE=0 disables portable mode completely
    monkeypatch.setenv("MTOOLS_PORTABLE", "0")
    assert is_portable_mode() is False
    assert resolve_portable_root() is None
    assert get_portable_data_dir() is None


def test_portable_detection_disk_probe_with_and_without_flag(tmp_path: Path, monkeypatch):
    from utils.portable import get_portable_data_dir, is_portable_mode, resolve_portable_root

    root = tmp_path / "MToolsPortable"
    inner_exe = root / "Program" / "MTools.exe"
    inner_exe.parent.mkdir(parents=True)
    inner_exe.write_bytes(b"MZ")

    monkeypatch.delenv("MTOOLS_PORTABLE", raising=False)
    monkeypatch.delenv("MTOOLS_PORTABLE_ROOT", raising=False)
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)
    monkeypatch.setattr("utils.portable._is_packaged_runtime", lambda: True)
    monkeypatch.setattr("utils.portable._get_native_process_exe", lambda: inner_exe)

    # Without portable flag file -> non-portable mode
    assert is_portable_mode() is False
    assert resolve_portable_root() is None
    assert get_portable_data_dir() is None

    # With portable flag file in root -> portable mode activates & creates Data/
    (root / "portable").write_text("portable\n", encoding="utf-8")
    assert is_portable_mode() is True
    assert resolve_portable_root() == root.resolve()
    assert get_portable_data_dir() == (root / "Data").resolve()
    assert (root / "Data").is_dir()


def test_portable_config_and_credentials_survive_host_change_and_drive_move(tmp_path: Path, monkeypatch):
    from services.config_service import ConfigService
    from services.database_manager_service import DatabaseManagerService
    from services.remote_manager_service import RemoteManagerService

    root_old = tmp_path / "DriveE" / "MTools"
    data_old = root_old / "Data"
    (data_old / "output").mkdir(parents=True)
    font_file = data_old / "myfont.ttf"
    font_file.write_bytes(b"TTF")

    monkeypatch.setenv("MTOOLS_PORTABLE", "1")
    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root_old))
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)
    monkeypatch.setattr("services.config_service.getpass.getuser", lambda: "UserA")
    monkeypatch.setattr("services.config_service.platform.node", lambda: "MachineA")

    cfg = ConfigService()
    assert cfg.config_file == data_old.resolve() / "config.dat"
    assert (data_old / ".portable_key").is_file()
    assert not (data_old / ".vault_key").exists()
    cfg.set_config_value("theme_mode", "dark")
    cfg.set_config_value("custom_font_file", str(font_file))

    remote_svc = RemoteManagerService(cfg)
    assert remote_svc.store_path.parent == data_old.resolve()
    remote_svc.save_host({"name": "prod", "host": "10.0.0.1", "port": 22, "username": "root", "password": "secret"})

    db_svc = DatabaseManagerService(cfg)
    assert db_svc.store_path.parent == data_old.resolve()
    db_svc.upsert_connection({"name": "mydb", "engine": "sqlite", "file_path": str(data_old / "test.db")})

    # Simulate moving portable folder to another drive & another PC/username
    root_new = tmp_path / "DriveF" / "MTools"
    root_new.parent.mkdir(parents=True, exist_ok=True)
    root_old.rename(root_new)
    data_new = root_new / "Data"

    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root_new))
    monkeypatch.setattr("services.config_service.getpass.getuser", lambda: "UserB")
    monkeypatch.setattr("services.config_service.platform.node", lambda: "MachineB")

    cfg2 = ConfigService()
    assert cfg2.get_config_value("theme_mode") == "dark"
    assert cfg2.get_data_dir() == data_new.resolve()
    assert (data_new / ".portable_key").is_file()
    assert not (data_new / ".vault_key").exists()
    assert cfg2.get_config_value("data_dir") == str(data_new.resolve())
    assert cfg2.get_config_value("use_custom_dir") is False
    assert Path(cfg2.get_config_value("custom_font_file")).resolve() == (data_new / "myfont.ttf").resolve()

    remote_svc2 = RemoteManagerService(cfg2)
    hosts = remote_svc2.list_hosts()
    assert len(hosts) == 1 and hosts[0]["password"] == "secret"

    db_svc2 = DatabaseManagerService(cfg2)
    conns = db_svc2.list_connections()
    assert len(conns) == 1 and conns[0]["name"] == "mydb"


def test_portable_logs_crash_log_and_executable_resolution(tmp_path: Path, monkeypatch):
    from utils.logger import Logger
    from utils.platform_utils import get_real_executable_path

    root = tmp_path / "MToolsRoot"
    launcher_exe = root / "MTools.exe"
    program_exe = root / "Program" / "MTools.exe"
    program_exe.parent.mkdir(parents=True)
    launcher_exe.write_bytes(b"MZ-launcher")
    program_exe.write_bytes(b"MZ-program")

    monkeypatch.setenv("MTOOLS_PORTABLE", "1")
    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root))
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)

    assert Logger.get_log_dir() == (root / "Data" / "logs").resolve()

    if os.name == "nt":
        monkeypatch.setenv("MTOOLS_LAUNCHER_EXE", str(launcher_exe))
        assert get_real_executable_path() == launcher_exe

        monkeypatch.delenv("MTOOLS_LAUNCHER_EXE", raising=False)
        import ctypes
        from types import SimpleNamespace

        def fake_mod_filename(_mod, buf, _size):
            buf.value = str(program_exe)
            return len(str(program_exe))

        fake_kernel = SimpleNamespace(GetModuleFileNameW=fake_mod_filename)
        with patch.object(ctypes, "windll", SimpleNamespace(kernel32=fake_kernel), create=True):
            assert get_real_executable_path() == launcher_exe


def test_auto_updater_preserves_data_dir_and_picks_root_launcher(tmp_path: Path):
    from services.auto_updater import AutoUpdater

    extract_root = tmp_path / "update_tmp"
    extracted = extract_root / "extracted"
    (extracted / "Program").mkdir(parents=True)
    (extracted / "Data").mkdir(parents=True)
    root_exe = extracted / "MTools.exe"
    inner_exe = extracted / "Program" / "MTools.exe"
    root_exe.write_bytes(b"MZ-root")
    inner_exe.write_bytes(b"MZ-inner")

    assert AutoUpdater._find_main_exe(extracted, "MTools.exe") == root_exe

    target_dir = tmp_path / "PortableInstall"
    ps1 = AutoUpdater._build_windows_ps1_script(
        old_pid=1234,
        actual_source=extracted,
        extract_root=extract_root,
        target_dir=target_dir,
        exe_name="MTools.exe",
    )
    assert "$_.Name -ine 'Data'" in ps1
    assert "'MTOOLS_PORTABLE'" in ps1
    assert "'MTOOLS_DATA_DIR'" in ps1

    bat = AutoUpdater._build_windows_bat_fallback_script(
        old_pid=1234,
        actual_source=extracted,
        extract_root=extract_root,
        target_dir=target_dir,
        exe_name="MTools.exe",
    )
    assert 'if /I not "%%~nxD"=="Data"' in bat
    assert 'set "MTOOLS_DATA_DIR="' in bat


def test_assemble_portable_windows_layout(tmp_path: Path):
    from scripts.assemble_portable_windows import assemble_portable_windows

    build_dir = tmp_path / "build" / "windows"
    (build_dir / "data" / "flutter_assets" / "app").mkdir(parents=True)
    (build_dir / "MTools.exe").write_bytes(b"MZ-inner")
    (build_dir / "flutter_windows.dll").write_bytes(b"DLL")
    (build_dir / "data" / "flutter_assets" / "app" / "main.pyc").write_bytes(b"PYC")

    launcher_exe = tmp_path / "build" / "launcher" / "MTools.exe"
    launcher_exe.parent.mkdir(parents=True)
    _make_minimal_x64_gui_pe(launcher_exe)

    out_dir = tmp_path / "build" / "portable_windows"
    assemble_portable_windows(build_dir=build_dir, launcher_exe=launcher_exe, out_dir=out_dir)

    assert {p.name for p in out_dir.iterdir()} == {
        "MTools.exe",
        "portable",
        "compress_portable.bat",
        "Data",
        "Program",
    }
    assert (out_dir / "MTools.exe").read_bytes() == launcher_exe.read_bytes()
    assert (out_dir / "portable").is_file()
    assert (out_dir / "compress_portable.bat").is_file()
    assert (out_dir / "compress_portable.bat").read_bytes() == (
        PROJECT_ROOT / "scripts" / "compress_portable.bat"
    ).read_bytes()
    assert (out_dir / "Data").is_dir()
    assert (out_dir / "Program" / "MTools.exe").read_bytes() == b"MZ-inner"
    assert (out_dir / "Program" / "flutter_windows.dll").is_file()
    assert (out_dir / "Program" / "data" / "flutter_assets" / "app" / "main.pyc").is_file()


def test_portable_config_uses_portable_key_without_dpapi_vault_key(tmp_path: Path, monkeypatch):
    """便携模式必须走 Data/.portable_key，不生成绑定本机账户的 DPAPI .vault_key，且跨机可解密。"""
    import hashlib

    from services.config_service import ConfigService

    root = tmp_path / "PortableKeyHost"
    data_dir = root / "Data"
    data_dir.mkdir(parents=True)

    monkeypatch.setenv("MTOOLS_PORTABLE", "1")
    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root))
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)
    monkeypatch.setattr("services.config_service.getpass.getuser", lambda: "UserA")
    monkeypatch.setattr("services.config_service.platform.node", lambda: "MachineA")

    # 便携模式不得触碰 OS 钥匙串或 Windows DPAPI
    def _fail_dpapi(*_args, **_kwargs):
        raise AssertionError("portable mode must not call DPAPI")

    monkeypatch.setattr(ConfigService, "_dpapi_protect", staticmethod(_fail_dpapi))
    monkeypatch.setattr(ConfigService, "_dpapi_unprotect", staticmethod(_fail_dpapi))
    monkeypatch.setattr(ConfigService, "_keychain_get", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(ConfigService, "_keychain_set", staticmethod(lambda *a, **k: False))

    cfg = ConfigService()
    portable_key = data_dir.resolve() / ".portable_key"
    assert portable_key.is_file()
    assert not (data_dir / ".vault_key").exists()
    seed = portable_key.read_text(encoding="utf-8").strip()
    assert len(seed) == 64
    expected_key = hashlib.sha256(f"MTools:portable:{seed}".encode("utf-8")).hexdigest()
    assert cfg._secret_key == expected_key
    cfg.set_config_value("theme_mode", "dark")
    cfg.set_config_value("proxy_url", "http://127.0.0.1:7890")

    # 更换主机名与用户名后重新加载仍可解密 config.dat 与凭据
    monkeypatch.setattr("services.config_service.getpass.getuser", lambda: "AnotherUser")
    monkeypatch.setattr("services.config_service.platform.node", lambda: "AnotherMachine")
    cfg2 = ConfigService()
    assert cfg2._secret_key == expected_key
    assert not (data_dir / ".vault_key").exists()
    assert cfg2.get_config_value("theme_mode") == "dark"
    assert cfg2.get_config_value("proxy_url") == "http://127.0.0.1:7890"


def test_update_service_allows_fork_github_urls():
    from constants import GITHUB_OWNER, GITHUB_REPO
    from services.update_service import is_allowed_github_url

    assert is_allowed_github_url(
        f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases/download/v0.2.37/MTools_Windows_amd64.zip"
    )
    assert is_allowed_github_url(
        f"https://api.github.com/repos/{GITHUB_OWNER}/{GITHUB_REPO}/releases/latest"
    )
    assert is_allowed_github_url("https://github.com/XeroChina/MTools/releases")
    assert is_allowed_github_url("https://api.github.com/repos/XeroChina/MTools/releases/latest")
    # 其他仓库或非 HTTPS 地址必须被拒绝
    assert not is_allowed_github_url("https://github.com/HG-ha/MTools/releases")
    assert not is_allowed_github_url("https://api.github.com/repos/HG-ha/MTools/releases/latest")
    assert not is_allowed_github_url("http://github.com/XeroChina/MTools/releases")


def test_portable_ftp_default_share_dir(tmp_path: Path, monkeypatch):
    from services.ftp_tftp_service import default_ftp_share_dir

    root = tmp_path / "FtpPortable"
    monkeypatch.setenv("MTOOLS_PORTABLE", "1")
    monkeypatch.setenv("MTOOLS_PORTABLE_ROOT", str(root))
    monkeypatch.delenv("MTOOLS_DATA_DIR", raising=False)

    assert default_ftp_share_dir() == (root / "Data").resolve() / "MTools_Share"

    monkeypatch.setenv("MTOOLS_PORTABLE", "0")
    assert default_ftp_share_dir() == Path.home() / "MTools_Share"


def test_patch_flet_build_template_storage(tmp_path: Path):
    import flet_build

    tpl_zip = tmp_path / "flet-build-template.zip"
    sample_main_dart = (
        "Future prepareApp() async {\n"
        "  if (false) {\n"
        "  } else {\n"
        "    appDir = await nrt.getAppDir();\n"
        "    assetsDir = path.join(appDir, \"assets\");\n"
        "    WidgetsFlutterBinding.ensureInitialized();\n"
        + flet_build._OLD_TEMPLATE_STORAGE_BLOCK
        + "\n"
        "    environmentVariables.putIfAbsent(\"FLET_PLATFORM\", () => \"windows\");\n"
        "  }\n"
        "}\n"
    )
    with zipfile.ZipFile(tpl_zip, "w") as zf:
        zf.writestr("mtools/lib/main.dart", sample_main_dart)
        zf.writestr("mtools/pubspec.yaml", "name: mtools\n")

    assert flet_build._patch_flet_build_template_storage(tpl_zip) is True
    # Calling a second time is idempotent
    assert flet_build._patch_flet_build_template_storage(tpl_zip) is False

    with zipfile.ZipFile(tpl_zip, "r") as zf:
        patched = zf.read("mtools/lib/main.dart").decode("utf-8")
        assert "MTOOLS_DATA_DIR" in patched
        assert 'File(path.join(rootCandidate.path, "portable")).exists()' in patched
        assert 'path.join(portableDataRoot, "flet_storage")' in patched
        assert 'path.join(portableDataRoot, "logs", "console.log")' in patched
        assert zf.read("mtools/pubspec.yaml").decode("utf-8") == "name: mtools\n"
