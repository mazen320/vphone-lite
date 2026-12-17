using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;

namespace Lite
{
    // The launcher calls Check on a worker. Only the short-lived child calls Run.
    public static class VulkanProbe
    {
        const string Unknown = "Vulkan check unavailable. Check your graphics driver.";
        const string Missing = "No Vulkan device detected. Check your graphics driver.";
        const string Extension = "VK_EXT_external_memory_host";
        const string Prefix = "Vulkan detected on ";

        public static string Check()
        {
            try
            {
                var start = new ProcessStartInfo(Assembly.GetExecutingAssembly().Location, "--vulkan-probe") {
                    UseShellExecute = false, CreateNoWindow = true, WorkingDirectory = Environment.SystemDirectory,
                    RedirectStandardOutput = true, StandardOutputEncoding = Encoding.UTF8, RedirectStandardError = true
                };
                // Use the machine's driver discovery, even in a developer shell.
                // This environment belongs only to the probe process.
                foreach (string key in new[] { "VK_DRIVER_FILES", "VK_ICD_FILENAMES", "VK_ADD_DRIVER_FILES",
                    "VK_LAYER_PATH", "VK_ADD_LAYER_PATH", "VK_INSTANCE_LAYERS" })
                    start.EnvironmentVariables.Remove(key);
                using (Process probe = Process.Start(start))
                {
                    var output = probe.StandardOutput.ReadToEndAsync();
                    probe.BeginErrorReadLine();
                    if (!probe.WaitForExit(8000))
                    {
                        probe.Kill();
                        return "Vulkan check timed out. Driver support is unknown.";
                    }
                    if (probe.ExitCode == 2) return Missing;
                    if (probe.ExitCode != 0 || !output.Wait(500)) return Unknown;
                    foreach (string line in output.Result.Split('\n'))
                        if (line.StartsWith(Prefix, StringComparison.Ordinal)) return line.Trim();
                    return "Vulkan device detected. Extension support is unknown.";
                }
            }
            catch { return Unknown; }
        }

        // Resolve loader entry points only from the Windows system Vulkan DLL.
        [DllImport("kernel32.dll", CharSet = CharSet.Unicode)]
        static extern IntPtr LoadLibraryEx(string path, IntPtr file, uint flags);
        [DllImport("kernel32.dll", ExactSpelling = true)]
        static extern IntPtr GetProcAddress(IntPtr module, string name);
        [DllImport("kernel32.dll")] static extern bool FreeLibrary(IntPtr module);

        [StructLayout(LayoutKind.Sequential)]
        struct InstanceInfo
        {
            public uint Type;
            public IntPtr Next;
            public uint Flags;
            public IntPtr Application;
            public uint Layers;
            public IntPtr LayerNames;
            public uint Extensions;
            public IntPtr ExtensionNames;
        }

        delegate int Create(ref InstanceInfo info, IntPtr allocator, out IntPtr instance);
        delegate void Destroy(IntPtr instance, IntPtr allocator);
        delegate int Devices(IntPtr instance, ref uint count, IntPtr devices);
        delegate void Properties(IntPtr device, IntPtr properties);
        delegate int Extensions(IntPtr device, IntPtr layer, ref uint count, IntPtr extensions);

        static T Export<T>(IntPtr module, string name) where T : class
        {
            IntPtr code = GetProcAddress(module, name);
            if (code == IntPtr.Zero) throw new EntryPointNotFoundException();
            return (T)(object)Marshal.GetDelegateForFunctionPointer(code, typeof(T));
        }

        static string FixedName(IntPtr address)
        {
            byte[] bytes = new byte[256];
            Marshal.Copy(address, bytes, 0, bytes.Length);
            int length = Array.IndexOf(bytes, (byte)0);
            return length <= 0 ? "Unnamed adapter" : Regex.Replace(Encoding.UTF8.GetString(bytes, 0, length), @"[\p{C}\s]+", " ").Trim();
        }

        static string Support(IntPtr device, Extensions extensions)
        {
            uint count = 0;
            if (extensions(device, IntPtr.Zero, ref count, IntPtr.Zero) != 0 || count > 8192) return "unknown";
            if (count == 0) return "absent";
            const int stride = 256 + 4; // VkExtensionProperties: name and specVersion
            uint capacity = count;
            IntPtr list = Marshal.AllocHGlobal((int)count * stride);
            try
            {
                if (extensions(device, IntPtr.Zero, ref count, list) != 0 || count > capacity) return "unknown";
                for (int i = 0; i < count; i++)
                    if (FixedName(IntPtr.Add(list, i * stride)) == Extension) return "present";
                return "absent";
            }
            finally { Marshal.FreeHGlobal(list); }
        }

        static int Describe(IntPtr module, IntPtr instance, out string summary)
        {
            summary = Unknown;
            var devices = Export<Devices>(module, "vkEnumeratePhysicalDevices");
            var properties = Export<Properties>(module, "vkGetPhysicalDeviceProperties");
            var extensions = Export<Extensions>(module, "vkEnumerateDeviceExtensionProperties");
            uint count = 0;
            if (devices(instance, ref count, IntPtr.Zero) != 0 || count > 64) return 3;
            if (count == 0) return 2;
            uint capacity = count;
            // VkPhysicalDeviceProperties starts with five 32-bit fields followed by a UTF-8 name.
            // Leave ample room for the remaining UUID, limits and sparse properties.
            IntPtr list = Marshal.AllocHGlobal((int)count * IntPtr.Size);
            IntPtr data = Marshal.AllocHGlobal(4096);
            try
            {
                if (devices(instance, ref count, list) != 0 || count > capacity) return 3;
                if (count == 0) return 2;
                var names = new List<string>();
                for (int i = 0; i < count; i++)
                {
                    IntPtr device = Marshal.ReadIntPtr(list, i * IntPtr.Size);
                    properties(device, data);
                    string name = FixedName(IntPtr.Add(data, 20));
                    if (Marshal.ReadInt32(data, 16) == 4) name += " (software)";
                    names.Add(name + " (" + Extension + " " + Support(device, extensions) + ")");
                }
                summary = Prefix + String.Join(", ", names);
                return 0;
            }
            finally { Marshal.FreeHGlobal(data); Marshal.FreeHGlobal(list); }
        }

        static int Inspect(out string summary)
        {
            summary = Unknown;
            if (IntPtr.Size != 8) return 3;
            string loader = Path.Combine(Environment.SystemDirectory, "vulkan-1.dll");
            if (!File.Exists(loader)) return 2;
            IntPtr module = LoadLibraryEx(loader, IntPtr.Zero, 0x800); // LOAD_LIBRARY_SEARCH_SYSTEM32
            if (module == IntPtr.Zero) return 3;
            try
            {
                var create = Export<Create>(module, "vkCreateInstance");
                var destroy = Export<Destroy>(module, "vkDestroyInstance");
                InstanceInfo info = new InstanceInfo { Type = 1 };
                IntPtr instance;
                int result = create(ref info, IntPtr.Zero, out instance);
                if (result == -9) return 2; // VK_ERROR_INCOMPATIBLE_DRIVER
                if (result != 0 || instance == IntPtr.Zero) return 3;
                try { return Describe(module, instance, out summary); }
                finally { destroy(instance, IntPtr.Zero); }
            }
            finally { FreeLibrary(module); }
        }

        public static int Run()
        {
            int result;
            string message;
            try { result = Inspect(out message); }
            catch { result = 3; message = Unknown; }
            try
            {
                byte[] output = Encoding.UTF8.GetBytes((result == 2 ? Missing : message) + "\n");
                using (Stream stream = Console.OpenStandardOutput()) stream.Write(output, 0, output.Length);
            }
            catch { }
            return result;
        }
    }
}
