@echo off
setlocal
chcp 65001 >nul

set "ROOT_DIR=%~dp0"
set "TARGET_DIR=%ROOT_DIR%Program"

if not exist "%TARGET_DIR%\" goto :no_program

if /i "%~1"=="/u" goto :undo
if /i "%~1"=="--undo" goto :undo

echo 正在使用 Windows NTFS LZX 透明压缩优化 Program 目录，请稍候...
echo 目标目录: "%TARGET_DIR%"
echo.
compact /c /s:"%TARGET_DIR%" /i /exe:lzx
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%EXIT_CODE%"=="0" goto :failed
echo 压缩完成！如需还原未压缩状态，可在命令行执行: "%~nx0" /u
pause
exit /b 0

:undo
echo 正在还原 Program 目录为未压缩状态，请稍候...
echo 目标目录: "%TARGET_DIR%"
echo.
compact /u /s:"%TARGET_DIR%" /i
set "EXIT_CODE=%ERRORLEVEL%"
echo.
if not "%EXIT_CODE%"=="0" goto :failed
echo 还原完成！
pause
exit /b 0

:no_program
echo [错误] 未找到 Program 目录: "%TARGET_DIR%"
echo 请将本脚本放到 MTools 便携版根目录（与 MTools.exe 和 Program 文件夹同级）后再运行。
echo.
pause
exit /b 1

:failed
echo [错误] compact 执行失败，退出码: %EXIT_CODE%
pause
exit /b %EXIT_CODE%
