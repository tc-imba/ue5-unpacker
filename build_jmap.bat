@echo off
setlocal
rem Build from a local checkout, defaulting to the sibling jmap-patch directory.
set "JMAP=%~1"
if not defined JMAP set "JMAP=%~dp0..\jmap-patch"
if not exist "%JMAP%\jmap_dumper\Cargo.toml" (
    echo Usage: build_jmap.bat path-to-jmap-checkout
    exit /b 1
)
if not defined VSCMD_VER (
    echo Run this from an x64 Developer Command Prompt for Visual Studio.
    exit /b 1
)
cargo install --path "%JMAP%\jmap_dumper" --root "%~dp0vendor\jmap" --force --locked
exit /b %ERRORLEVEL%
