# Build the opt-in Windows x64 timing layer into the ignored build tree.
[CmdletBinding()]
param([string]$Headers = "$PSScriptRoot\..\..\.build\vk-headers")
$ErrorActionPreference = 'Stop'
$Headers = (Resolve-Path -LiteralPath $Headers).Path
if (!(Test-Path -LiteralPath "$Headers\include\vulkan\vk_layer.h")) {throw 'Point -Headers at a Vulkan-Headers checkout.'}
$out = [IO.Path]::GetFullPath("$PSScriptRoot\..\..\.build\frames")
$null = New-Item -ItemType Directory -Path $out -Force
if (!(Get-Command cl.exe -ErrorAction SilentlyContinue)) {
    $vswhere = Join-Path ([Environment]::GetFolderPath('ProgramFilesX86')) 'Microsoft Visual Studio\Installer\vswhere.exe'
    $vs = & $vswhere -latest -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if (!$vs) {throw 'Install the x64 MSVC tools or use a Visual Studio x64 developer shell.'}
    Import-Module "$vs\Common7\Tools\Microsoft.VisualStudio.DevShell.dll"
    Enter-VsDevShell -VsInstallPath $vs -SkipAutomaticLocation -DevCmdArguments '-arch=x64 -host_arch=x64' | Out-Null
}
Push-Location -LiteralPath $out
try {
    & cl.exe /nologo /std:c++17 /EHsc /W4 /wd4191 /WX /O2 /MT /LD "/I$Headers\include" "$PSScriptRoot\layer.cpp" /link /OUT:lite-frames.dll
    if ($LASTEXITCODE) {throw 'Unable to build the timing layer.'}
    Copy-Item -LiteralPath "$PSScriptRoot\layer.json" -Destination $out -Force
} finally {Pop-Location}
