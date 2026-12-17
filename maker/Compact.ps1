# vPhone Lite staging helpers. Windows PowerShell 5.1, no installed modules needed.
$script:RequiredFiles = @('config.plist','ecid','nvram.bin','SEPStorage','OpenAVB.bin','OpenSEP.bin','gfx-res','gfx-res.3x','.create-state','Disk.img')
$script:AllowedFiles = $script:RequiredFiles + @('.opengles-pending','vphone-lite.json')
function Assert-LiteBuilderDisk([string]$Folder, [string]$FileName) {
    if ([string]::IsNullOrWhiteSpace($FileName)) { $FileName = 'ext4.vhdx' }
    if ($FileName -ne [IO.Path]::GetFileName($FileName) -or $FileName -notlike '*.vhdx') {
        throw 'The registered WSL disk name is unexpected. Inspect the builder registration before continuing.'
    }
    $disk = [IO.Path]::Combine($Folder, $FileName)
    if (-not [IO.File]::Exists($disk)) {
        throw "The WSL builder disk is missing or inaccessible at $disk. Reconnect its drive or restore the disk and retry. The registration and your Windows phones were left untouched."
    }
}
function Get-LiteBuilderBudget([string]$AllocatedKiB) {
    # Deduct only whole GiB of the selected model, retaining a 25 GiB restore margin.
    $count = 0L
    if (-not [long]::TryParse($AllocatedKiB, [ref]$count) -or $count -lt 0) { return 60GB }
    $credit = [Math]::Min(35.0, [Math]::Floor($count / 1MB))
    return [long]((60 - $credit) * 1GB)
}
function Resolve-LiteFolder([string]$Folder) {
    if ($Folder -notmatch '^[A-Za-z]:\\.+$' -or $Folder.Substring(2) -match '[:*?"<>\[\]|\x00-\x1f]' -or $Folder -match '[ .](\\|$)') {
        throw "Use a full path to a local folder below a drive root. Avoid special characters and trailing spaces or dots."
    }
    $full = [IO.Path]::GetFullPath($Folder).TrimEnd('\')
    $path = $full
    while ($path -and $path.Length -gt 3) {
        if ([IO.File]::Exists($path)) { throw "A folder was expected at $path." }
        if ([IO.Directory]::Exists($path) -and ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Choose a path without directory links or junctions. Found one at $path."
        }
        $path = [IO.Path]::GetDirectoryName($path)
    }
    if ($full.Length -lt 4) { throw 'Choose a folder below a drive root.' }
    return $full
}
function Assert-LiteSeparate([string]$First, [string]$Second) {
    if (($First+'\').StartsWith(($Second+'\'), [StringComparison]::OrdinalIgnoreCase) -or
        ($Second+'\').StartsWith(($First+'\'), [StringComparison]::OrdinalIgnoreCase)) {
        throw "Use separate locations for the builder, phone, runtime and log file."
    }
}
function Assert-LiteEmpty([string]$Path) {
    if ([IO.Directory]::Exists($Path) -and [IO.Directory]::GetFileSystemEntries($Path).Count) {
        throw "Folder is not empty. Use Open for an existing phone or choose an empty folder. No existing files will be replaced."
    }
}
function New-LiteDisk([string]$Disk) {
    [IO.File]::Open($Disk, [IO.FileMode]::CreateNew).Dispose()
    try {
        & "$env:SystemRoot\System32\fsutil.exe" sparse setflag $Disk 2>$null | Out-Null
        return ($LASTEXITCODE -eq 0 -and ([IO.File]::GetAttributes($Disk) -band [IO.FileAttributes]::SparseFile) -ne 0)
    } catch { return $false }
}
function Get-LiteDigest([string]$File, [string]$Cancel) {
    $reader = [IO.File]::Open($File, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::Read)
    $hash = New-Object Security.Cryptography.SHA256Cng
    try {
        $buffer = New-Object byte[] (4MB)
        $read = 0L
        while (($n = $reader.Read($buffer, 0, $buffer.Length)) -gt 0) {
            if ($read % 128MB -eq 0 -and [IO.File]::Exists($Cancel)) { throw 'Cancelled. Run again to resume.' }
            [void]$hash.TransformBlock($buffer, 0, $n, $null, 0)
            $read += $n
        }
        [void]$hash.TransformFinalBlock($buffer, 0, 0)
        return [BitConverter]::ToString($hash.Hash).Replace('-','')
    } finally { $hash.Dispose(); $reader.Dispose() }
}
function Publish-LitePhone([string]$Stage, [string]$Target, [string]$Device, [string]$Version, [string]$Cancel) {
    $entries = @(Get-ChildItem -LiteralPath $Stage -Force)
    foreach ($item in $entries) {
        if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $script:AllowedFiles -cnotcontains $item.Name) {
            throw "Unexpected staged phone file $($item.Name)."
        }
    }
    $manifest = Get-Content -LiteralPath (Join-Path $Stage 'vphone-lite.json') -Raw | ConvertFrom-Json
    if ($manifest.model -cne $Device -or $manifest.version -cne $Version) { throw "Phone manifest does not match the selected device." }
    $files = $script:RequiredFiles
    if ($entries.Name -ccontains '.opengles-pending') { $files += '.opengles-pending' }
    foreach ($name in $files) {
        $file = Join-Path $Stage $name
        if ($entries.Name -cnotcontains $name -or $manifest.initialSha256.$name -notmatch '^[0-9a-f]{64}$' -or
            (Get-LiteDigest $file $Cancel) -ne $manifest.initialSha256.$name) {
            throw "Copy verification failed for $name. The source is retained in WSL."
        }
    }
    if ([IO.File]::Exists($Cancel)) { throw 'Cancelled. Run again to resume.' }
    [void](Resolve-LiteFolder $Target)
    Assert-LiteEmpty $Target
    if (-not [IO.Directory]::Exists($Target)) {
        [IO.Directory]::Move($Stage, $Target)
    } else {
        # Never delete or replace a user-created folder. Publish Disk.img last.
        $order = @($files | Where-Object { $_ -ne 'Disk.img' }) + @('vphone-lite.json', 'Disk.img')
        foreach ($name in $order) {
            [IO.File]::Move((Join-Path $Stage $name), (Join-Path $Target $name))
        }
    }
}
function Remove-LiteStage([string]$Stage) {
    # Caller passes only the random sibling created by this invocation. No recursive deletion.
    if (-not $Stage -or -not [IO.Directory]::Exists($Stage)) { return }
    if ([IO.Path]::GetFileName($Stage) -notmatch '^\.vpl-[a-f0-9]{32}$') { throw 'Unexpected scratch folder name.' }
    [void](Resolve-LiteFolder $Stage)
    foreach ($name in $script:AllowedFiles) { [IO.File]::Delete([IO.Path]::Combine($Stage, $name)) }
    [IO.Directory]::Delete($Stage, $false)
}
