# Derived from atomsprout/vphone-windows v0.5.43 app/vphone-make.ps1.
# Copyright (c) 2026 Everett. See LICENSE.upstream.
# Lite changes: dedicated builder, pinned dependencies and runtime-only verified transfer.
[CmdletBinding()]
param(
    [Parameter(Mandatory=$true)][string]$Runtime,
    [Parameter(Mandatory=$true)][string]$Destination,
    [Parameter(Mandatory=$true)][string]$Log,
    [string]$Device = 'iPhone17,3',
    [string]$WslFolder,
    [switch]$Reinstall
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Compact.ps1')
$Distro = 'vphone-lite-make'
$Wsl = Join-Path $env:SystemRoot 'System32\wsl.exe'
$env:WSL_UTF8 = '1'
$QuietSeconds = 2700
$QuietPollMs = 30000
$lock = New-Object System.Threading.Mutex($false, 'Local\vphone-lite-maker')
$owned = $false
$locked = $false
$stage = $null
$canLog = $false
function Get-LiteRegistration {
    $key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Lxss'
    if (Test-Path -LiteralPath $key) {
        Get-ChildItem -LiteralPath $key | Get-ItemProperty |
            Where-Object { $_.DistributionName -eq $Distro } | Select-Object -First 1
    }
}
function Assert-LiteRegistration($Entry) {
    if (-not $Entry -or $Entry.Version -ne 2 -or -not $Entry.BasePath -or
        ($Entry.BasePath -replace '^\\\\\?\\','').TrimEnd('\') -ne $WslFolder) {
        throw "The registered $Distro is not in $WslFolder or is not WSL2. Select its original builder path."
    }
}
function Write-ProgressLine([string]$Text) {
    # While a step runs, WSL has the log open for appending. Add-Content then fails with "used by
    # another process" (it asks for a share mode the open file does not allow); a stream that shares
    # read and write does not, and WSL's own lines stay intact.
    $bytes = [Text.Encoding]::UTF8.GetBytes(($Text -replace '[\r\n]+', ' ') + "`r`n")
    $stream = New-Object IO.FileStream($Log, [IO.FileMode]::Append, [IO.FileAccess]::Write, [IO.FileShare]::ReadWrite)
    try { $stream.Write($bytes, 0, $bytes.Length) } finally { $stream.Dispose() }
}
function Quote-Bash([string]$Text) {
    return "'" + $Text.Replace("'", ("'" + [char]34 + "'" + [char]34 + "'")) + "'"
}
# A step in WSL can stop answering without ending: the guest of the SSH ramdisk can spin while the
# install waits for it (issue #28), and the log then stays as it is for hours with nothing to say
# why. Some steps are quiet for a long time on purpose (the restore writes nothing for about ten
# minutes at a time), so a step is never stopped for it. Instead, once the log has been silent for
# $QuietSeconds, the status line explains the delay.
function Wait-QuietNotes([Diagnostics.Process]$Process) {
    $silentStart = $null; $ownWrite = $null
    while (-not $Process.WaitForExit($QuietPollMs)) {
        try {
            $mtime = (Get-Item -LiteralPath $Log -ErrorAction Stop).LastWriteTime
            if (((Get-Date) - $mtime).TotalSeconds -lt $QuietSeconds) { continue }
            # Our own note is the last write while nothing else has been written since.
            if ($null -eq $silentStart -or $mtime -ne $ownWrite) { $silentStart = $mtime }
            $minutes = [int][math]::Floor(((Get-Date) - $silentStart).TotalMinutes)
            Write-ProgressLine "PROGRESS Quiet for $minutes minutes. Some restore steps take a long time. Cancel and retry if necessary."
            $ownWrite = (Get-Item -LiteralPath $Log).LastWriteTime
        } catch {}
    }
    $Process.WaitForExit()
}
function Invoke-Linux([string]$Command, [switch]$Live, [switch]$Root) {
    if ($Live) {
        $cleanup = ':'
        if ($Command.Contains('./setup/create-vm.sh --device')) {
            $cleanup = $script:toolPath + '; if [ -x "$VPL/tools/dfu-stop.sh" ] && [ -f "$HOME/vphone-setup-work/devices/VMNAME/Disk.img" ]; then "$VPL/tools/dfu-stop.sh" "$HOME/vphone-setup-work/devices/VMNAME"; fi'.Replace('VMNAME', $model.Name)
        }
        $body = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes(("set -e`n$Command").Replace("`r", '')))
        $Command = @'
set -e
exec >> "$lite_log" 2>&1
sudo() { command sudo -n "$@"; }
export -f sudo
setsid flock -n -o "$HOME/.vphone-windows-make.lock" bash -c 'echo BODY | base64 -d | bash -e' < /dev/null &
job=$!
(
    while kill -0 "$job" 2>/dev/null; do
        if [ -f "$lite_log.cancel" ]; then
            sudo -n kill -TERM -- "-$job" 2>/dev/null || true
            kill -TERM -- "-$job" 2>/dev/null || true
            sleep 3
            sudo -n kill -KILL -- "-$job" 2>/dev/null || true
            kill -KILL -- "-$job" 2>/dev/null || true
            CLEANUP
            exit
        fi
        sleep 1
    done
) &
watcher=$!
set +e
wait "$job"
result=$?
if [ ! -f "$lite_log.cancel" ]; then kill "$watcher" 2>/dev/null; fi
wait "$watcher" 2>/dev/null
exit "$result"
'@
        $Command = 'lite_log=' + (Quote-Bash $script:linuxLog) + [char]10 + $Command.Replace('BODY', $body).Replace('CLEANUP', $cleanup)
    }
    $encoded = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Command.Replace("`r", '')))
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $Wsl
    $info.Arguments = '-d ' + $Distro + $(if ($Root) { ' -u root ' } else { ' ' }) + '-- bash -lc "echo ' + $encoded + ' | base64 -d | bash"'
    $info.UseShellExecute = $false; $info.CreateNoWindow = $true
    $info.RedirectStandardOutput = $true; $info.RedirectStandardError = $true; $info.RedirectStandardInput = $true
    $info.StandardOutputEncoding = [Text.Encoding]::UTF8; $info.StandardErrorEncoding = [Text.Encoding]::UTF8
    $child = New-Object Diagnostics.Process; $child.StartInfo = $info
    try {
        [void]$child.Start(); $child.StandardInput.Close()
        $stdout = $child.StandardOutput.ReadToEndAsync(); $stderr = $child.StandardError.ReadToEndAsync()
        if ($Live) { Wait-QuietNotes $child } else { $child.WaitForExit() }
        $output = $stdout.Result; $errors = $stderr.Result
        if ($output) { Add-Content -LiteralPath $Log -Value $output -Encoding UTF8 }
        if ($errors) { Add-Content -LiteralPath $Log -Value $errors -Encoding UTF8 }
        if ($child.ExitCode -ne 0) {
            if (Test-Path -LiteralPath ($Log + '.cancel')) { throw 'Cancelled. Run again to resume.' }
            $reason = ($errors + $output).Trim()
            if (-not $reason) { $reason = 'See the preceding log output.' }
            throw "WSL step failed (exit $($child.ExitCode)): $reason"
        }
        return $output.Trim()
    } finally { $child.Dispose() }
}
function Invoke-MakeStep([int]$Number, [string]$Name, [string]$Command) {
    Write-ProgressLine "STEP $Number/6 $Name"
    $watch = [Diagnostics.Stopwatch]::StartNew()
    if (Test-Path -LiteralPath ($Log + '.cancel')) { throw 'Cancelled. Run again to resume.' }
    [void](Invoke-Linux $Command -Live)
    Write-ProgressLine ("PROGRESS Step $Number finished in {0:h\:mm\:ss}." -f $watch.Elapsed)
}
try {
    try { $locked = $lock.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) { throw 'Another phone is being made. Wait for it to stop.' }
    $Runtime = Resolve-LiteFolder $Runtime
    $Destination = Resolve-LiteFolder $Destination
    if (-not $WslFolder) { $WslFolder = Join-Path (Split-Path $Destination -Parent) 'vphone-lite-wsl' }
    $WslFolder = Resolve-LiteFolder $WslFolder
    $Log = [IO.Path]::GetFullPath($Log)
    if ($Log -notmatch '^[A-Za-z]:\\[^:]+\.log$' -or $Log -match '[\r\n]' -or
        ((Test-Path -LiteralPath $Log) -and ([IO.File]::GetAttributes($Log) -band [IO.FileAttributes]::ReparsePoint))) {
        throw 'Choose a local .log file without links.'
    }
    $logFolder = Resolve-LiteFolder ([IO.Path]::GetDirectoryName($Log))
    Assert-LiteSeparate $Destination $WslFolder
    foreach ($folder in @($Runtime, $Destination, $WslFolder)) { Assert-LiteSeparate $folder $Log }
    Assert-LiteSeparate $Runtime $Destination
    Assert-LiteSeparate $Runtime $WslFolder
    [void][IO.Directory]::CreateDirectory($logFolder)
    Set-Content -LiteralPath $Log -Encoding UTF8 -Value 'STEP 1/6 Check prerequisites'
    $canLog = $true
    if (Test-Path -LiteralPath ($Log + '.cancel')) { throw 'Cancelled. Clear the cancellation marker before retrying.' }
    Assert-LiteEmpty $Destination
    $pins = @{
        'vphone-devices.ps1' = 'CA0833DC6A74000A89BE013490815E0D897318CE5BB09DF045D7116704CBA537'
        'wsl-tools.txt' = 'E580933413E20989FB7F9D04CDB362591DB2B2FF41961489531292515F3D63A8'
    }
    foreach ($name in $pins.Keys) {
        $path = Join-Path $Runtime $name
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash -ne $pins[$name]) {
            throw "Unexpected $name. Restore the verified 0.5.50 runtime."
        }
    }
    . (Join-Path $Runtime 'vphone-devices.ps1')
    $model = $PhoneDevices | Where-Object { $_.Id -eq $Device }
    if (-not $model) { throw "Unknown device: $Device" }
    if (-not (Test-Path -LiteralPath $Wsl)) { throw 'WSL2 is missing. Install WSL2 and restart.' }
    $facts = Get-PcFacts $Destination
    if ($facts.MemoryGB -and $facts.MemoryGB -lt 16) { throw 'Creating a phone needs at least 16 GB of PC memory.' }
    Write-ProgressLine "PROGRESS Making $($model.Title) with $(Get-PhoneSystem $model). About $($model.Download) GB of firmware plus tools."
    Write-ProgressLine "PROGRESS $(Get-SystemDriveSpaceText $facts.SystemDrive $facts.SystemFreeGB)"
    $ownerFile = Join-Path $WslFolder '.vphone-lite-owner'
    $registration = Get-LiteRegistration
    $ready = $false
    if ($registration) {
        Assert-LiteRegistration $registration
        Assert-LiteBuilderDisk $WslFolder $registration.VhdFileName
        if (-not [IO.File]::Exists($ownerFile) -or [IO.File]::ReadAllText($ownerFile) -ne $registration.PSChildName) {
            throw "This $Distro was not created by vPhone Lite. It will not be used."
        }
        $owned = $true
        $ready = -not $Reinstall -and (Invoke-Linux ('if grep -qxs cfw /home/vphone/vphone-setup-work/devices/' + $model.Name + '/.create-state 2>/dev/null; then echo ready; fi') -Root) -eq 'ready'
    } else {
        Assert-LiteEmpty $WslFolder
    }
    $phoneRoot = [IO.Path]::GetPathRoot($Destination)
    $wslRoot = [IO.Path]::GetPathRoot($WslFolder)
    $destDrive = New-Object IO.DriveInfo($phoneRoot)
    if ($destDrive.DriveType -ne 'Fixed' -or (New-Object IO.DriveInfo($wslRoot)).DriveType -ne 'Fixed') {
        throw 'Choose fixed local drives for the phone and builder.'
    }
    # Test sparse storage with the same empty file the transfer will use.
    $candidate = Join-Path ([IO.Path]::GetDirectoryName($Destination)) ('.vpl-' + [guid]::NewGuid().ToString('N'))
    [void](New-Item -ItemType Directory -Path $candidate)
    $stage = $candidate
    $sparse = (New-LiteDisk (Join-Path $stage 'Disk.img')) -and $destDrive.DriveFormat -eq 'NTFS'
    $need = @{}
    $need[$phoneRoot] = if ($sparse) { 32GB } else { 70GB }
    if (-not $ready) {
        $buildSpace = 80GB
        if ($registration) {
            # Only this VM contributes to the resume allowance. The VHD may also
            # contain other models, old downloads and abandoned work.
            $usage = 'vm=/home/vphone/vphone-setup-work/devices/' + $model.Name + [char]10 + @'
if [ -f "$vm/.create-state" ] && [ -f "$vm/Disk.img" ] && [ ! -L "$vm" ]; then
    du -skx "$vm" 2>/dev/null | cut -f1
fi
'@
            $buildSpace = Get-LiteBuilderBudget (Invoke-Linux $usage -Root)
            Write-ProgressLine ("PROGRESS Allowing {0} GiB for remaining builder work." -f ($buildSpace / 1GB))
        }
        $need[$wslRoot] += $buildSpace
    }
    foreach ($root in $need.Keys) {
        $drive = New-Object IO.DriveInfo($root)
        if ($drive.AvailableFreeSpace -lt $need[$root]) { throw ("Drive {0} needs {1} GiB free to start. The actual disk is checked again before copying." -f $root, ($need[$root] / 1GB)) }
    }
    if (-not $registration) {
            Write-ProgressLine 'PROGRESS Installing the isolated Ubuntu build environment.'
            # Native invocation passes --location as one argument even when the path has spaces.
            # --version 2: on a PC whose WSL default is version 1 the environment would otherwise be WSL 1.
            try { [Console]::OutputEncoding = [Text.Encoding]::UTF8 } catch {}   # wsl.exe writes UTF-8 here
            $said = New-Object Collections.Generic.List[string]; $code = 1
            try {
                & $Wsl --install Ubuntu-26.04 --name $Distro --location $WslFolder --version 2 --no-launch | ForEach-Object {
                    $line = ($_ -replace "`0", '').Trim()
                    if ($line -and $line -notmatch '%') { $said.Add($line) }
                }
                $code = $LASTEXITCODE
            } catch { $said.Add($_.Exception.Message) }
            if ($said.Count) { Add-Content -LiteralPath $Log -Value $said -Encoding UTF8 }
        $registration = Get-LiteRegistration
        if ($code -ne 0 -or -not $registration) {
            throw "Ubuntu 26.04 could not be installed ($code). Check WSL2 and restart if Windows requires it. $($said -join ' ')"
        }
        Assert-LiteRegistration $registration
        $owner = [IO.File]::Open($ownerFile, [IO.FileMode]::CreateNew)
        try {
            $data = [Text.Encoding]::UTF8.GetBytes($registration.PSChildName)
            $owner.Write($data, 0, $data.Length)
        } finally { $owner.Dispose() }
        $owned = $true
    }
    if (-not $ready) {
        $memory = Invoke-Linux 'awk ''/^MemTotal:/ {printf "%d", $2 / 1048576 + 0.5}'' /proc/meminfo' -Root
        if ([int]$memory -lt 10) {
            throw "WSL has $memory GiB. The builder requires at least 10 GiB. Set the WSL memory limit to 12 GB in WSL Settings and restart WSL after saving your work. No settings have been changed."
        }
        [void](Invoke-Linux @'
set -e
missing=
for tool in git sudo awk setsid flock; do command -v "$tool" >/dev/null || missing=1; done
if [ -n "$missing" ]; then apt-get update; DEBIAN_FRONTEND=noninteractive apt-get install -y git sudo gawk util-linux; fi
id vphone >/dev/null 2>&1 || useradd -m -s /bin/bash vphone
usermod -s /bin/bash vphone
awk 'BEGIN {user=0; found=0} /^\[/ {user=($0 ~ /^\[user\]/); if(user) {found=1; print; print "default=vphone"; next}} user && /^[[:space:]]*default[[:space:]]*=/ {next} {print} END {if(!found) print "\n[user]\ndefault=vphone"}' /etc/wsl.conf 2>/dev/null > /etc/wsl.conf.vphone || printf '[user]\ndefault=vphone\n' > /etc/wsl.conf.vphone
mv /etc/wsl.conf.vphone /etc/wsl.conf
mkdir -p /etc/sudoers.d
printf 'vphone ALL=(ALL) NOPASSWD:ALL\n' > /etc/sudoers.d/vphone
chmod 440 /etc/sudoers.d/vphone
'@ -Root)
        & $Wsl --terminate $Distro | Out-Null
        if ($LASTEXITCODE -ne 0) { throw 'Could not restart the dedicated WSL builder.' }
    }
    try { $probe = Invoke-Linux @'
set -e
grep -qi 'microsoft.*WSL2' /proc/sys/kernel/osrelease || { echo 'The selected distro must use WSL2. Check wsl.exe -l -v and convert it with wsl --set-version DISTRO 2.' >&2; exit 1; }
. /etc/os-release
[ "$ID" = ubuntu ] && [ "$(printf '%s\n' 25.04 "$VERSION_ID" | sort -V | head -1)" = 25.04 ] || { echo 'The selected WSL distro must be Ubuntu 25.04 or later.' >&2; exit 1; }
[ "$(id -u)" != 0 ] || { echo 'Set a non-root default WSL user; setup.sh must run as your Linux user.' >&2; exit 1; }
missing=
for tool in git bash sudo df awk cp base64 setsid flock wslpath; do command -v "$tool" >/dev/null || missing="$missing $tool"; done
[ -z "$missing" ] || { echo "Missing WSL tools:$missing. Install them in Ubuntu first (git, sudo, coreutils, util-linux and gawk). setup.sh installs and builds the remaining tools." >&2; exit 1; }
echo 'Selected WSL2 distro is ready.'
'@ } catch { throw "No usable WSL2 distro ($Distro). $($_.Exception.Message)" }
    Write-ProgressLine "PROGRESS $probe"
    $script:linuxLog = Invoke-Linux ('wslpath -u ' + (Quote-Bash $Log))
    $script:toolPath = 'VPL="$HOME/vphone-wsl-tools"'
    $vmName = "VMNAME=$($model.Name)`n"
    Invoke-MakeStep 2 'Check the dedicated builder' 'sudo -n true'
    $prefix = $vmName + $script:toolPath + "`n" + @'
export VSETUP_SRC="$VPL" VSETUP_DEVICES="$HOME/vphone-setup-work/devices" VSETUP_CACHE="$HOME/.cache/vphone"
export VSETUP_ASSUME_YES=1 SUDO_ASKPASS=/bin/false
sudo() { command sudo -n "$@"; }
export -f sudo
'@
    if (-not $ready) {
        $metadata = ConvertFrom-StringData (Get-Content -LiteralPath (Join-Path $Runtime 'wsl-tools.txt') -Raw)
        $localTools = ''
        $getTools = 'url=' + (Quote-Bash $metadata.url) + "`nexpected=" + (Quote-Bash $metadata.sha256) + "`ncommit=" + (Quote-Bash $metadata.commit) + "`nlocal_tools=" + (Quote-Bash $localTools)
        Invoke-MakeStep 3 'Get the tools' ($prefix + "`n" + $getTools + @'

if [ -z "$local_tools" ] && [ -f "$VPL/PREBUILT" ] && grep -qFx -- "commit=$commit" "$VPL/PREBUILT"; then
    echo 'PROGRESS Reusing prebuilt tools.'; exit 0
fi
sudo apt-get update
sudo apt-get install -y zstd curl ca-certificates
mkdir -p "$VSETUP_CACHE"
archive="$local_tools"
if [ -z "$archive" ]; then
    archive="$VSETUP_CACHE/wsl-tools-$commit.tar.zst"
    # A whole file from an earlier run is not asked for again (the server would refuse to resume it).
    { [ -f "$archive" ] && echo "$expected  $archive" | sha256sum -c --status 2>/dev/null; } ||
        curl --fail -L -C - --retry 8 --retry-all-errors --connect-timeout 20 -o "$archive" "$url"
    actual=$(sha256sum "$archive" | cut -d ' ' -f1)
    if [ "$actual" != "$expected" ]; then rm -f "$archive"; echo 'Tools archive SHA256 mismatch; deleted it. Try again.'; exit 1; fi
fi
stage=$(mktemp -d "$HOME/.vphone-tools.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
tar --zstd -xf "$archive" -C "$stage"
new="$stage"
if [ ! -f "$new/setup/setup.sh" ] && [ -f "$stage/vphone-wsl-tools/setup/setup.sh" ]; then new="$stage/vphone-wsl-tools"; fi
[ -f "$new/PREBUILT" ] && [ -f "$new/setup/setup.sh" ] && [ -f "$new/setup/create-vm.sh" ] || { echo 'Invalid tools archive.'; exit 1; }
if [ -z "$local_tools" ]; then grep -qFx -- "commit=$commit" "$new/PREBUILT" || { echo 'Tools commit mismatch.'; exit 1; }; fi
rm -f "$new/.windows-setup-done" "$new/.local-tools-sha256"
old="$VPL.old-$$"
if [ -e "$VPL" ]; then mv "$VPL" "$old"; fi
if mv "$new" "$VPL"; then rm -rf -- "$old"; else [ ! -e "$old" ] || mv "$old" "$VPL"; exit 1; fi
'@)
    # The parts vphone-cli puts inside the phone (vphoned, the launchd hook, SystemHook and the
    # libraries beside them) come from vphone-cli 2.20.0's release package; the boot ROMs stay
    # 2.17.1's, which the tools archive and the emulator were checked with. 2.20.0's hooks give
    # tweak libraries signed with ldid the CS_ADHOC flag themselves, so a phone made with them needs
    # no Phone > Jailbreak > Fix tweak signatures. The package is downloaded once and its hash is
    # checked; the 2.17.1 parts are kept beside the new ones.
    $guestParts = @'
want=2.20.0
want_sha=ba906cc7c3cc2aa1527a3102e06ea8a9f5251b356f64230cba15dd33c8f7419f
rel="$HOME/vphone-setup-work/vphone-release"
res="$rel/app/VPhone.bundle/Contents/Resources"
[ -d "$res/guest-resources" ] || { echo "No vphone-cli release package under $rel; run this again."; exit 1; }
if [ -f "$res/guest-resources/.vphone-cli-$want" ]; then
    echo "PROGRESS The phone's vphone-cli parts are $want's."
else
    zip="$rel/VPhone-$want.zip"
    if [ ! -f "$zip" ] || [ "$(sha256sum "$zip" | cut -d' ' -f1)" != "$want_sha" ]; then
        echo "PROGRESS Downloading vphone-cli $want's release package (47 MB) for the parts inside the phone."
        rm -f "$zip.part"
        curl -fL --connect-timeout 20 --retry 8 --retry-all-errors -o "$zip.part" \
            "https://github.com/Lakr233/vphone-cli/releases/download/$want/VPhone-$want.zip" || { echo "Could not download vphone-cli $want's release package."; exit 1; }
        [ "$(sha256sum "$zip.part" | cut -d' ' -f1)" = "$want_sha" ] || { rm -f "$zip.part"; echo "vphone-cli $want's release package does not have the expected SHA-256; it was deleted."; exit 1; }
        mv "$zip.part" "$zip"
    fi
    stage=$(mktemp -d "$rel/.guest-$want.XXXXXXXX")
    unzip -q "$zip" 'VPhone.bundle/Contents/Resources/guest-resources/*' -d "$stage" || { rm -rf "$stage"; echo "Could not unpack $zip."; exit 1; }
    new="$stage/VPhone.bundle/Contents/Resources/guest-resources"
    for f in vphoned vphoned.plist launchdhook-vphone.dylib SystemHook-vphone.dylib; do
        [ -s "$new/$f" ] || { rm -rf "$stage"; echo "vphone-cli $want's package has no $f."; exit 1; }
    done
    touch "$new/.vphone-cli-$want"
    old="$res/guest-resources.before-$want"
    rm -rf "$old"
    mv "$res/guest-resources" "$old"
    mv "$new" "$res/guest-resources"
    rm -rf "$stage"
    echo "PROGRESS The phone's vphone-cli parts are now $want's (the earlier ones are in $old)."
fi
'@
    Invoke-MakeStep 4 'Install packages and prepare tools' ($prefix + @'

cd "$VPL"
if [ -f .windows-setup-done ] && [ "$(cat .windows-setup-done)" = "$(uname -r)" ]; then echo 'PROGRESS Tools already prepared for this kernel; skipping setup.'
else ./setup/setup.sh -y && uname -r > .windows-setup-done; fi
'@ + "`n" + $guestParts)
    # More guest CPUs than performance cores make iOS wait on locks whose holders are not running: a
    # start took over 15 minutes instead of 73 s (see vphone.ps1), and issue 28 is a creation that
    # hung on six performance cores with eight guest CPUs busy. So the phone is made with no more
    # CPUs than the PC has performance cores, nor than WSL has processors.
    $makeSmp = 8
    if ($env:VPHONE_SMP_CORES -ne '0') {
        try {
            Initialize-VPhoneCores; [void][VPhoneCores2]::Performance()
            $cores = [VPhoneCores2]::Cores
            if ($cores -gt 0 -and $cores -lt 8) { $makeSmp = [Math]::Max(2, $cores) }
        } catch {}
    }
    $make = "SMP=`$make_smp ./setup/create-vm.sh --device $($model.Id) --ios $($model.Ios) --scale $($model.Scale) --name $($model.Name) --no-first-boot -y"
    $again = "reinstall=$(if ($Reinstall) { 1 } else { 0 })`nmake_smp=$makeSmp`n" + @'
n=$(nproc 2>/dev/null || echo 8)
if [ "$make_smp" -gt "$n" ]; then make_smp=$n; fi
if [ "$make_smp" -lt 2 ]; then make_smp=2; fi
if [ "$make_smp" -lt 8 ]; then echo "PROGRESS The phone is made with $make_smp processors, not eight: no more than the performance cores of this PC, the processors of WSL, or the limit of eight."; fi
export SMP=$make_smp
'@ + "`n"
    Invoke-MakeStep 5 'Download firmware and make phone (a few hours)' ($prefix + "`n" + $again + @'
cd "$VPL"
vm="$VSETUP_DEVICES/$VMNAME"
state="$vm/.create-state"
# Changing the installed system (the cfw step) starts the phone's disk in a helper system. If that
# stopped part way, or the finished phone does not start, the disk is in an unknown state: install
# iOS again on a blank one, from the firmware that is already prepared, and change that.
if grep -qxs restore "$state" && { [ "$reinstall" = 1 ] || { ! grep -qxs cfw "$state" && [ -d "$vm/.runs-sshrd" ]; }; }; then
    echo 'PROGRESS Installing iOS again on a blank disk.'
    "$VPL/tools/dfu-stop.sh" "$vm" || true
    if ls "$vm"/*_Restore/BuildManifest.plist.full-restore >/dev/null 2>&1; then
        "$VPL/tools/restore-tree-mode.sh" "$VSETUP_DEVICES" "$VMNAME" full
    fi
    grep -vxE 'restore|cfw|booted' "$state" > "$state.new" || true
    mv "$state.new" "$state"
    rm -rf "$vm/.runs-sshrd"
elif [ "$reinstall" = 1 ]; then
    echo 'PROGRESS There is no installed phone to repeat; making it from where it stopped.'
fi
if grep -qxs cfw "$state" 2>/dev/null; then
    # Said with its date: someone who expects a new phone should know this one is older.
    echo "PROGRESS REUSED A phone of this model was made here on $(date -r "$state" '+%Y-%m-%d %H:%M'); it is copied, not made again."
else
    # The phone's RAM (8 GB) lives in /dev/shm, which WSL makes half its memory: on 10 to 16 GB
    # that is too small, and QEMU would stop.
    shm=$(df -Pk /dev/shm | awk 'NR==2 {print $2}')
    if [ "$shm" -lt 9437184 ]; then echo 'PROGRESS Enlarging /dev/shm to 9 GB for the phone being made.'; sudo mount -o remount,size=9G /dev/shm; fi
    # The phone's first start is left to Windows: WSL has only a software Vulkan driver, which
    # stopped it every time, and the Windows graphics driver is faster anyway.
    MAKECOMMAND
fi
'@.Replace('MAKECOMMAND', $make))
    } else {
        Write-ProgressLine 'PROGRESS Reusing the finished local build of this model. No further downloads are needed.'
    }
    # The cfw marker can predate a clean stop. Check both new and cached builds.
    $bootCheck = @'
cd "$VPL"
./setup/start-vm.sh --stop "$VMNAME"
nvram="$VSETUP_DEVICES/$VMNAME/nvram.bin"
grep -aq 'auto-boot=true' "$nvram" && ! grep -aq 'auto-boot=false' "$nvram" || { echo 'Automatic boot is off. Run New-Phone.ps1 with -Reinstall to rebuild the selected model in WSL. Existing Windows phones will not be replaced.'; exit 1; }
'@
    [void](Invoke-Linux ("set -e" + [char]10 + $prefix + [char]10 + $bootCheck))
    $path = Invoke-Linux ('wslpath -u ' + (Quote-Bash (Join-Path $PSScriptRoot 'copy_phone.py')))
    $dest = Invoke-Linux ('wslpath -u ' + (Quote-Bash $stage))
    $mode = if ($sparse) { 'sparse' } else { 'full' }
    $copy = 'python3 -I ' + (Quote-Bash $path) + ' "$VSETUP_DEVICES/$VMNAME" ' + (Quote-Bash $dest) + " $($model.Id) $($model.Ios) $mode"
    Invoke-MakeStep 6 'Copy and verify the runtime files' ($prefix + [char]10 + $copy)
    Write-ProgressLine 'PROGRESS Verifying all files and the complete 64 GiB logical disk on Windows.'
    Publish-LitePhone $stage $Destination $model.Id $model.Ios ($Log + '.cancel')
    Write-ProgressLine "DONE $Destination"
} catch {
    $reason = $_.Exception.Message
    if ($canLog) { try { Write-ProgressLine "FAILED $reason" } catch {} }
    [Console]::Error.WriteLine($reason)
    exit 1
} finally {
    if ($owned) {
        try {
            $current = Get-LiteRegistration
            if ($current -and $current.PSChildName -eq $registration.PSChildName) {
                & $Wsl --terminate $Distro 2>$null | Out-Null
            }
        } catch {}
    }
    try { Remove-LiteStage $stage } catch { Write-Warning "Check the temporary folder $stage manually." }
    if ($locked) { $lock.ReleaseMutex() }
    $lock.Dispose()
}
