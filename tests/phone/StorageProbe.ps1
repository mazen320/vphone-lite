# Compare a single outstanding read on local Windows volumes.
# Each run creates a unique, delete-on-close 256 MiB data file per drive.
[CmdletBinding()]
param([Parameter(Mandatory)][string[]]$Directory)
$ErrorActionPreference = 'Stop'
if (-not ('LiteStorageProbe' -as [type])) {
Add-Type -TypeDefinition @'
using System;
using System.Diagnostics;
using System.ComponentModel;
using System.IO;
using System.Runtime.InteropServices;
using Microsoft.Win32.SafeHandles;

public static class LiteStorageProbe {
    [DllImport("kernel32", SetLastError=true, CharSet=CharSet.Unicode)]
    static extern SafeFileHandle CreateFile(string file, uint access, uint share, IntPtr sa,
        uint disposition, uint flags, IntPtr template);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool ReadFile(SafeFileHandle h, IntPtr data, int bytes, out int actual, IntPtr ov);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool WriteFile(SafeFileHandle h, IntPtr data, int bytes, out int actual, IntPtr ov);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool SetFilePointerEx(SafeFileHandle h, long offset, IntPtr pos, uint origin);
    [DllImport("kernel32", SetLastError=true)]
    static extern bool FlushFileBuffers(SafeFileHandle h);

    const int MiB=1024*1024, size=256, reads=4096;
    static void Seek(SafeFileHandle h, long offset) {
        if (!SetFilePointerEx(h,offset,IntPtr.Zero,0)) throw new Win32Exception();
    }
    static void Read(SafeFileHandle h, IntPtr data, int count) {
        int actual;
        if (!ReadFile(h,data,count,out actual,IntPtr.Zero)) throw new Win32Exception();
        if (actual!=count) throw new IOException("Short read");
    }
    public static double[] Run(string folder) {
        var file=Path.Combine(folder,"vphone-test-"+Guid.NewGuid().ToString("N")+".tmp");
        // CREATE_NEW, no sharing, FILE_FLAG_NO_BUFFERING | FILE_FLAG_DELETE_ON_CLOSE.
        using (var h=CreateFile(file,0xC0000000,0,IntPtr.Zero,1,0x24000000,IntPtr.Zero)) {
            if (h.IsInvalid) throw new Win32Exception();
            var raw=Marshal.AllocHGlobal(MiB+65535);
            try {
                var aligned=new IntPtr((raw.ToInt64()+65535)&~65535L);
                var block=new byte[MiB];
                var rng=new Random(2461);
                for (int i=0;i<size;i++) {
                    int actual;
                    rng.NextBytes(block);
                    Marshal.Copy(block,0,aligned,MiB);
                    if (!WriteFile(h,aligned,MiB,out actual,IntPtr.Zero)) throw new Win32Exception();
                    if (actual!=MiB) throw new IOException("Short write");
                }
                if (!FlushFileBuffers(h)) throw new Win32Exception();
                double[] seq=new double[3], times=new double[reads*3];
                for (int pass=0;pass<3;pass++) {
                    Seek(h,0);
                    var timer=Stopwatch.StartNew();
                    for(int i=0;i<size;i++) Read(h,aligned,MiB);
                    seq[pass]=size/timer.Elapsed.TotalSeconds;
                    for(int i=0;i<reads;i++) {
                        Seek(h,rng.Next(size*256)*4096L);
                        long t=Stopwatch.GetTimestamp();
                        Read(h,aligned,4096);
                        times[pass*reads+i]=1e6*(Stopwatch.GetTimestamp()-t)/Stopwatch.Frequency;
                    }
                }
                Array.Sort(seq);
                Array.Sort(times);
                return new double[] {seq[1],times[times.Length/2],times[(int)Math.Ceiling(times.Length*.95)-1]};
            } finally { Marshal.FreeHGlobal(raw); }
        }
    }
}
'@
}
foreach ($path in $Directory) {
    $item = Get-Item -LiteralPath $path
    if (-not ($item -is [System.IO.DirectoryInfo]) -or
        $item.FullName -notmatch '^[a-zA-Z]:\\' -or
        ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Use a regular local directory.' }
    $drive = [IO.DriveInfo]::new($item.Root.FullName)
    if ($drive.DriveType -ne 'Fixed' -or $drive.AvailableFreeSpace -lt 2GB) {
        throw 'Use a fixed drive with at least 2 GiB free.'
    }
    $r = [LiteStorageProbe]::Run($item.FullName)
    [pscustomobject]@{
        Drive=$drive.Name
        SequentialMiBps=[Math]::Round($r[0],1)
        Read4KMedianUs=[Math]::Round($r[1],1)
        Read4KP95Us=[Math]::Round($r[2],1)
    }
}
