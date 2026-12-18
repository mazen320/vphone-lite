using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Management;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Xml;
using Microsoft.Win32;

namespace Lite
{
    public sealed class PcInfo
    {
        public string Cpu = "Unknown processor", Gpu = "Unknown graphics adapter", Wsl = "WSL unavailable";
        public bool WslReady, Sparse;
        public int RamGiB = -1, AvailableMiB = -1, CommitFreeMiB = -1, FreeGiB = -1, Cores = -1;
        public int WslMemoryMiB = -1, CacheMiB = 2048;
        internal int OriginalCacheMiB = 2048;
        public long LargeCacheMask;
        public int InheritedGuestLimit, LocalGuestLimit;
    }

    internal enum MemoryChoice { Automatic, EightGiB, Original, FourGiB }

    internal sealed class MemoryPlan
    {
        readonly MemoryChoice choice;
        internal readonly bool SmallPhone;
        internal readonly int CacheMiB;

        MemoryPlan(MemoryChoice choice, bool small, int cache)
        {
            this.choice = choice;
            SmallPhone = small;
            CacheMiB = small ? 2048 : cache;
        }

        internal static MemoryPlan Select(PcInfo pc, MemoryChoice choice)
        {
            switch (choice) {
                case MemoryChoice.Automatic:
                    // Keep 8 GiB whenever it fits. On 16 GB systems the
                    // upstream code cache is already at its 2 GiB floor.
                    bool small = pc.RamGiB > 0 && pc.RamGiB <= 16 &&
                        pc.AvailableMiB >= 0 && pc.CommitFreeMiB >= 0 && Checks.MemoryTight(pc);
                    return new MemoryPlan(choice, small, pc.CacheMiB);
                case MemoryChoice.EightGiB: return new MemoryPlan(choice, false, 2048);
                case MemoryChoice.Original: return new MemoryPlan(choice, false, 0);
                case MemoryChoice.FourGiB: return new MemoryPlan(choice, true, 2048);
                default: throw new ArgumentOutOfRangeException("choice");
            }
        }

        internal MemoryPlan Recheck(PcInfo pc)
        {
            if (choice != MemoryChoice.Automatic) return this;
            var current = Select(pc, choice);
            // Do not increase either allocation after review, even on a long download.
            return new MemoryPlan(choice, SmallPhone || current.SmallPhone, Math.Min(CacheMiB, current.CacheMiB));
        }

        internal bool PauseForMemory(PcInfo pc, bool launchAnyway, bool rechecking=false)
        {
            if (choice != MemoryChoice.Automatic || launchAnyway) return false;
            // After a low-memory pause, require fresh readings for both limits.
            if (rechecking && (pc.AvailableMiB < 0 || pc.CommitFreeMiB < 0)) return true;
            return Checks.BelowBudget(pc, Checks.ProfileEstimateMiB(pc, CacheMiB, SmallPhone));
        }
    }

    // Advisory preflight. Inspect on a worker thread. Nothing here boots a distro or edits settings.
    public static class Checks
    {
        [StructLayout(LayoutKind.Sequential)]
        struct Memory
        {
            public uint Length, Load;
            public ulong Total, Available, CommitLimit, CommitFree, Virtual, FreeVirtual, Extended;
        }
        [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref Memory m);
        [DllImport("kernel32.dll")] static extern bool GetLogicalProcessorInformationEx(int relation, IntPtr data, ref int bytes);
        [DllImport("kernel32.dll")] static extern ushort GetActiveProcessorGroupCount();
        [DllImport("kernel32.dll")] static extern IntPtr GetCurrentProcess();
        [DllImport("kernel32.dll")] static extern bool IsWow64Process2(IntPtr process, out ushort emulation, out ushort native);
        [DllImport("kernel32.dll")] static extern bool GetProcessAffinityMask(IntPtr process, out UIntPtr allowed, out UIntPtr system);
        [DllImport("kernel32.dll")] static extern bool GetProcessDefaultCpuSets(IntPtr process, IntPtr ids, uint capacity, out uint count);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern bool GetVolumePathName(string path, StringBuilder volume, int length);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern bool GetVolumeInformation(string root, IntPtr name, int size, IntPtr serial,
            IntPtr component, out uint flags, IntPtr format, int length);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern bool GetDiskFreeSpaceEx(string path, out ulong free, IntPtr total, IntPtr volumeFree);
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
        static extern uint GetCompressedFileSize(string path, out uint high);

        // Estimate 8 or 4 GiB for the guest, 2 GiB for other work and up to
        // 75% of the translation cache for its separate block records.
        const int MinimumCacheMiB = 2048;
        static int LaunchEstimateMiB(int cacheMiB, bool smallPhone=false) {
            return (smallPhone ? 4096 : 8192) + 2048 + cacheMiB * 7 / 4;
        }

        internal static bool MemoryTight(PcInfo pc,bool smallPhone=false)
        {
            return BelowBudget(pc, LaunchEstimateMiB(MinimumCacheMiB,smallPhone));
        }

        internal static bool BelowBudget(PcInfo pc, int estimate)
        {
            return (pc.AvailableMiB >= 0 && pc.AvailableMiB < estimate)
                || (pc.CommitFreeMiB >= 0 && pc.CommitFreeMiB < estimate);
        }

        internal static int ProfileEstimateMiB(PcInfo pc, int cacheMiB, bool smallPhone)
        {
            if (smallPhone) cacheMiB = MinimumCacheMiB;
            else if (cacheMiB == 0) cacheMiB = pc.OriginalCacheMiB;
            return LaunchEstimateMiB(cacheMiB,smallPhone);
        }

        internal static string MemoryAdvice(PcInfo pc, int cacheMiB, bool smallPhone)
        {
            int estimate = ProfileEstimateMiB(pc,cacheMiB,smallPhone);
            bool ram = pc.AvailableMiB >= 0 && pc.AvailableMiB < estimate;
            bool commit = pc.CommitFreeMiB >= 0 && pc.CommitFreeMiB < estimate;
            if (!ram && !commit) return null;

            string limit = ram && commit ? "Low RAM and commit headroom. " :
                ram ? "Low available RAM. " : "Low Windows commit headroom. ";
            // A single known limit can justify a warning. Check both before
            // recommending a profile, keeping the full guest whenever it fits.
            if (!smallPhone && pc.AvailableMiB >= 0 && pc.CommitFreeMiB >= 0) {
                if (!MemoryTight(pc)) return limit + "Try the 8 GiB phone with a 2 GiB cache.";
                if (!MemoryTight(pc,true)) return limit + "Try the 4 GiB phone (test).";
            }
            return limit + "Close unused apps.";
        }

        static int CacheCeiling(int totalGiB)
        {
            return totalGiB >= 60 ? 8192 : totalGiB >= 30 ? 6144 : totalGiB >= 22 ? 4096 : MinimumCacheMiB;
        }

        // Keep the upstream ceilings and the minimum even below the estimate.
        public static int CacheBudget(int totalGiB, int availableMiB, int commitFreeMiB)
        {
            int cap = CacheCeiling(totalGiB);
            int available = Math.Min(availableMiB, commitFreeMiB);
            // Keep another GiB of translations when it fits between upstream tiers.
            while (cap > MinimumCacheMiB && LaunchEstimateMiB(cap) > available) cap -= 1024;
            return cap;
        }

        static int MiB(ulong bytes) { return (int)Math.Min((ulong)int.MaxValue, bytes >> 20); }

        internal static int UpdateMemory(PcInfo pc)
        {
            Memory m = new Memory { Length = (uint)Marshal.SizeOf(typeof(Memory)) };
            if (GlobalMemoryStatusEx(ref m))
            {
                pc.RamGiB = (int)Math.Round(m.Total / 1073741824d);
                pc.AvailableMiB = MiB(m.Available);
                pc.CommitFreeMiB = MiB(m.CommitFree);
                // Use the unrounded total when applying the upstream tier thresholds.
                int totalGiB = (int)(m.Total >> 30);
                pc.CacheMiB = CacheBudget(totalGiB, pc.AvailableMiB, pc.CommitFreeMiB);
                // Original leaves the cache up to vphone.ps1, including its optional override.
                int original;
                pc.OriginalCacheMiB = int.TryParse(Environment.GetEnvironmentVariable("VPHONE_TB_SIZE"),
                    System.Globalization.NumberStyles.None, null, out original)
                    ? Math.Min(16384, Math.Max(1024, original)) : CacheCeiling(totalGiB);
            }
            return pc.CacheMiB;
        }

        public static PcInfo Inspect(string destination, bool includeWsl = true)
        {
            PcInfo pc = new PcInfo();
            UpdateMemory(pc);
            try
            {
                string name = Registry.GetValue(@"HKEY_LOCAL_MACHINE\HARDWARE\DESCRIPTION\System\CentralProcessor\0",
                    "ProcessorNameString", null) as string;
                if (!String.IsNullOrWhiteSpace(name)) pc.Cpu = Regex.Replace(name.Trim(), @"\s+", " ");
            }
            catch { }
            try { pc.Cores = FastCores(); } catch { }
            CpuPlan plan = ReadCpuPlan();
            pc.LargeCacheMask = plan.LargeMask;
            pc.InheritedGuestLimit = plan.InheritedLimit;
            pc.LocalGuestLimit = plan.LocalLimit;
            try
            {
                List<string> names = new List<string>();
                using (ManagementObjectSearcher query = new ManagementObjectSearcher("SELECT Name FROM Win32_VideoController"))
                {
                    query.Options.Timeout = TimeSpan.FromSeconds(2);
                    using (ManagementObjectCollection cards = query.Get())
                    foreach (ManagementObject card in cards) using (card)
                    {
                        string name = card["Name"] as string;
                        if (!String.IsNullOrWhiteSpace(name) && !names.Contains(name)) names.Add(name);
                    }
                }
                if (names.Count > 0) pc.Gpu = String.Join(", ", names);
            }
            catch { }
            try { Storage(pc, destination); } catch { }
            if (!includeWsl) return pc;
            try
            {
                string settings = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".wslconfig");
                if (File.Exists(settings)) pc.WslMemoryMiB = ParseWslMemory(ReadSmall(settings, 65536));
            }
            catch { }
            try
            {
                string version = WslOutput("--version");
                Match match = Regex.Match(version, @"\b\d+\.\d+\.\d+(?:\.\d+)?\b");
                if (match.Success)
                {
                    pc.WslReady = WslOutput("--status").Length > 0;
                    pc.Wsl = "WSL " + match.Value + (pc.WslReady ? "" : " (check status)");
                }
            }
            catch { }
            return pc;
        }

        // Two crossover runs favored this layout. Other processors still
        // get the manual option when the topology check finds a valid group.
        public static bool PreferLargeCache(PcInfo pc)
        {
            int threads = 0;
            for (ulong bits = unchecked((ulong)pc.LargeCacheMask); bits != 0; bits &= bits - 1) threads++;
            return threads == 16 && pc.Cores == 16 &&
                Regex.IsMatch(pc.Cpu ?? "", @"^AMD Ryzen 9 9950X3D(?: 16-Core Processor)?$",
                    RegexOptions.IgnoreCase | RegexOptions.CultureInvariant);
        }

        // A single topology snapshot describes both the existing affinity and
        // any optional placement. Never change the process or thread affinity here.
        internal struct CpuPlan
        {
            internal long LargeMask;
            internal int LocalLimit, InheritedLimit;

            internal int Limit(long targetMask)
            {
                if (targetMask == 0) return InheritedLimit;
                return targetMask == LargeMask ? LocalLimit : -1;
            }
        }

        public static long LargeCacheMask()
        {
            return ReadCpuPlan().LargeMask;
        }

        // Zero leaves the guest CPU count on upstream automatic.
        internal static int GuestCpuLimit(bool useLargeCache, out long targetMask)
        {
            CpuPlan plan = ReadCpuPlan();
            targetMask = useLargeCache ? plan.LargeMask : 0;
            return plan.Limit(targetMask);
        }

        static CpuPlan ReadCpuPlan()
        {
            try
            {
                if (IntPtr.Size != 8 || GetActiveProcessorGroupCount() != 1) return new CpuPlan();
                IntPtr process = GetCurrentProcess();
                ushort emulation, native;
                UIntPtr allowed, system;
                uint sets;
                if (!IsWow64Process2(process, out emulation, out native) || native != 0x8664 || emulation != 0
                    || !GetProcessAffinityMask(process, out allowed, out system)
                    || !GetProcessDefaultCpuSets(process, IntPtr.Zero, 0, out sets) || sets != 0) return new CpuPlan();

                const int RelationAll = 0xffff;
                int length = 0;
                GetLogicalProcessorInformationEx(RelationAll, IntPtr.Zero, ref length);
                if (length <= 0 || length > 4 * 1024 * 1024) return new CpuPlan();
                int capacity = length;
                IntPtr data = Marshal.AllocHGlobal(capacity);
                try
                {
                    if (!GetLogicalProcessorInformationEx(RelationAll, data, ref length)
                        || length <= 0 || length > capacity) return new CpuPlan();
                    byte[] records = new byte[length];
                    Marshal.Copy(data, records, 0, length);
                    return ParseCpuPlan(records, allowed.ToUInt64(), system.ToUInt64(),
                        Environment.GetEnvironmentVariable("VPHONE_CPUS"),
                        Environment.GetEnvironmentVariable("VPHONE_SMP_CORES"));
                }
                finally { Marshal.FreeHGlobal(data); }
            }
            catch { return new CpuPlan(); } // Older Windows may lack the CPU-set or architecture queries.
        }

        internal static long SelectLargeCache(byte[] records, ulong allowed, ulong system, string cpuOverride)
        {
            return ParseCpuPlan(records, allowed, system, cpuOverride, null).LargeMask;
        }

        // x64 SYSTEM_LOGICAL_PROCESSOR_INFORMATION_EX records. Reject partial coverage,
        // mixed core types and any cache boundary that would split a physical core.
        internal static CpuPlan ParseCpuPlan(byte[] records, ulong allowed, ulong system,
            string cpuOverride = null, string smpOverride = null)
        {
            CpuPlan automatic = new CpuPlan();
            if (records == null || allowed == 0 || (allowed & ~system) != 0 || !String.IsNullOrEmpty(cpuOverride))
                return automatic;
            bool restricted = allowed != system;
            if (restricted && !String.IsNullOrEmpty(smpOverride)) return automatic;
            var cores = new List<ulong>();
            ulong covered = 0, cacheCoverage = 0;
            int rank = -1, caches = 0;
            ulong[] masks = new ulong[2];
            uint[] sizes = new uint[2];
            for (int pos = 0; pos < records.Length; )
            {
                if (records.Length - pos < 8) return automatic;
                int kind = BitConverter.ToInt32(records, pos);
                int size = BitConverter.ToInt32(records, pos + 4);
                if (size < 8 || size > records.Length - pos || (size & 7) != 0) return automatic;
                if (kind == 0) // RelationProcessorCore
                {
                    if (size != 48 || BitConverter.ToUInt16(records, pos + 30) != 1
                        || BitConverter.ToUInt16(records, pos + 40) != 0) return automatic;
                    int efficiency = records[pos + 9];
                    if (rank >= 0 && efficiency != rank) return automatic;
                    rank = efficiency;
                    ulong core = BitConverter.ToUInt64(records, pos + 32);
                    if (core == 0 || (covered & core) != 0) return automatic;
                    covered |= core;
                    cores.Add(core);
                }
                else if (kind == 2) // RelationCache. Older Windows leaves GroupCount reserved (zero).
                {
                    if (size != 56 || BitConverter.ToUInt16(records, pos + 38) > 1
                        || BitConverter.ToUInt16(records, pos + 48) != 0) return automatic;
                    if (records[pos + 8] == 3)
                    {
                        ulong mask = BitConverter.ToUInt64(records, pos + 40);
                        if (mask == 0 || (mask & cacheCoverage) != 0
                            || BitConverter.ToUInt32(records, pos + 16) != 0) return automatic; // CacheUnified
                        cacheCoverage |= mask;
                        if (caches < 2)
                        {
                            sizes[caches] = BitConverter.ToUInt32(records, pos + 12);
                            masks[caches] = mask;
                        }
                        caches++;
                    }
                }
                pos += size;
            }
            if (covered != system || (caches != 0 && cacheCoverage != system)) return automatic;
            if (restricted)
            {
                // One or both SMT siblings can be available. Count each physical
                // core once and keep the upstream minimum of two guest CPUs.
                int available = 0;
                foreach (ulong core in cores) if ((allowed & core) != 0) available++;
                return new CpuPlan { InheritedLimit = available < 8 ? Math.Max(2, available) : 0 };
            }
            if (caches != 2 || sizes[0] == sizes[1]) return automatic;
            int large = sizes[0] > sizes[1] ? 0 : 1;
            if (sizes[large] < (96u << 20) || sizes[1 - large] < (32u << 20)) return automatic;
            int count = 0;
            foreach (ulong core in cores)
            {
                ulong part = core & masks[large];
                if (part == core) count++;
                else if (part != 0) return automatic;
            }
            int other = cores.Count - count;
            bool sixEach = count == 6 && other == 6;
            if (!sixEach && (count < 8 || other < 8)) return automatic;
            // The 6+6 option is manual. If chosen, always pair it with -Smp 6,
            // including when the upstream automatic physical-core cap is disabled.
            return new CpuPlan { LargeMask = unchecked((long)masks[large]), LocalLimit = sixEach ? 6 : 0 };
        }

        // The upstream launcher gives the guest the highest efficiency class.
        static int FastCores()
        {
            int length = 0;
            GetLogicalProcessorInformationEx(0, IntPtr.Zero, ref length);
            if (length <= 0) return -1;
            IntPtr data = Marshal.AllocHGlobal(length);
            try
            {
                if (!GetLogicalProcessorInformationEx(0, data, ref length)) return -1;
                int best = -1, count = 0;
                for (int pos = 0; pos < length; )
                {
                    if (length - pos < 32) return -1;
                    int size = Marshal.ReadInt32(data, pos + 4);
                    if (size < 32 || size > length - pos) return -1;
                    int level = Marshal.ReadByte(data, pos + 9);
                    if (level > best) { best = level; count = 0; }
                    if (level == best) count++;
                    pos += size;
                }
                return count;
            }
            finally { Marshal.FreeHGlobal(data); }
        }

        static void Storage(PcInfo pc, string destination)
        {
            if (String.IsNullOrWhiteSpace(destination)) return;
            string path = Path.GetFullPath(destination);
            if (!Local(path)) return;
            DirectoryInfo current = new DirectoryInfo(path);
            while (current != null && !current.Exists) current = current.Parent;
            if (current == null) return;
            ulong free;
            if (GetDiskFreeSpaceEx(current.FullName, out free, IntPtr.Zero, IntPtr.Zero))
                pc.FreeGiB = (int)Math.Min((ulong)int.MaxValue, free >> 30);
            StringBuilder root = new StringBuilder(1024);
            uint flags;
            pc.Sparse = GetVolumePathName(current.FullName, root, root.Capacity)
                && GetVolumeInformation(root.ToString(), IntPtr.Zero, 0, IntPtr.Zero, IntPtr.Zero, out flags, IntPtr.Zero, 0)
                && (flags & 0x40) != 0; // FILE_SUPPORTS_SPARSE_FILES
        }

        static bool Local(string path)
        {
            if (!Regex.IsMatch(path, @"^[A-Za-z]:\\")) return false;
            DriveType type = new DriveInfo(path.Substring(0, 3)).DriveType;
            return type == DriveType.Fixed || type == DriveType.Removable || type == DriveType.Ram;
        }

        public static long SizeOnDisk(string path)
        {
            try
            {
                if (!Local(Path.GetFullPath(path)) || !File.Exists(path)) return -1;
                uint high, low = GetCompressedFileSize(path, out high);
                if (low == UInt32.MaxValue && Marshal.GetLastWin32Error() != 0) return -1;
                return ((long)high << 32) | low;
            }
            catch { return -1; }
        }

        // Never invoke a distro, ask for an update, or return raw console text to the UI.
        static string WslOutput(string argument)
        {
            string exe = Path.Combine(Environment.SystemDirectory, "wsl.exe");
            if (!File.Exists(exe)) return "";
            using (Process process = new Process())
            {
                process.StartInfo = new ProcessStartInfo(exe, argument) {
                    WorkingDirectory = Environment.SystemDirectory, CreateNoWindow = true, UseShellExecute = false,
                    RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
                };
                process.Start();
                process.StandardInput.Close();
                var stdout = process.StandardOutput.ReadToEndAsync();
                var stderr = process.StandardError.ReadToEndAsync();
                if (!process.WaitForExit(3000))
                {
                    process.Kill();
                    return "";
                }
                if (process.ExitCode != 0 || !stdout.Wait(500) || !stderr.Wait(500)) return "";
                // Windows WSL versions may write UTF-16 without a byte order mark.
                return stdout.Result.Replace("\0", "").Trim();
            }
        }

        internal static int ParseWslMemory(string ini)
        {
            bool inWsl = false;
            int result = -1;
            foreach (string raw in ini.Split('\n'))
            {
                string line = raw.Split('#', ';')[0].Trim();
                if (line.StartsWith("[")) inWsl = line.Equals("[wsl2]", StringComparison.OrdinalIgnoreCase);
                if (!inWsl) continue;
                Match m = Regex.Match(line, @"^memory\s*=\s*(\d+)\s*(GB|MB)$", RegexOptions.IgnoreCase);
                int number;
                if (m.Success && Int32.TryParse(m.Groups[1].Value, out number) && number > 0)
                {
                    long value = (long)number * (m.Groups[2].Value.Equals("GB", StringComparison.OrdinalIgnoreCase) ? 1024 : 1);
                    result = value > Int32.MaxValue ? -1 : (int)value;
                }
            }
            return result;
        }

        static string ReadSmall(string path, int maximum)
        {
            if ((File.GetAttributes(path) & FileAttributes.ReparsePoint) != 0) throw new IOException();
            using (FileStream stream = File.Open(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            {
                if (stream.Length > maximum) throw new InvalidDataException();
                using (StreamReader reader = new StreamReader(stream, new UTF8Encoding(false, true)))
                    return reader.ReadToEnd().Trim();
            }
        }

        static bool Present(string folder, string name)
        {
            FileInfo file = new FileInfo(Path.Combine(folder, name));
            return file.Exists && (file.Attributes & FileAttributes.ReparsePoint) == 0 && file.Length > 0;
        }

        static XmlElement Value(XmlElement dict, string key)
        {
            if (dict == null || dict.Name != "dict") throw new XmlException();
            XmlElement result = null;
            for (XmlNode p = dict.FirstChild; p != null; p = p.NextSibling)
            {
                if (p.Name != "key" || !(p.NextSibling is XmlElement)) throw new XmlException();
                if (p.InnerText.Equals(key, StringComparison.OrdinalIgnoreCase))
                {
                    if (result != null) throw new XmlException();
                    result = (XmlElement)p.NextSibling;
                }
                p = p.NextSibling;
            }
            return result;
        }

        static bool ValidRom(string folder, XmlElement images, string key, string standard)
        {
            XmlElement entry = images == null ? null : Value(images, key);
            if (entry != null && entry.Name != "string") return false;
            string name = entry == null ? standard : entry.InnerText;
            return Regex.IsMatch(name, @"\A[A-Za-z0-9][A-Za-z0-9._-]{0,254}\z")
                && !name.EndsWith(".") && !Regex.IsMatch(name, @"^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(\.|$)", RegexOptions.IgnoreCase)
                && Present(folder, name);
        }

        static bool StorageMatches(XmlElement dict, string key, string filename)
        {
            XmlElement entry = Value(dict, key);
            return entry == null || (entry.Name == "string" && entry.InnerText.Equals(filename, StringComparison.OrdinalIgnoreCase));
        }

        // Structural preflight only. An exported or manually prepared phone may lack maker markers.
        public static string CheckPhone(string path)
        {
            if (String.IsNullOrWhiteSpace(path)) return "Select the phone folder containing Disk.img.";
            try
            {
                path = Path.GetFullPath(path);
                if (!Local(path) || !Directory.Exists(path)) return "Choose a phone folder on a connected local drive.";
                if (path.IndexOfAny(new[] { '[', ']' }) >= 0) return "Choose a folder without square brackets in its path.";
                if (Regex.IsMatch(new DirectoryInfo(path).Name, @"^\.vpl-[a-f0-9]{32}$", RegexOptions.IgnoreCase))
                    return "This is a temporary setup folder. Choose the finished phone folder after verification.";
                if (File.Exists(Path.Combine(path, ".vphone-copy-started")) && !File.Exists(Path.Combine(path, ".vphone-copy-done")))
                    return "The copy did not finish. Resume setup in this folder before opening it.";
                string state = Path.Combine(path, ".create-state");
                if (File.Exists(state) && !Regex.IsMatch(ReadSmall(state, 65536), @"(?m)^cfw\r?$"))
                    return "Phone setup did not finish. Resume setup before opening this folder.";
                foreach (string file in new[] { "Disk.img", "nvram.bin", "ecid", "config.plist" })
                    if (!Present(path, file)) return "Missing or empty " + file + ". Choose the folder with the complete phone files.";
                if (!Regex.IsMatch(ReadSmall(Path.Combine(path, "ecid"), 256), @"\A(0[xX])?[0-9a-fA-F]{1,16}\z"))
                    return "Invalid ecid file. Restore the original file for this phone.";
                string res = Path.Combine(path, "gfx-res");
                if (File.Exists(res) && !Regex.IsMatch(ReadSmall(res, 256), @"\A[0-9]{3,5}[xX][0-9]{3,5}\z"))
                    return "Invalid gfx-res. Restore the original display size, for example 860x1864.";
                XmlDocument plist = new XmlDocument { XmlResolver = null };
                XmlReaderSettings settings = new XmlReaderSettings {
                    DtdProcessing = DtdProcessing.Ignore, XmlResolver = null, IgnoreWhitespace = true,
                    IgnoreComments = true, IgnoreProcessingInstructions = true, MaxCharactersInDocument = 1048576
                };
                using (StringReader text = new StringReader(ReadSmall(Path.Combine(path, "config.plist"), 1048576)))
                using (XmlReader reader = XmlReader.Create(text, settings)) plist.Load(reader);
                XmlElement top = plist.DocumentElement;
                if (top.Name != "plist" || top.ChildNodes.Count != 1) throw new XmlException();
                XmlElement dict = top.FirstChild as XmlElement;
                if (!StorageMatches(dict, "diskImage", "Disk.img") || !StorageMatches(dict, "nvramStorage", "nvram.bin")
                    || !StorageMatches(dict, "sepStorage", "SEPStorage"))
                    return "The storage names in config.plist do not match the Windows phone layout.";
                if (Value(dict, "sepStorage") != null && !Present(path, "SEPStorage"))
                    return "Missing or empty SEPStorage. Restore the original file for this phone.";
                XmlElement images = Value(dict, "romImages");
                if (!ValidRom(path, images, "avpBooter", "AVPBooter.vresearch1.bin")
                    || !ValidRom(path, images, "avpSEPBooter", "AVPSEPBooter.vresearch1.bin"))
                    return "Check both boot ROM files and the file names in config.plist.";
                return null;
            }
            catch (XmlException) { return "Invalid config.plist. Restore the original phone configuration."; }
            catch { return "Unable to read the phone files. Check the folder, file permissions and metadata."; }
        }
    }
}
