#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#ifndef WIN32_LEAN_AND_MEAN
#define WIN32_LEAN_AND_MEAN
#endif

#include <windows.h>

#include <string>
#include <vector>

namespace {

std::wstring GetCurrentModulePath() {
    std::vector<wchar_t> buffer(32768, L'\0');
    DWORD len = GetModuleFileNameW(nullptr, buffer.data(), static_cast<DWORD>(buffer.size()));
    if (len == 0 || len >= buffer.size()) {
        return L"";
    }
    return std::wstring(buffer.data(), len);
}

std::wstring GetParentDir(const std::wstring& path) {
    const size_t pos = path.find_last_of(L"\\/");
    if (pos == std::wstring::npos) {
        return L".";
    }
    if (pos == 2 && path[1] == L':') {
        return path.substr(0, 3);
    }
    return path.substr(0, pos);
}

bool PathExists(const std::wstring& path) {
    return GetFileAttributesW(path.c_str()) != INVALID_FILE_ATTRIBUTES;
}

bool IsExistingFile(const std::wstring& path) {
    const DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && (attrs & FILE_ATTRIBUTE_DIRECTORY) == 0;
}

void EnsureDirectory(const std::wstring& path) {
    if (path.empty()) {
        return;
    }
    if (CreateDirectoryW(path.c_str(), nullptr) == 0) {
        const DWORD err = GetLastError();
        if (err != ERROR_ALREADY_EXISTS) {
            return;
        }
    }
}

std::wstring TrimLeadingWhitespace(const wchar_t* s) {
    if (!s) {
        return L"";
    }
    while (*s == L' ' || *s == L'\t' || *s == L'\r' || *s == L'\n') {
        ++s;
    }
    return std::wstring(s);
}

}  // namespace

int WINAPI wWinMain(HINSTANCE, HINSTANCE, LPWSTR lpCmdLine, int nCmdShow) {
    const std::wstring launcherPath = GetCurrentModulePath();
    if (launcherPath.empty()) {
        MessageBoxW(
            nullptr,
            L"无法定位启动器自身路径。",
            L"MTools 启动失败",
            MB_OK | MB_ICONERROR
        );
        return 1;
    }

    const std::wstring rootDir = GetParentDir(launcherPath);
    const std::wstring programDir = rootDir + L"\\Program";
    const std::wstring innerExe = programDir + L"\\MTools.exe";

    if (!IsExistingFile(innerExe)) {
        MessageBoxW(
            nullptr,
            L"未找到主程序文件：Program\\MTools.exe\n请确认程序目录完整。",
            L"MTools 启动失败",
            MB_OK | MB_ICONERROR
        );
        return 1;
    }

    // Scrub inherited Flet / embedded Python variables to avoid stale IPC ports or leaked paths.
    static constexpr const wchar_t* kScrubVars[] = {
        L"FLET_DART_BRIDGE_PORT",
        L"FLET_DART_BRIDGE_EXIT_PORT",
        L"FLET_ASSETS_DIR",
        L"FLET_APP_CONSOLE",
        L"FLET_APP_STORAGE_DATA",
        L"FLET_APP_STORAGE_CACHE",
        L"FLET_APP_STORAGE_TEMP",
        L"FLET_PLATFORM",
        L"SERIOUS_PYTHON_SITE_PACKAGES",
        L"PYTHONHOME",
        L"PYTHONPATH",
        L"PYTHONEXECUTABLE",
    };
    for (const wchar_t* varName : kScrubVars) {
        SetEnvironmentVariableW(varName, nullptr);
    }

    SetEnvironmentVariableW(L"MTOOLS_LAUNCHER_EXE", launcherPath.c_str());
    SetEnvironmentVariableW(L"MTOOLS_APP_ROOT", rootDir.c_str());

    const std::wstring portableFlag = rootDir + L"\\portable";
    std::wstring workDir = programDir;

    if (PathExists(portableFlag)) {
        const std::wstring dataDir = rootDir + L"\\Data";
        const std::wstring tempDir = dataDir + L"\\temp";
        const std::wstring cacheDir = dataDir + L"\\cache";
        const std::wstring logsDir = dataDir + L"\\logs";
        const std::wstring fletStorageDir = dataDir + L"\\flet_storage";
        const std::wstring outputDir = dataDir + L"\\output";
        const std::wstring consoleLog = logsDir + L"\\console.log";

        EnsureDirectory(dataDir);
        EnsureDirectory(tempDir);
        EnsureDirectory(cacheDir);
        EnsureDirectory(logsDir);
        EnsureDirectory(fletStorageDir);
        EnsureDirectory(outputDir);

        SetEnvironmentVariableW(L"MTOOLS_PORTABLE", L"1");
        SetEnvironmentVariableW(L"MTOOLS_PORTABLE_ROOT", rootDir.c_str());
        SetEnvironmentVariableW(L"MTOOLS_DATA_DIR", dataDir.c_str());
        SetEnvironmentVariableW(L"FLET_APP_STORAGE_DATA", fletStorageDir.c_str());
        SetEnvironmentVariableW(L"FLET_APP_STORAGE_CACHE", cacheDir.c_str());
        SetEnvironmentVariableW(L"FLET_APP_STORAGE_TEMP", tempDir.c_str());
        SetEnvironmentVariableW(L"FLET_APP_CONSOLE", consoleLog.c_str());
        SetEnvironmentVariableW(L"TEMP", tempDir.c_str());
        SetEnvironmentVariableW(L"TMP", tempDir.c_str());

        workDir = dataDir;
    } else {
        SetEnvironmentVariableW(L"MTOOLS_PORTABLE", nullptr);
        SetEnvironmentVariableW(L"MTOOLS_PORTABLE_ROOT", nullptr);
        SetEnvironmentVariableW(L"MTOOLS_DATA_DIR", nullptr);
    }

    // Never append synthetic flags: Flet v1.0.5 switches to Developer Mode when args is non-empty.
    const std::wstring extraArgs = TrimLeadingWhitespace(lpCmdLine);
    std::wstring cmdLine = L"\"" + innerExe + L"\"";
    if (!extraArgs.empty()) {
        cmdLine += L" ";
        cmdLine += extraArgs;
    }

    std::vector<wchar_t> cmdBuf(cmdLine.begin(), cmdLine.end());
    cmdBuf.push_back(L'\0');

    STARTUPINFOW si{};
    si.cb = sizeof(si);
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = static_cast<WORD>(nCmdShow);

    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(
            innerExe.c_str(),
            cmdBuf.data(),
            nullptr,
            nullptr,
            FALSE,
            CREATE_UNICODE_ENVIRONMENT,
            nullptr,
            workDir.c_str(),
            &si,
            &pi)) {
        const DWORD err = GetLastError();
        const std::wstring msg =
            L"启动 Program\\MTools.exe 失败，错误代码: " + std::to_wstring(err);
        MessageBoxW(nullptr, msg.c_str(), L"MTools 启动失败", MB_OK | MB_ICONERROR);
        return 1;
    }

    AllowSetForegroundWindow(pi.dwProcessId);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
