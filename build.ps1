# Windows PowerShell 5.1 and the .NET Framework compiler shipped with Windows.
[CmdletBinding()]
param([switch]$Test, [switch]$Preview, [string]$Installer, [switch]$SkipRust, [string]$NativeEngine)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
$csc = Join-Path $framework 'csc.exe'
$refs = @('/nologo','/target:exe','/platform:x64','/optimize+','/warnaserror+','/codepage:65001','/r:System.Management.dll','/r:System.Xaml.dll','/r:System.Windows.Forms.dll','/r:System.Drawing.dll')
foreach ($lib in 'PresentationCore','PresentationFramework','WindowsBase') { $refs += "/r:$framework\WPF\$lib.dll" }
$src = @(Get-ChildItem -LiteralPath ui -File -Filter '*.cs' | ForEach-Object { $_.FullName })
function Assert-Success([string]$Step) { if ($LASTEXITCODE -ne 0) { throw "$Step failed ($LASTEXITCODE)" } }
$work = Join-Path $PSScriptRoot '.build'
$dist = Join-Path $PSScriptRoot 'dist'
$release = Join-Path $work ('pack-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $work,$dist,$release,"$release\maker" -Force | Out-Null
& $csc @refs /out:.build\Icon.exe tests\Icon.cs
Assert-Success 'Icon compilation'
& .\.build\Icon.exe
Assert-Success 'Icon'
$flags = @('/resource:ui\Shell.xaml,Shell.xaml','/win32manifest:ui\app.manifest','/win32icon:.build\Lite.ico')
if ($NativeEngine) {
    $exe = (Resolve-Path -LiteralPath $NativeEngine).Path
    if ((Get-Item -LiteralPath $exe).Name -ne 'qemu-system-aarch64.exe') { throw 'Expected a trusted native QEMU build.' }
    $content = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($exe))
    foreach ($key in 'VPHONE_LITE_SPLIT_CC','VPHONE_LITE_TLB_INDEX','VPHONE_LITE_DISPATCH','VPHONE_CREATION_CACHE','TB record stride') {
        if (-not $content.Contains($key)) { throw "Native build is missing $key" }
    }
    $content = $null
    New-Item -ItemType Directory -Path "$release\native" | Out-Null
    Copy-Item -LiteralPath $exe -Destination "$release\native\qemu-system-aarch64.exe"
    $nativeHash = (Get-FileHash -LiteralPath "$release\native\qemu-system-aarch64.exe").Hash.ToLowerInvariant()
    $nativeHash | Set-Content -LiteralPath .build\native.sha256 -Encoding Ascii
    $flags += '/resource:.build\native.sha256,LiteNative.sha256'
}
& $csc @refs @flags /target:winexe "/out:$release\VPhoneLite.exe" @src
Assert-Success 'UI build'
if (-not $SkipRust) {
    $saved = $env:CARGO_ENCODED_RUSTFLAGS
    try {
        # Clean Windows installs may not have the Visual C++ redistributable.
        $env:CARGO_ENCODED_RUSTFLAGS = "--remap-path-prefix=$env:USERPROFILE=/local" + [char]31 + "-Ctarget-feature=+crt-static"
        cargo build --locked --release --manifest-path engine/Cargo.toml
        Assert-Success 'Rust build'
    } finally { $env:CARGO_ENCODED_RUSTFLAGS = $saved }
}
Copy-Item -LiteralPath engine\target\release\lite-engine.exe -Destination $release
if ([Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes("$release\lite-engine.exe")) -match 'VCRUNTIME[0-9_]+\.dll') {
    throw 'The engine needs a separate Visual C++ runtime. Rebuild it with static CRT linkage.'
}
foreach ($file in 'New-Phone.ps1','Compact.ps1','copy_phone.py','LICENSE.upstream') {
    Copy-Item -LiteralPath "maker\$file" -Destination "$release\maker"
}
foreach ($file in 'LICENSE','START-HERE.txt','engine\THIRD_PARTY.txt') {
    Copy-Item -LiteralPath $file -Destination $release
}
if ($Preview -or $Test) {
    & $csc @refs @flags /main:Lite.Smoke /out:.build\Smoke.exe @src tests\Smoke.cs
    Assert-Success 'Smoke test build'
    $sample=''
    if ($Installer) { $sample=(Resolve-Path -LiteralPath $Installer).Path }
    if ($sample) { & .\.build\Smoke.exe $release $sample } else { & .\.build\Smoke.exe $release }
    Assert-Success 'Smoke tests'
}
if ($Test) {
    & $csc @refs /out:.build\VulkanTest.exe ui\VulkanProbe.cs tests\VulkanTest.cs
    Assert-Success 'Vulkan test build'
    & .\.build\VulkanTest.exe
    Assert-Success 'Vulkan isolation'
    & $csc @refs /out:.build\ChecksTest.exe ui\Checks.cs tests\ChecksTest.cs
    Assert-Success 'Checks test build'
    & .\.build\ChecksTest.exe
    Assert-Success 'Platform checks'
    python -B maker/test_copy_phone.py -v
    Assert-Success 'Maker'
    cargo test --locked --manifest-path engine/Cargo.toml
    Assert-Success 'Engine'
}
$name=if($NativeEngine){'vphone-lite-native-x64.zip'}else{'vphone-lite-windows-x64.zip'}
$zip=Join-Path $dist $name
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($release,"$release.zip")
Copy-Item -LiteralPath "$release.zip" -Destination $zip -Force
(Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() + '  ' + $name | Set-Content -Encoding Ascii -LiteralPath "$zip.sha256"
Write-Host "Built $zip"
Write-Host "Unpacked build $release"
