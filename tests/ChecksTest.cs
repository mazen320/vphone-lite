using System;
using System.IO;
using Lite;

// Compile with ui\Checks.cs and /r:System.Management.dll. No downloaded files or real phone needed.
public static class ChecksTest
{
    static int count;
    static void Expect(bool result, string name)
    {
        if (!result) throw new Exception("FAIL " + name);
        count++;
    }

    static void CheckMemoryPause()
    {
        var pc = new PcInfo { RamGiB=16, AvailableMiB=14000, CommitFreeMiB=20000 };
        var reviewed = MemoryPlan.Select(pc, MemoryChoice.Automatic);
        Expect(!reviewed.SmallPhone && !reviewed.PauseForMemory(pc,false), "comfortable automatic launch");
        pc.AvailableMiB = 9728;
        pc.CommitFreeMiB = 9728;
        var reduced = reviewed.Recheck(pc);
        Expect(reduced.SmallPhone && !reduced.PauseForMemory(pc,false), "reduced profile fits exactly");
        pc.AvailableMiB--;
        Expect(reduced.PauseForMemory(pc,false), "one MiB short on physical RAM");
        pc.CommitFreeMiB = -1;
        Expect(reduced.PauseForMemory(pc,false), "a known RAM shortfall is enough");
        pc.AvailableMiB = -1;
        Expect(!reduced.PauseForMemory(pc,false), "no warning for absent readings");
        pc.CommitFreeMiB = 9728;
        Expect(!reduced.PauseForMemory(pc,false), "unknown RAM and enough commit headroom");
        pc.CommitFreeMiB--;
        Expect(reduced.PauseForMemory(pc,false), "a known commit shortfall is enough");
        pc.AvailableMiB = 9728;
        Expect(reduced.PauseForMemory(pc,false), "one MiB short on Windows commit");
        pc.AvailableMiB = pc.CommitFreeMiB = 0;
        Expect(reduced.PauseForMemory(pc,false), "zero readings are known");
        Expect(!reduced.PauseForMemory(pc,true) && reduced.PauseForMemory(pc,false),
            "launch anyway has no effect on the next launch");
        foreach (var choice in new[] { MemoryChoice.EightGiB, MemoryChoice.FourGiB, MemoryChoice.Original }) {
            var manual = MemoryPlan.Select(pc,choice).Recheck(pc);
            Expect(!manual.PauseForMemory(pc,false), "manual choice never pauses " + choice);
        }
        Func<int,int,bool> stillPaused = (ram,commit) => {
            var fresh = new PcInfo { RamGiB=16, AvailableMiB=ram, CommitFreeMiB=commit };
            return reduced.Recheck(fresh).PauseForMemory(fresh,false,rechecking:true);
        };
        Expect(stillPaused(9727,9728) && stillPaused(9728,9727), "retry still below one limit");
        Expect(stillPaused(-1,9728) && stillPaused(9728,-1), "retry requires both readings");
        Expect(stillPaused(-1,-1), "failed retry cannot confirm recovery");
        var missing = new PcInfo();
        Expect(!reduced.Recheck(missing).PauseForMemory(missing,true) && stillPaused(-1,-1),
            "override after a failed reading applies only once");
        Expect(!stillPaused(9728,9728), "retry at both limits can launch");
        pc.AvailableMiB = pc.CommitFreeMiB = 18000;
        pc.CacheMiB = 4096;
        var retry = reduced.Recheck(pc);
        Expect(!retry.PauseForMemory(pc,false,rechecking:true) && retry.SmallPhone && retry.CacheMiB == 2048,
            "recovery allows retry without raising the requested memory");
        pc.RamGiB = 32;
        pc.AvailableMiB = 12000;
        pc.CacheMiB = 2048;
        var large = MemoryPlan.Select(pc, MemoryChoice.Automatic).Recheck(pc);
        Expect(!large.SmallPhone && large.PauseForMemory(pc,false), "use the final profile estimate on larger hosts");
    }

    // Two 8-core L3 groups, two logical processors per physical core.
    const int CacheOffset = 16 * 48;
    const ulong SystemMask = 0xffffffffUL;
    static byte[] Topology(uint first = 96, uint second = 32, ulong firstMask = 65535, ulong secondMask = 0xffff0000,
        int cores = 16)
    {
        int cacheOffset = cores * 48;
        byte[] records = new byte[cacheOffset + 2 * 56];
        for (int i = 0; i < cores; i++)
        {
            int pos = i * 48;
            records[pos + 4] = 48;
            records[pos + 8] = 1;
            records[pos + 30] = 1;
            BitConverter.GetBytes(3UL << (2 * i)).CopyTo(records, pos + 32);
        }
        for (int i = 0; i < 2; i++)
        {
            int pos = cacheOffset + 56 * i;
            records[pos] = 2;
            records[pos + 4] = 56;
            records[pos + 8] = 3;
            records[pos + 38] = 1;
            BitConverter.GetBytes((i == 0 ? first : second) << 20).CopyTo(records, pos + 12);
            BitConverter.GetBytes(i == 0 ? firstMask : secondMask).CopyTo(records, pos + 40);
        }
        return records;
    }
    static long Candidate(byte[] bytes)
    {
        return Checks.SelectLargeCache(bytes, SystemMask, SystemMask, null);
    }
    static void GuestCpuTests()
    {
        const ulong twelve = 0xffffff;
        byte[] balanced = Topology(96, 32, 0xfff, 0xfff000, 12);
        Checks.CpuPlan plan = Checks.ParseCpuPlan(balanced, twelve, twelve);
        Expect(plan.LargeMask == 0xfff && plan.Limit(plan.LargeMask) == 6, "six cores per group, twelve threads");
        Expect(plan.Limit(0) == 0, "no cap without explicit cache placement");
        Expect(plan.Limit(0xfff000) == -1 && plan.Limit(0x1ff) == -1, "reject stale or partial placement");
        var manual = new PcInfo { Cpu = "AMD Ryzen 9 9900X3D 12-Core Processor", Cores = 12, LargeCacheMask = plan.LargeMask };
        Expect(!Checks.PreferLargeCache(manual), "6+6 only by request");
        plan = Checks.ParseCpuPlan(balanced, twelve, twelve, null, "0");
        Expect(plan.LargeMask == 0xfff && plan.Limit(plan.LargeMask) == 6, "manual placement always capped to six");
        plan = Checks.ParseCpuPlan(Topology(32, 96, 0xfff, 0xfff000, 12), twelve, twelve);
        Expect(plan.LargeMask == 0xfff000 && plan.Limit(plan.LargeMask) == 6, "six-core group second");
        Expect(Checks.ParseCpuPlan(balanced, twelve, twelve, "all").LargeMask == 0, "manual scheduling override");
        Expect(Checks.ParseCpuPlan(Topology(96, 32, 0x3ff, 0xfffc00, 12), twelve, twelve).LargeMask == 0,
            "five plus seven rejected");
        Expect(Candidate(Topology(96, 32, 0xfff, 0xfffff000)) == 0, "six plus ten rejected");
        Expect(Candidate(Topology(32, 96, 0xfff, 0xfffff000)) == 0, "ten plus six rejected");

        byte[] valid = Topology();
        plan = Checks.ParseCpuPlan(valid, SystemMask, SystemMask);
        Expect(plan.Limit(0) == 0 && plan.Limit(0xffff) == 0, "eight cores keep upstream automatic");
        plan = Checks.ParseCpuPlan(valid, 0xfff, SystemMask);
        Expect(plan.LargeMask == 0 && plan.Limit(0) == 6 && plan.Limit(0xffff) == -1, "inherited six cores");
        Expect(Checks.ParseCpuPlan(valid, 0xaaa, SystemMask).Limit(0) == 6, "one thread per physical core");
        Expect(Checks.ParseCpuPlan(valid, 0x8000000f, SystemMask).Limit(0) == 3, "mixed partial siblings");
        Expect(Checks.ParseCpuPlan(valid, 0x3fff, SystemMask).Limit(0) == 7, "seven physical cores");
        Expect(Checks.ParseCpuPlan(valid, 0x5555, SystemMask).Limit(0) == 0, "eight distinct cores");
        Expect(Checks.ParseCpuPlan(valid, 3, SystemMask).Limit(0) == 2, "minimum two guest CPUs");
        Expect(Checks.ParseCpuPlan(valid, 0xfff, SystemMask, "tiered").Limit(0) == 0, "explicit CPU override");
        foreach (string value in new[] { "0", "1", "custom" })
            Expect(Checks.ParseCpuPlan(valid, 0xfff, SystemMask, null, value).Limit(0) == 0, "explicit SMP override");
        Expect(Checks.ParseCpuPlan(valid, 0, SystemMask).Limit(0) == 0, "empty process affinity");
        Expect(Checks.ParseCpuPlan(valid, 0x10000000fUL, SystemMask).Limit(0) == 0, "unknown affinity bits");
        byte[] single = Topology(32, 0, SystemMask);
        Array.Resize(ref single, CacheOffset + 56);
        Expect(Checks.ParseCpuPlan(single, 0xff, SystemMask).Limit(0) == 4, "single L3 with restricted affinity");
        Array.Resize(ref single, CacheOffset);
        Expect(Checks.ParseCpuPlan(single, 0xff, SystemMask).Limit(0) == 4, "physical cores without L3 records");
        Array.Resize(ref single, CacheOffset - 48);
        Expect(Checks.ParseCpuPlan(single, 0xff, SystemMask).Limit(0) == 0, "incomplete core coverage");
    }
    static void TopologyTests()
    {
        byte[] valid = Topology();
        Expect(Candidate(valid) == 0xffff, "96 + 32 MiB, large first");
        Expect(Candidate(Topology(32, 128)) == 0xffff0000L, "large second");
        byte[] high = Topology(32, 96, 0xffff, 0xffff000000000000UL);
        for (int i = 8; i < 16; i++)
            BitConverter.GetBytes(3UL << (32 + 2 * i)).CopyTo(high, i * 48 + 32);
        const ulong highSystem = 0xffff00000000ffffUL;
        Expect(Checks.SelectLargeCache(high, highSystem, highSystem, null) == unchecked((long)0xffff000000000000UL),
            "full-width native mask with sign bit");
        Expect(Checks.SelectLargeCache(valid, 0x0fffffff, SystemMask, null) == 0, "restricted process");
        Expect(Checks.SelectLargeCache(valid, SystemMask, SystemMask, "all") == 0, "VPHONE_CPUS override");
        Expect(Checks.SelectLargeCache(valid, 0, 0, null) == 0, "no allowed CPUs");
        Expect(Candidate(Topology(96, 96)) == 0, "symmetric L3");
        Expect(Candidate(Topology(95, 32)) == 0, "large L3 below threshold");
        Expect(Candidate(Topology(96, 31)) == 0, "small L3 below threshold");
        Expect(Candidate(Topology(96, 32, 0x3fff, 0xffffc000)) == 0, "only seven physical cores on larger cache");
        Expect(Candidate(Topology(96, 32, 0x3ffff, 0xfffc0000)) == 0, "only seven physical cores on smaller cache");
        Expect(Candidate(Topology(96, 32, 0xffff, 0xffff0001)) == 0, "overlapping caches");
        Expect(Candidate(Topology(96, 32, 0xffff, 0xfffe0000)) == 0, "incomplete L3 coverage");
        Expect(Candidate(Topology(96, 32, 0x1fffe, 0xfffe0001)) == 0, "split SMT siblings");
        Expect(Candidate(null) == 0 && Candidate(new byte[0]) == 0, "missing records");
        for (int length = 1; length < valid.Length; length++)
        {
            byte[] prefix = new byte[length];
            Array.Copy(valid, prefix, length);
            if (Candidate(prefix) != 0) throw new Exception("Accepted a truncated topology.");
        }
        count++;
        byte[] data = Topology();
        data[CacheOffset + 38] = 0;
        Expect(Candidate(data) == 0xffff, "legacy reserved cache count");
        data = Topology();
        Array.Resize(ref data, data.Length + 56);
        Array.Copy(data, CacheOffset, data, CacheOffset + 112, 56);
        Expect(Candidate(data) == 0, "third L3");
        data[CacheOffset + 112 + 8] = 2;
        Expect(Candidate(data) == 0xffff, "ignore L2");
        Array.Resize(ref data, data.Length - 1);
        Expect(Candidate(data) == 0, "truncated trailing record");
        data = Topology();
        Array.Resize(ref data, data.Length - 56);
        Expect(Candidate(data) == 0, "single L3");
        Action<int, byte, string> reject = (offset, value, name) => {
            byte[] bytes = Topology();
            bytes[offset] = value;
            Expect(Candidate(bytes) == 0, name);
            Checks.CpuPlan plan = Checks.ParseCpuPlan(bytes, 0xfff, SystemMask);
            Expect(plan.Limit(0) == 0 && plan.Limit(0xffff) == -1, "restricted, " + name);
        };
        reject(4, 0, "zero length");
        reject(4, 40, "short core");
        reject(9, 1, "hybrid processor");
        reject(30, 2, "multi-group core");
        reject(40, 1, "core outside group zero");
        reject(32, 0, "empty core");
        reject(32, 15, "overlapping cores");
        reject(CacheOffset + 4, 48, "short cache");
        reject(CacheOffset + 16, 1, "separate instruction cache");
        reject(CacheOffset + 38, 2, "multi-group cache");
        reject(CacheOffset + 48, 1, "cache outside group zero");
    }

    public static void Main()
    {
        TopologyTests();
        GuestCpuTests();
        var measured = new PcInfo { Cpu = "AMD Ryzen 9 9950X3D 16-Core Processor", Cores = 16, LargeCacheMask = 65535 };
        Expect(Checks.PreferLargeCache(measured), "measured host");
        measured.Cores = 8;
        Expect(!Checks.PreferLargeCache(measured), "limited processor");
        measured.Cores = 16;
        measured.LargeCacheMask = 0xff;
        Expect(!Checks.PreferLargeCache(measured), "SMT disabled");
        measured.LargeCacheMask = 0;
        Expect(!Checks.PreferLargeCache(measured), "unavailable group");
        measured.LargeCacheMask = 65535;
        foreach (string cpu in new[] { null, "AMD Ryzen 9 9950X3D2", "AMD Ryzen 9 7950X3D", "AMD Ryzen 9 9950X" }) {
            measured.Cpu = cpu;
            Expect(!Checks.PreferLargeCache(measured), "unmeasured processor");
        }
        CheckMemoryPause();
        Expect(Checks.CacheBudget(16, 16000, 40000) == 2048, "16 GiB tier");
        var constrained = new PcInfo { RamGiB=16, AvailableMiB=11000, CommitFreeMiB=19000 };
        var automatic = MemoryPlan.Select(constrained, MemoryChoice.Automatic);
        Expect(automatic.SmallPhone && automatic.CacheMiB == 2048, "16 GiB with less than the 8 GiB phone budget");
        var explicitEight = MemoryPlan.Select(constrained, MemoryChoice.EightGiB);
        Expect(!explicitEight.SmallPhone && explicitEight.CacheMiB == 2048, "keep an explicit 8 GiB phone");
        var original = MemoryPlan.Select(constrained, MemoryChoice.Original);
        Expect(!original.SmallPhone && original.CacheMiB == 0, "keep upstream defaults");
        constrained.AvailableMiB = 13824;
        constrained.CommitFreeMiB = 13824;
        var exact = MemoryPlan.Select(constrained, MemoryChoice.Automatic);
        Expect(!exact.SmallPhone, "full phone budget fits exactly");
        Expect(automatic.Recheck(constrained).SmallPhone, "a launch recheck cannot enlarge the reviewed guest");
        constrained.CommitFreeMiB--;
        Expect(exact.Recheck(constrained).SmallPhone, "shrink at launch when commit headroom falls");
        Expect(!explicitEight.Recheck(constrained).SmallPhone && original.Recheck(constrained).CacheMiB==0,
            "commit pressure leaves manual choices intact");
        constrained.AvailableMiB = -1;
        Expect(!MemoryPlan.Select(constrained, MemoryChoice.Automatic).SmallPhone, "missing RAM reading");
        constrained.AvailableMiB = 9727;
        constrained.CommitFreeMiB = -1;
        Expect(!MemoryPlan.Select(constrained, MemoryChoice.Automatic).SmallPhone, "missing commit reading");
        constrained.CommitFreeMiB = 16000;
        var tight = MemoryPlan.Select(constrained, MemoryChoice.Automatic);
        Expect(tight.SmallPhone && Checks.MemoryAdvice(constrained,tight.CacheMiB,true)!=null,
            "still warn when even a 4 GiB phone is tight");
        constrained.RamGiB = 32;
        Expect(!MemoryPlan.Select(constrained, MemoryChoice.Automatic).SmallPhone,
            "keep the regular guest on larger PCs");
        constrained.CacheMiB = 4096;
        var mid = MemoryPlan.Select(constrained, MemoryChoice.Automatic);
        constrained.CacheMiB = 6144;
        Expect(mid.Recheck(constrained).CacheMiB == 4096, "never enlarge reviewed cache");
        constrained.CacheMiB = 3072;
        Expect(mid.Recheck(constrained).CacheMiB == 3072, "lower automatic cache at launch");
        var small = MemoryPlan.Select(constrained, MemoryChoice.FourGiB);
        Expect(small.SmallPhone && small.CacheMiB == 2048, "manual small phone fixes the code cache");
        Expect(Checks.CacheBudget(24, 22000, 40000) == 4096, "24 GiB tier");
        Expect(Checks.CacheBudget(32, 24000, 40000) == 6144, "32 GiB tier");
        Expect(Checks.CacheBudget(64, 50000, 60000) == 8192, "64 GiB tier");
        Expect(Checks.CacheBudget(64, 18000, 50000) == 4096, "physical headroom");
        Expect(Checks.CacheBudget(64, 50000, 16000) == 3072, "commit headroom");
        for (int gib=3;gib<=8;gib++) {
            int threshold=10240+gib*1792;
            Expect(Checks.CacheBudget(64, threshold, threshold) == gib*1024, "fits exactly");
            Expect(Checks.CacheBudget(64, threshold-1, 50000) == (gib-1)*1024, "leave room for Windows");
            Expect(Checks.CacheBudget(64, 50000, threshold-1) == (gib-1)*1024, "avoid commit pressure");
        }
        Expect(Checks.CacheBudget(64, -1, 40000) == 2048, "unknown headroom");
        Expect(Checks.CacheBudget(64, 13823, 13823) == 2048, "warning leaves minimum cache unchanged");
        Expect(!Checks.MemoryTight(new PcInfo()), "no warning without memory readings");
        Expect(!Checks.MemoryTight(new PcInfo { AvailableMiB = 20000 }), "unknown commit is quiet");
        Expect(!Checks.MemoryTight(new PcInfo { CommitFreeMiB = 20000 }), "unknown RAM is quiet");
        Expect(!Checks.MemoryTight(new PcInfo { AvailableMiB = 13824, CommitFreeMiB = 13824 }), "minimum fits exactly");
        Expect(Checks.MemoryTight(new PcInfo { AvailableMiB = 13823, CommitFreeMiB = 20000 }), "physical memory warning");
        Expect(Checks.MemoryTight(new PcInfo { AvailableMiB = 20000, CommitFreeMiB = 13823 }), "commit warning");
        Expect(Checks.MemoryTight(new PcInfo { AvailableMiB = 0 }), "zero available RAM is known");
        Expect(Checks.MemoryTight(new PcInfo { CommitFreeMiB = 0 }), "zero free commit is known");
        Expect(!Checks.MemoryTight(new PcInfo { AvailableMiB = 9728, CommitFreeMiB = 9728 },true), "smaller phone estimate fits");
        Expect(Checks.MemoryTight(new PcInfo { AvailableMiB = 9727, CommitFreeMiB = 20000 },true), "smaller phone RAM warning");
        Expect(Checks.MemoryTight(new PcInfo { AvailableMiB = 20000, CommitFreeMiB = 9727 },true), "smaller phone commit warning");
        Expect(Checks.ParseWslMemory("[wsl2]\r\nmemory=12GB\r\n") == 12288, "WSL memory in GB");
        Expect(Checks.ParseWslMemory("[WSL2]\nMemory = 8704MB # note\n[other]\nmemory=5GB") == 8704, "WSL memory in MB");
        Expect(Checks.ParseWslMemory("[other]\nmemory=12GB") == -1, "wrong section");
        Expect(Checks.ParseWslMemory("[wsl2]\nmemory=2147483647GB") == -1, "oversized limit");
        Expect(Checks.CheckPhone(null) != null, "empty path");
        string root = Path.Combine(Path.GetTempPath(), "Lite checks " + Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(root);
        try
        {
            Action<string, string> put = (name, value) => File.WriteAllText(Path.Combine(root, name), value);
            Func<string> check = () => Checks.CheckPhone(root);
            string disk = Path.Combine(root, "Disk.img");
            Expect(check() != null && Checks.SizeOnDisk(disk) == -1, "missing disk");
            put("Disk.img", "synthetic");
            put("nvram.bin", "synthetic");
            put("ecid", "0x0123456789ABCDEF\n");
            put("config.plist", "<?xml version=\"1.0\"?><!DOCTYPE plist PUBLIC \"-//Apple//DTD PLIST 1.0//EN\" \"urn:offline\"><plist version=\"1.0\"><dict/></plist>");
            Expect(check() != null, "no ROMs");
            put("AVPBooter.vresearch1.bin", "synthetic");
            put("AVPSEPBooter.vresearch1.bin", "synthetic");
            Expect(check() == null, "manual phone with default ROMs");
            Expect(Checks.SizeOnDisk(disk) >= 0, "disk allocation");
            put(".vphone-copy-started", "");
            Expect(check() != null, "partial copy");
            put(".vphone-copy-done", "");
            put(".create-state", "restore\n");
            Expect(check() != null, "unfinished creation");
            put(".create-state", "restore\r\ncfw\r\n");
            Expect(check() == null, "complete creation");
            put("ecid", "SENSITIVE");
            string error = check();
            Expect(error != null && !error.Contains("SENSITIVE") && !error.Contains(root), "redacted invalid ECID");
            put("ecid", "abc123");
            put("gfx-res", "860x1864,invalid");
            Expect(check() != null, "invalid screen");
            put("gfx-res", "860x1864");
            string rom = "<plist><dict><key>romImages</key><dict><key>avpBooter</key><string>{0}</string></dict></dict></plist>";
            put("config.plist", String.Format(rom, "../outside.bin"));
            Expect(check() != null, "ROM must be a plain name");
            put("config.plist", String.Format(rom, "custom.bin"));
            Expect(check() != null, "missing custom ROM");
            put("custom.bin", "synthetic");
            Expect(check() == null, "custom ROM");
            put("config.plist", "<plist><dict><key>diskImage</key><string>other.img</string></dict></plist>");
            Expect(check() != null, "mismatched storage");
            put("config.plist", "<plist><dict><key>diskImage</key><string>Disk.img</string>"
                + "<key>nvramStorage</key><string>nvram.bin</string><key>sepStorage</key><string>SEPStorage</string>"
                + "<key>romImages</key><dict><key>avpBooter</key><string>OpenAVB.bin</string>"
                + "<key>avpSEPBooter</key><string>OpenSEP.bin</string></dict></dict></plist>");
            put("OpenAVB.bin", "synthetic");
            put("OpenSEP.bin", "synthetic");
            Expect(check() != null, "declared SEP missing");
            put("SEPStorage", "synthetic");
            Expect(check() == null, "Lite maker file names");
            string temp = Path.Combine(root, ".vpl-" + Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(temp);
            try { Expect(Checks.CheckPhone(temp).Contains("temporary"), "staging folder"); }
            finally { Directory.Delete(temp); }
            put("config.plist", "<plist><dict><key>romImages</key></dict></plist>");
            Expect(check() != null, "incomplete dictionary");
            put("config.plist", "<!DOCTYPE plist [<!ENTITY a SYSTEM 'urn:offline'>]><plist><dict><key>key</key><string>&a;</string></dict></plist>");
            Expect(check() != null, "unresolved external entity");
            put("config.plist", "<plist><dict/></plist>");
            put("Disk.img", "");
            Expect(check() != null, "empty disk");
            PcInfo pc = Checks.Inspect(Path.Combine(root, "uncreated", "destination"), false);
            Expect(pc.LargeCacheMask == Checks.LargeCacheMask(), "inspected L3 candidate");
            Expect(pc.LargeCacheMask == 0 || pc.Cores == 12 || pc.Cores >= 16, "local candidate core count");
            long target;
            int limit = Checks.GuestCpuLimit(true, out target);
            Expect(target == pc.LargeCacheMask && (target == 0 || limit == (pc.Cores == 12 ? 6 : 0)),
                "local cache placement and matching guest count");
            limit = Checks.GuestCpuLimit(false, out target);
            Expect(target == 0 && (limit == 0 || (limit >= 2 && limit < 8)), "local inherited guest count");
            Expect(pc.CacheMiB >= 2048 && pc.CacheMiB <= 8192, "inspected cache bound");
            Expect(pc.FreeGiB >= 0, "free space on destination volume");
            Expect(!Directory.Exists(Path.Combine(root, "uncreated")), "no destination created");
            Console.WriteLine("PASS {0} checks. CPU cores {1}, RAM {2} GiB, cache {3} MiB, sparse {4}, L3 mask 0x{5:X}.",
                count, pc.Cores, pc.RamGiB, pc.CacheMiB, pc.Sparse, pc.LargeCacheMask);
        }
        finally
        {
            foreach (string file in Directory.GetFiles(root)) File.Delete(file);
            Directory.Delete(root);
        }
    }
}
