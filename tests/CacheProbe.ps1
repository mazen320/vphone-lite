# Run only on a trusted, verified runtime. No guest, networking, Apple images or phone folder.
param([Parameter(Mandatory=$true)][string]$Runtime)
$ErrorActionPreference = 'Stop'
$exe = (Resolve-Path -LiteralPath (Join-Path $Runtime 'bin\qemu-system-aarch64.exe')).Path
function Measure-Cache([int]$MiB) {
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = $exe
    $info.WorkingDirectory = [IO.Path]::GetDirectoryName($exe)
    $info.Arguments = "-M none -cpu max -accel tcg,tb-size=$MiB -S -nodefaults -display none -nic none -qmp stdio"
    $info.CreateNoWindow = $true
    $info.UseShellExecute = $false
    $info.RedirectStandardInput = $true
    $info.RedirectStandardOutput = $true
    $info.RedirectStandardError = $true
    $child = [Diagnostics.Process]::Start($info)
    try {
        $errors = $child.StandardError.ReadToEndAsync()
        $hello = $child.StandardOutput.ReadLineAsync()
        if (-not $hello.Wait(20000)) { throw 'QMP greeting timed out' }
        if (-not $hello.Result -or $hello.Result -notmatch '"QMP"') {
            if ($child.WaitForExit(1000)) { throw "No QMP greeting. $($errors.Result)" }
            throw 'Invalid QMP greeting'
        }
        $child.StandardInput.WriteLine('{"execute":"qmp_capabilities"}')
        $reply = $child.StandardOutput.ReadLineAsync()
        if (-not $reply.Wait(10000) -or $reply.Result -notmatch '"return"') { throw 'QMP negotiation failed' }
        $child.Refresh()
        $private = [Math]::Round($child.PrivateMemorySize64/1MB,1)
        $resident = [Math]::Round($child.WorkingSet64/1MB,1)
        Write-Host "TCG cache $MiB MiB | process private bytes $private MiB | working set $resident MiB"
        $child.StandardInput.WriteLine('{"execute":"quit"}')
        if (-not $child.WaitForExit(8000) -or $child.ExitCode -ne 0) { throw 'QEMU did not close normally' }
    } finally {
        if (-not $child.HasExited) { $child.Kill(); $child.WaitForExit() }
        $child.Dispose()
    }
}
# Separate runs, one process at a time. Only compare commit, never infer frame rate.
Measure-Cache 2048
Measure-Cache 4096

