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

    public static void Main()
    {
        Expect(Checks.CacheBudget(16, 16000, 40000) == 2048, "16 GiB tier");
        Expect(Checks.CacheBudget(24, 22000, 40000) == 4096, "24 GiB tier");
        Expect(Checks.CacheBudget(32, 24000, 40000) == 6144, "32 GiB tier");
        Expect(Checks.CacheBudget(64, 50000, 60000) == 8192, "64 GiB tier");
        Expect(Checks.CacheBudget(64, 18000, 50000) == 4096, "physical headroom");
        Expect(Checks.CacheBudget(64, 50000, 16000) == 2048, "commit headroom");
        Expect(Checks.CacheBudget(64, -1, 40000) == 2048, "unknown headroom");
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
            PcInfo pc = Checks.Inspect(Path.Combine(root, "uncreated", "destination"));
            Expect(pc.CacheMiB >= 2048 && pc.CacheMiB <= 8192, "inspected cache bound");
            Expect(pc.FreeGiB >= 0, "free space on destination volume");
            Expect(!Directory.Exists(Path.Combine(root, "uncreated")), "no destination created");
            Console.WriteLine("PASS {0} checks. CPU cores {1}, RAM {2} GiB, cache {3} MiB, sparse {4}, {5}.",
                count, pc.Cores, pc.RamGiB, pc.CacheMiB, pc.Sparse, pc.Wsl);
        }
        finally
        {
            foreach (string file in Directory.GetFiles(root)) File.Delete(file);
            Directory.Delete(root);
        }
    }
}
