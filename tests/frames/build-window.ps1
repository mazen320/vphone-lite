# Build the read-only QEMU window pacing helper with the installed Windows SDK.
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
$vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
$vs = & $vswhere -latest -products '*' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (!$vs) {throw 'Install the x64 MSVC tools and the Windows 10.0.26100.0 SDK.'}
$vcvars = Join-Path $vs 'VC\Auxiliary\Build\vcvars64.bat'
$out = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\.build\frames")
$null = New-Item -ItemType Directory -Path $out -Force
Push-Location -LiteralPath $out
try {
    $compile = 'cl.exe /nologo /std:c++20 /EHsc /O2 /W4 /WX /MT ..\..\tests\frames\window_capture.cpp /Fe:window-capture.exe /link user32.lib dwmapi.lib d3d11.lib windowsapp.lib'
    & $env:ComSpec /d /c ('call "{0}" 10.0.26100.0 >nul && {1}' -f $vcvars, $compile)
    if ($LASTEXITCODE) {throw 'Unable to build the window pacing helper.'}
} finally {Pop-Location}
