using System;
using Lite;

public static class VulkanTest
{
    public static int Main(string[] args)
    {
        const string fixture = "VPHONE_LITE_TEST_PROBE_EXIT";
        if (args.Length == 1 && args[0] == "--vulkan-probe")
        {
            string code = Environment.GetEnvironmentVariable(fixture);
            if (code == "2") return 2;
            if (code == "3") return 3;
            return VulkanProbe.Run();
        }
        // Simulate an unavailable loader and a driver error in child processes.
        Environment.SetEnvironmentVariable(fixture, "2");
        if (!VulkanProbe.Check().StartsWith("No Vulkan device")) return 1;
        Environment.SetEnvironmentVariable(fixture, "3");
        if (!VulkanProbe.Check().StartsWith("Vulkan check unavailable")) return 1;
        Environment.SetEnvironmentVariable(fixture, null);
        string value = VulkanProbe.Check();
        Console.WriteLine(value);
        if (String.IsNullOrWhiteSpace(value) || value.IndexOfAny(new[] {'\n', '\r'}) >= 0) return 1;
        if (value.StartsWith("Vulkan detected on ") && !value.Contains("VK_EXT_external_memory_host")) return 1;
        return 0;
    }
}
