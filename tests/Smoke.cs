using System;
using System.IO;
using System.Linq;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Threading;

namespace Lite {
    internal class Smoke {
        static void Expect(bool pass,string name) { if(!pass)throw new Exception(name); }
        static void CheckMemoryAdvice() {
            var pc=new PcInfo {CacheMiB=4096,OriginalCacheMiB=8192};
            Expect(Checks.MemoryAdvice(pc,pc.CacheMiB,false)==null,"Missing readings should be quiet");
            Expect(Checks.ProfileEstimateMiB(pc,0,false)==24576 && Checks.ProfileEstimateMiB(pc,4096,false)==17408 &&
                Checks.ProfileEstimateMiB(pc,0,true)==9728,"Memory estimates must track the selected profile");
            pc.CommitFreeMiB=12000;
            string warning=Checks.MemoryAdvice(pc,2048,false);
            Expect(warning.Contains("commit") && warning.Contains("Close unused apps"),"Unknown RAM cannot confirm a smaller profile");
            pc.AvailableMiB=12000; pc.CommitFreeMiB=-1;
            warning=Checks.MemoryAdvice(pc,2048,false);
            Expect(warning.Contains("RAM") && warning.Contains("Close unused apps"),"Unknown commit cannot confirm a smaller profile");
            pc.AvailableMiB=13824; pc.CommitFreeMiB=18000;
            Expect(Checks.MemoryAdvice(pc,pc.CacheMiB,false).Contains("8 GiB phone with a 2 GiB cache"),"Keep 8 GiB when a smaller cache fits");
            Expect(Checks.MemoryAdvice(pc,2048,false)==null,"Low memory profile fits exactly");
            pc.AvailableMiB=18000;
            Expect(Checks.MemoryAdvice(pc,pc.CacheMiB,false)==null && Checks.MemoryAdvice(pc,0,false).Contains("8 GiB phone with a 2 GiB cache"),
                "Original and Automatic have different cache estimates");
            pc.CommitFreeMiB=9728;
            warning=Checks.MemoryAdvice(pc,2048,false);
            Expect(warning.Contains("commit") && warning.Contains("4 GiB phone"),"Smaller profile fits exact commit boundary");
            pc.CommitFreeMiB--; pc.AvailableMiB=12000;
            warning=Checks.MemoryAdvice(pc,2048,false);
            Expect(warning.Contains("RAM") && warning.Contains("commit") && warning.Contains("Close unused apps"),"Both limits tight");
            warning=Checks.MemoryAdvice(pc,2048,true);
            Expect(!warning.Contains("RAM") && warning.Contains("commit") && warning.Contains("Close unused apps"),"Smaller profile still tight");
        }

        // Opt in only on a clean runner. Invoke the pinned launch script with a
        // stand-in executable, no phone window, and a temporary roaming profile.
        static void LaunchCheck(Runtime rt) {
            var folder=Path.Combine(rt.Root,"Test phone");
            Directory.CreateDirectory(folder);
            foreach (string name in new[]{"Disk.img","nvram.bin","AVPBooter.vresearch1.bin","AVPSEPBooter.vresearch1.bin"})
                File.WriteAllBytes(Path.Combine(folder,name),new byte[]{0});
            File.WriteAllText(Path.Combine(folder,"config.plist"),"<plist><dict><key>diskImage</key><string>Disk.img</string></dict></plist>");
            File.WriteAllText(Path.Combine(folder,"ecid"),"123");
            Expect(Checks.CheckPhone(folder)==null,"Fixture validation");
            var capture=Path.Combine(rt.Root,"args.txt");
            string previous=Environment.GetEnvironmentVariable("APPDATA");
            try {
                Environment.SetEnvironmentVariable("APPDATA",rt.Root);
                Environment.SetEnvironmentVariable("LITE_TEST_CAPTURE",capture);
                var exe=System.Reflection.Assembly.GetExecutingAssembly().Location;
                var pc=new PcInfo {RamGiB=16,AvailableMiB=14000,CommitFreeMiB=24000};
                var reviewed=MemoryPlan.Select(pc,MemoryChoice.Automatic);
                pc.AvailableMiB=11000;
                var final=reviewed.Recheck(pc);
                var args=rt.StartArgs(folder,true,4,final.SmallPhone)+" -NoBar -Qemu "+Runtime.Quote(exe);
                Runtime.Run(Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"),args,rt.Home,final.CacheMiB,delegate{},new LaunchSettings(2,true));
                Expect(SpinWait.SpinUntil(()=>File.Exists(capture),10000),"Missing QEMU command capture");
                string[] lines=File.ReadAllLines(capture);
                Expect(lines.Contains("tcg,tb-size=2048"),"Cache size did not reach the launch command");
                Expect(lines.Contains("4,maxcpus=5"),"CPU count did not reach QEMU");
                int memory=Array.IndexOf(lines,"-m");
                Expect(memory>=0 && lines[memory+1]=="4G" && lines.Contains("memory-backend-ram,id=ram0,size=4G,share=on"),
                    "Guest RAM and graphics memory backend disagree");
                Expect(lines.Contains("copy"),"Safe graphics did not reach the launch command");
                Expect(lines.Contains("stats=1"),"Frame stats did not reach the launch command");
                Expect(lines.Contains(folder.Replace('\\','/')+"/AVPBooter.vresearch1.bin"),"Wrong ROM path");
                Console.WriteLine("Verified upstream launch arguments with synthetic files and a recording executable");
            } finally {
                Environment.SetEnvironmentVariable("APPDATA",previous);
                Environment.SetEnvironmentVariable("LITE_TEST_CAPTURE",null);
            }
        }
        static void Render(Launcher app,string name,int w,int h) {
            var root=(Grid)app.Win.Content;
            root.Measure(new Size(w,h));root.Arrange(new Rect(0,0,w,h));root.UpdateLayout();
            var output=new RenderTargetBitmap(w,h,96,96,PixelFormats.Pbgra32);
            output.Render(root);
            var png=new PngBitmapEncoder();png.Frames.Add(BitmapFrame.Create(output));
            using(var file=File.Create(".build/"+name+".png"))png.Save(file);
            var scroll=(ScrollViewer)app.Win.FindName("Scroll");
            Expect(scroll.ExtentWidth <= scroll.ViewportWidth+1,"Unexpected horizontal overflow");
            Console.WriteLine("Rendered {0} {1} x {2}",name,w,h);
        }
        [STAThread] public static int Main(string[] args) {
            // The real control window can outlive its launch script and keep
            // the inherited output handles open. Reproduce this without a VM.
            if(args.Length==2 && args[0]=="--hold-output") {
                Console.WriteLine("child ready");
                bool released=SpinWait.SpinUntil(()=>File.Exists(args[1]),7000);
                File.WriteAllText(args[1]+".tmp",released?"released":"timed out");
                File.Move(args[1]+".tmp",args[1]+".done");
                return 0;
            }
            if(args.Length==2 && args[0]=="--pass-output") {
                var child=new System.Diagnostics.ProcessStartInfo(
                    System.Reflection.Assembly.GetExecutingAssembly().Location,
                    "--hold-output "+Runtime.Quote(args[1])) {
                    UseShellExecute=false, CreateNoWindow=true, RedirectStandardInput=true
                };
                using(var p=System.Diagnostics.Process.Start(child))p.StandardInput.Close();
                return 0;
            }
            var capture=Environment.GetEnvironmentVariable("LITE_TEST_CAPTURE");
            if(!string.IsNullOrEmpty(capture) && args.Length>1 && args[0]=="-M") {
                File.WriteAllLines(capture+".tmp",args.Concat(new []{Environment.GetEnvironmentVariable("VPHONE_HOST_MEMORY"),
                    "stats="+Environment.GetEnvironmentVariable("REIMS_VGPU_STATS")}));
                File.Move(capture+".tmp",capture);
                return 0;
            }
            if(args.Length==1 && args[0]=="--vulkan-probe") return VulkanProbe.Run();
            string root=Path.Combine(Directory.GetCurrentDirectory(),".build","test space "+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try {
                var rt=new Runtime(root,args[0]);
                string release=Path.Combine(root,"release-child");
                Runtime.Run(System.Reflection.Assembly.GetExecutingAssembly().Location,
                    "--pass-output "+Runtime.Quote(release),root,0,delegate{},new LaunchSettings(0,false));
                File.WriteAllText(release,"");
                Expect(SpinWait.SpinUntil(()=>File.Exists(release+".done"),10000),"Missing inherited-output child");
                Expect(File.ReadAllText(release+".done")=="released","Launch waited for a long-lived control window");
                var start=new System.Diagnostics.ProcessStartInfo {UseShellExecute=false};
                start.EnvironmentVariables.Clear();
                new LaunchSettings(2,false).Apply(start);
                Expect(start.EnvironmentVariables.Count==0,"Safe mode defaults");
                new LaunchSettings(1,true).Apply(start);
                Expect(start.EnvironmentVariables["M2V_KEPT_PIPELINES"]=="512" && start.EnvironmentVariables["REIMS_VGPU_STATS"]=="1","Graphics settings");
                start.EnvironmentVariables["M2V_KEPT_PIPELINES"]="64";
                new LaunchSettings(1,false).Apply(start);
                Expect(start.EnvironmentVariables["M2V_KEPT_PIPELINES"]=="64","Explicit user choice");
                start.EnvironmentVariables["VPHONE_FLAGS"]="1";
                var native=new LaunchSettings(1,true,Translator.CompactBranches,true);
                native.Apply(start);
                Expect(native.Native && start.EnvironmentVariables["VPHONE_CREATION_CACHE"]=="1024" &&
                    start.EnvironmentVariables["VPHONE_LITE_SPLIT_CC"]=="1" && !start.EnvironmentVariables.ContainsKey("VPHONE_FLAGS"),"Native switch isolation");
                Expect(!new LaunchSettings(2,true,Translator.CompactBranches,true).Native &&
                    !new LaunchSettings(1,true,Translator.CompactBranches,false).Native &&
                    !new LaunchSettings(1,true,Translator.Original,true).Native,"Stock fallback");
                Expect(!new LaunchSettings(2,true,Translator.Compact,true,true).LocalCpu &&
                    new LaunchSettings(0,false,Translator.Original,false,true).LocalCpu,"Safe mode restores Windows scheduling");
                start.EnvironmentVariables["VPHONE_LITE_TLB_INDEX"]="1";
                start.EnvironmentVariables["VPHONE_LITE_DISPATCH"]="1";
                var compact=new LaunchSettings(0,false,Translator.Compact,true);
                compact.Apply(start);
                Expect(compact.Native && !compact.Metadata && !compact.Branches &&
                    !start.EnvironmentVariables.ContainsKey("VPHONE_LITE_DISPATCH") &&
                    !start.EnvironmentVariables.ContainsKey("VPHONE_LITE_SPLIT_CC") &&
                    !start.EnvironmentVariables.ContainsKey("VPHONE_CREATION_CACHE"),"Compact engine isolation");
                new LaunchSettings(1,false,Translator.Compact,true).Apply(start);
                Expect(!start.EnvironmentVariables.ContainsKey("VPHONE_LITE_TLB_INDEX") &&
                    !start.EnvironmentVariables.ContainsKey("VPHONE_LITE_SPLIT_CC"),"Unselected experiments leaked into graphics comparison");
                var calls=new LaunchSettings(0,false,Translator.CompactDispatch,true);
                calls.Apply(start);
                Expect(calls.Native && calls.Dispatch && !calls.Metadata && !calls.Branches &&
                    start.EnvironmentVariables["VPHONE_LITE_DISPATCH"]=="1" &&
                    !start.EnvironmentVariables.ContainsKey("VPHONE_CREATION_CACHE"),"Call cache isolation");
                new LaunchSettings(2,false,Translator.CompactDispatch,true).Apply(start);
                Expect(!start.EnvironmentVariables.ContainsKey("VPHONE_LITE_DISPATCH"),"Safe mode retained call cache");
                if(rt.HasNative) {
                    Expect(File.Exists(rt.NativePath()),"Native checksum");
                    var altered=new Runtime(root,root);
                    var dir=Directory.CreateDirectory(Path.Combine(root,"native"));
                    File.WriteAllText(Path.Combine(dir.FullName,"qemu-system-aarch64.exe"),"changed");
                    try{altered.NativePath();throw new Exception("Accepted modified emulator");}catch(InvalidDataException){}
                }
                string stats="reims-vgpu stats: port 0: guest 61.5/s, max gap 32.2 ms; window 59.0/s, max gap 40.1 ms; window GPU -";
                Expect(Launcher.FrameSummary(stats)==null,"Incomplete line");
                var frame=Launcher.FrameSummary(stats+"\nreims-vgpu stats: port 0: guest 1.");
                Expect(frame.Contains("61.5 fps")&&frame.Contains("59.0 fps")&&frame.Contains("40.1 ms"),"Frame data");
                var app=new Application();
                var l=new Launcher(rt);
                var pc=new PcInfo { Cpu="8 performance cores",Gpu="Vulkan graphics",RamGiB=32,
                    AvailableMiB=18000,CacheMiB=4096,FreeGiB=180,Sparse=true,Wsl="WSL 2",WslReady=true };
                Render(l,"welcome",886,559);
                Render(l,"compact",710,475);
                Expect(!l.RecentPhones().Any(),"Fresh install should not list a phone");
                string last=Path.Combine(root,"Previous phone");
                Directory.CreateDirectory(last);
                File.WriteAllText(Path.Combine(last,"keep.txt"),"keep");
                File.WriteAllText(Path.Combine(root,"phone.txt"),last);
                var saved=new Launcher(rt);
                Expect(saved.RecentPhones().SequenceEqual(new[]{last}),"Legacy phone setting");
                saved.RememberPhone(last.ToUpperInvariant()+"\\");
                saved.RememberPhone(@"D:\Phones\Work");
                saved.RememberPhone("relative");
                Expect(saved.RecentPhones().Length==2,"Deduplicate valid recent phones");
                saved.Home();
                Render(saved,"recents",886,559);
                Render(saved,"recents-narrow",710,475);
                saved.ForgetPhone(last);
                Expect(File.ReadAllText(Path.Combine(last,"keep.txt"))=="keep","Removing a shortcut affected phone data");
                for(int i=0;i<7;++i)saved.RememberPhone(@"D:\Offline\Device "+i);
                var restored=new Launcher(rt);
                var recent=restored.RecentPhones();
                Expect(recent.SequenceEqual(Enumerable.Range(1,6).Reverse().Select(i=>@"D:\Offline\Device "+i)),
                    "List must restore six distinct phones, newest first");
                foreach(string folder in recent)restored.ForgetPhone(folder);
                Expect(!new Launcher(rt).RecentPhones().Any(),"Removed phones reappeared");
                Expect(Launcher.SavedFolder(@"D:\my phone") && !Launcher.SavedFolder(@"D:\") && !Launcher.SavedFolder(@"D:\foo\..\") && !Launcher.SavedFolder("relative"),"Remembered folder validation");
                l.ShowComputer(pc,"Vulkan detected on test adapter (VK_EXT_external_memory_host present)");
                Render(l,"computer",932,645);
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch",932,645);
                pc.LargeCacheMask=65535;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch-cache",932,645);
                pc.LocalGuestLimit=6;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch-six",932,645);
                pc.LargeCacheMask=0; pc.LocalGuestLimit=0; pc.InheritedGuestLimit=4;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch-restricted",932,645);
                var body=(StackPanel)l.Win.FindName("Body");
                CheckMemoryAdvice();
                Expect(Runtime.ReopenedWindow("vphone-windows is already running; its window was gone and has been opened again.") &&
                    !Runtime.ReopenedWindow("vphone-windows is already running. Stop it with the Shut down button.") &&
                    !Runtime.ReopenedWindow(""),"Distinguish a recovered window from a fresh launch or failure");
                var notice=(ContentControl)l.Win.FindName("LaunchNotice");
                Func<string> memoryWarning=()=>{
                    var banner=notice.Content as Border;
                    return banner==null || banner.Visibility!=Visibility.Visible ? "" : ((TextBlock)banner.Child).Text;
                };
                Expect(memoryWarning()=="","Unexpected warning with enough RAM and unknown commit");
                pc.RamGiB=16; pc.AvailableMiB=12000; pc.CommitFreeMiB=22000; pc.CacheMiB=2048;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch-low-memory",932,645);
                Expect(memoryWarning()=="","Automatic small phone should fit");
                Func<bool> fourGiB=()=>body.Children.OfType<Border>().Select(b=>b.Child).OfType<DockPanel>()
                    .SelectMany(row=>row.Children.OfType<TextBlock>()).Any(t=>t.Text.StartsWith("4 GiB RAM"));
                Expect(fourGiB(),"Automatic must disclose a smaller phone before launch");
                var action=(ContentControl)l.Win.FindName("Primary");
                var choices=body.Children.OfType<DockPanel>().SelectMany(row=>row.Children.OfType<ComboBox>()).ToArray();
                Expect(choices.Length==(rt.HasNative?3:2),"CPU selector availability");
                Expect(choices[0].SelectedIndex==0 && choices[0].SelectedItem.ToString().Contains("4 GiB"),
                    "Automatic should display the adjusted size");
                choices[0].SelectedIndex=1;
                Expect(!fourGiB() && memoryWarning().Contains("4 GiB phone"),"Keep an explicit 8 GiB guest and advise on the smaller phone");
                choices[0].SelectedIndex=3;
                Expect(memoryWarning()=="","Stale warning after selecting smaller phone");
                Expect(fourGiB(),"Stale phone memory");
                Render(l,"launch-four-gib",932,645);
                choices[0].SelectedIndex=0;
                Expect(fourGiB() && memoryWarning()=="","Returning to Automatic should restore the smaller size");
                pc.AvailableMiB=9000;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Expect(fourGiB() && memoryWarning().Contains("Close unused apps"),"Warn even on a smaller guest when necessary");
                Expect(((Button)action.Content).IsEnabled,"Memory warning blocked launch");
                var warned=body.Children.OfType<DockPanel>().SelectMany(row=>row.Children.OfType<ComboBox>()).First();
                var help=System.Windows.Automation.AutomationProperties.GetHelpText(warned);
                Expect(help.Contains("Available RAM") && help.Contains("Windows commit") && help.Contains("Close unused apps"),
                    "Memory warning and readings missing from accessible help");
                Render(l,"launch-very-low",710,475);
                var paused=new PcInfo {RamGiB=16,AvailableMiB=9000,CommitFreeMiB=9727};
                var pausedPlan=MemoryPlan.Select(paused,MemoryChoice.Automatic);
                l.ShowMemoryPause(@"D:\Phones\iPhone 16",paused,pausedPlan);
                Render(l,"launch-memory-recheck",710,475);
                var pauseValues=body.Children.OfType<Border>().Select(b=>b.Child).OfType<DockPanel>()
                    .SelectMany(row=>row.Children.OfType<TextBlock>()).Select(t=>t.Text).ToArray();
                Expect(pauseValues.Any(t=>t.Contains("728 MiB below estimate")) &&
                    pauseValues.Any(t=>t.Contains("1 MiB below estimate")),"Show both launch shortfalls in MiB");
                var pauseOptions=((StackPanel)action.Content).Children.OfType<Button>().ToArray();
                Expect(pauseOptions.Length==2 && pauseOptions[0].Content.ToString()=="Launch anyway" &&
                    pauseOptions[1].Content.ToString()=="Recheck and launch","Launch alternatives missing");
                var pauseBack=(Button)l.Win.FindName("Back");
                Expect(pauseBack.Visibility==Visibility.Visible && pauseBack.IsEnabled,"Leave memory review without launching");
                foreach(var option in pauseOptions) {
                    var area=option.TransformToAncestor((Grid)l.Win.Content).TransformBounds(new Rect(option.RenderSize));
                    Expect(option.IsEnabled && area.Width>=100 && area.Right<=710 && area.Bottom<=475,
                        "Launch options must remain accessible at the minimum size");
                }
                paused.AvailableMiB=-1;
                l.ShowMemoryPause(@"D:\Phones\iPhone 16",paused,pausedPlan);
                Expect(body.Children.OfType<Border>().Select(b=>b.Child).OfType<DockPanel>()
                    .SelectMany(row=>row.Children.OfType<TextBlock>()).Any(t=>t.Text=="Unknown"),
                    "Missing readings must not display a false deficit");
                Expect(body.Children.OfType<TextBlock>().Any(t=>t.Text=="Memory is low"),
                    "A known commit shortfall still warns when RAM is unknown");
                paused.CommitFreeMiB=-1;
                l.ShowMemoryPause(@"D:\Phones\iPhone 16",paused,pausedPlan);
                Render(l,"launch-memory-unknown",710,475);
                Expect(body.Children.OfType<TextBlock>().Any(t=>t.Text=="Memory check incomplete"),
                    "A failed retry must not imply Windows reported low memory");
                pc.RamGiB=32; pc.AvailableMiB=12000;
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Expect(!fourGiB() && memoryWarning().Contains("4 GiB phone"),"Larger PCs retain the usual guest and warning");
                choices=body.Children.OfType<DockPanel>().SelectMany(row=>row.Children.OfType<ComboBox>()).ToArray();
                if(rt.HasNative){
                    var cpu=choices[1]; var graphics=choices[2];
                    Expect(cpu.SelectedIndex==0,"Start on original translator");
                    cpu.SelectedIndex=1;
                    Render(l,"launch-compact",932,645);
                    var scroll=(ScrollViewer)l.Win.FindName("Scroll");
                    Expect(scroll.ScrollableHeight<1,"Launch settings unexpectedly clipped");
                    Render(l,"launch-compact-narrow",710,475);
                    var bounds=action.TransformToAncestor((Grid)l.Win.Content).TransformBounds(new Rect(action.RenderSize));
                    Expect(bounds.Width>120 && bounds.Height>30 && bounds.Bottom<=475 && bounds.Right<=710,
                        "Launch action must stay visible on a small display");
                    cpu.SelectedIndex=3;
                    Expect(cpu.SelectedIndex==3,"Missing call cache experiment");
                    graphics.SelectedIndex=2;
                    Expect(!cpu.IsEnabled && cpu.SelectedIndex==0,"Safe mode left custom translator active");
                    graphics.SelectedIndex=0;
                    Expect(cpu.IsEnabled && cpu.SelectedIndex==0,"Safe mode restored a previous experiment");
                }
                l.RuntimePage();Render(l,"runtime",932,645);
                Expect(rt.StartArgs(@"C:\a b\foo",true).EndsWith(" -VM \"C:\\a b\\foo\" -Safe"),"Quoted path");
                Expect(rt.StartArgs(@"C:\a b\foo",false,6).EndsWith(" -VM \"C:\\a b\\foo\" -Smp 6"),"Six-core CPU budget");
                Expect(rt.StartArgs(@"C:\a b\foo",true,4).EndsWith(" -Safe -Smp 4"),"Restricted safe launch");
                Expect(rt.StartArgs(@"C:\a b\foo",false,0,true).EndsWith(" -Mem 4G"),"Explicit smaller guest");
                Expect(!rt.StartArgs(@"C:\a b\foo",false).Contains(" -Mem "),"Default guest memory changed");
                Expect(!rt.StartArgs(@"C:\foo",false).Contains("-Smp"),"Keep upstream guest count");
                bool invalidCount=false;
                try {rt.StartArgs(@"C:\foo",false,1);} catch(ArgumentOutOfRangeException){invalidCount=true;}
                Expect(invalidCount,"Invalid guest CPU budget rejected");
                Expect(Launcher.Latest("STEP old\nSomething else\nSTEP new\n","STEP ")=="STEP new","Latest setup progress");
                string phases="PROGRESS old\nSTEP 5/6 New\n\x1b[1;34m==>\x1b[0m ▶ restore\nsome unrelated line\n";
                Expect(Launcher.SetupDetail(phases).StartsWith("Restoring iOS"),"Linux restore progress");
                Expect(Launcher.SetupDetail(phases+"STEP 6/6 Copy\nPROGRESS Copying\n")=="Copying","Maker step changed");
                Expect(Launcher.SetupDetail("Sealing System Volume (77)\r\n").StartsWith("Sealing"),"Volume progress");
                Expect(Launcher.SetupDetail("Restoring image (13)\nWARN restore attempt 1 of 3 failed\n").Contains("2 of 3"),"Restore retry");
                Expect(Launcher.SetupDetail("unknown\n")==null,"Skip unrelated log output");
                Expect(!rt.Installed,"unexpected existing runtime");
                File.WriteAllText(Path.Combine(root,"bad.bin"),"bad");
                try{rt.Ensure(Path.Combine(root,"bad.bin"),delegate{},CancellationToken.None);throw new Exception("Invalid installer accepted");}catch(InvalidDataException){}
                Expect(!rt.Installed,"invalid runtime persisted");
                if(args.Length>1) {
                    rt.Ensure(args[1]=="--download"?null:args[1],delegate(string text,int pct){ if(pct<0)Console.WriteLine(text); },CancellationToken.None);
                    Expect(rt.Installed,"Missing extracted runtime");
                    rt.Ensure(null,delegate{},CancellationToken.None);
                    var files=Directory.GetFiles(rt.Home,"*",SearchOption.AllDirectories);
                    long size=files.Sum(file=>new FileInfo(file).Length);
                    Console.WriteLine("Verified {0} files / {1} bytes",files.Length,size);
                    Expect(files.Length==195 && size==180628714,"Unexpected runtime size");
                    if(args.Length==3 && args[2]=="--launch-check") LaunchCheck(rt);
                    File.AppendAllText(Path.Combine(rt.Home,"vphone.ps1")," ");
                    bool rejected=false;
                    try{rt.Ensure(null,delegate{},CancellationToken.None);}catch(IOException){rejected=true;}
                    Expect(rejected,"A modified runtime should not be accepted");
                }
                app.Shutdown();return 0;
            }catch(Exception e){Console.Error.WriteLine(e);return 1;}
            finally { Directory.Delete(root,true); }
        }
    }
}
