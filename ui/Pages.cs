using System;
using System.IO;
using System.Linq;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Media;

namespace Lite {
    internal sealed partial class Launcher {
        static ComboBox Select(string name,string[] items,int value) {
            var box=new ComboBox {ItemsSource=items,SelectedIndex=value,MinHeight=36,Padding=new Thickness(10,6,10,6),
                Background=Brushes.White,Foreground=B(Ink),VerticalContentAlignment=VerticalAlignment.Center};
            AutomationProperties.SetName(box,name);
            return box;
        }
        static string Capacity(int gib) {return gib<0?"Unknown":gib+" GiB";}
        void ComputerHeader() {
            Header("SYSTEM CHECK","This PC","You can open an existing phone without the Linux build environment.",Home);
        }
        internal async void Computer() {
            ComputerHeader();
            int watch=page;
            Add(T("Checking hardware and WSL…",14,Green,true),18);
            var gpu=Task.Run(()=>VulkanProbe.Check());
            var facts=await Task.Run(()=>Checks.Inspect(target??rt.Root));
            var result=await gpu;
            if(watch!=page) return;
            ShowComputer(facts,result);
        }
        internal void ShowComputer(PcInfo info,string result) {
            ComputerHeader();
            Space(16);
            KV("Processor",info.Cpu);
            KV("Graphics",info.Gpu);
            KV("Memory",Capacity(info.RamGiB)+(info.AvailableMiB<0?"":String.Format("   ·   {0:0.0} GiB available",info.AvailableMiB/1024.0)));
            KV("Code cache",Capacity(info.CacheMiB/1024)+"   ·   Automatic");
            KV("Free space",Capacity(info.FreeGiB)+" on "+Path.GetPathRoot(target??rt.Root));
            KV("Builder",info.Wsl);
            Notice(info);
            Banner(result.Replace("Vulkan devices: ","Vulkan on ").Replace("VK_EXT_external_memory_host present","host memory supported").Replace("VK_EXT_external_memory_host absent","host memory unavailable"),!result.Contains("memory_host present"));
            Add(T("This checks driver capabilities. Only a boot test can confirm that the phone renders correctly.",13,Gray),10);
            Add(Btn("Check again",Computer),16);
        }
        void Notice(PcInfo pc) {
            if(pc.RamGiB>0 && pc.RamGiB<16) Banner("The project requires 16 GB of memory or more. This PC falls below that requirement.",true);
            else if(!pc.WslReady) {
                Banner("WSL 2 could not be confirmed. New phone setup needs it. Opening an existing phone works independently.",true);
                Add(Btn("WSL setup instructions  ↗",()=>Open(Repo+"#wsl-setup")),8);
            }
            else if(pc.WslMemoryMiB>=0 && pc.WslMemoryMiB<10240 || pc.WslMemoryMiB<0 && pc.RamGiB>0 && pc.RamGiB<=20) {
                Banner("Setup needs 10 GiB available inside WSL. Your current limit may be too low. Check the WSL memory setting first.",true);
                Add(Btn("Memory instructions  ↗",()=>Open(Repo+"#wsl-setup")),8);
            }
        }
        static string Suggested(string root) {
            var dir=Path.Combine(root,"Phones");
            for(int i=1;i<1000;i++) {
                var trial=Path.Combine(dir,i==1?"Phone":"Phone "+i);
                if(!Directory.Exists(trial) && !File.Exists(trial)) return trial;
            }
            throw new IOException("Choose a different folder.");
        }
        void FolderRow(string label,string path,Action choose) {
            var p=new StackPanel();
            p.Children.Add(T(label,13,Gray));
            var txt=T(path,14,Ink,true);
            txt.TextTrimming=TextTrimming.CharacterEllipsis;txt.TextWrapping=TextWrapping.NoWrap;txt.ToolTip=path;
            p.Children.Add(txt);
            var button=Btn("Change",choose); AutomationProperties.SetName(button,"Change "+label);
            Add(Split(p,button),14);
        }
        internal async void Setup() {
            var current=target??Suggested(rt.Root);
            var builder=String.IsNullOrWhiteSpace(build)?Path.Combine(Path.GetDirectoryName(current),"vphone-lite-wsl"):build;
            Header("NEW PHONE","Set up a phone","Allow a few hours for first setup. You can cancel and return to completed steps later.",Home);
            var box=Add(Select("Phone model",models,model),16);
            box.SelectionChanged+=(s,e)=>{model=box.SelectedIndex;Setup();};
            FolderRow("Phone folder",current,()=>{
                var selected=Pick("Choose an empty folder for the Windows phone.",current);
                if(selected!=null) {if(Directory.GetFileSystemEntries(selected).Length!=0 || selected.Length<=3){Alert("Choose an empty folder below a drive root. Use Open for a phone you already have.");return;}
                    target=selected;Setup();}
            });
            FolderRow("Builder folder for a new WSL environment",builder,()=>{
                var selected=Pick("Choose a parent folder for the dedicated WSL builder.",Path.GetDirectoryName(builder));
                if(selected!=null){build=Path.Combine(selected,"vphone-lite-wsl");Setup();}
            });
            var label=Add(T("Checking space on your drives…",14,Green,true),15);
            int watch=page;
            var vk=Task.Run(()=>VulkanProbe.Check());
            var pc=await Task.Run(()=>Checks.Inspect(current));
            string capability=await vk;
            if(page!=watch) return;
            int need=70;
            try {
                var destination=new DriveInfo(Path.GetPathRoot(current));
                var scratch=new DriveInfo(Path.GetPathRoot(builder));
                if(!destination.IsReady || !scratch.IsReady || destination.DriveType!=DriveType.Fixed || scratch.DriveType!=DriveType.Fixed) {
                    label.Text="Choose connected local fixed drives for both folders.";return;
                }
                if(pc.Sparse && destination.DriveFormat=="NTFS") need=32;
            }
            catch(IOException){label.Text="Reconnect the drive or choose another folder.";return;}
            string disk=Path.GetPathRoot(current), temp=Path.GetPathRoot(builder);
            bool together=string.Equals(temp,disk,StringComparison.OrdinalIgnoreCase);
            label.Text=together?String.Format("First setup estimate   ·   {0} GiB free needed on {1}   ·   {2} free",80+need,disk,Capacity(pc.FreeGiB)):
                String.Format("First setup estimate   ·   {0} GiB on {1} and 80 GiB on {2}",need,disk,temp);
            if(pc.FreeGiB>=0 && pc.FreeGiB<(together?80+need:need)) label.Foreground=B(Amber);
            Add(T("Space is checked again before copying. A larger phone may need more. Reuse the same builder folder on later runs.",13,Gray),5);
            if(!capability.Contains("memory_host present"))Banner("Vulkan support could not be confirmed. Check your graphics driver before starting a large download.",true);
            Notice(pc);
            string gb=new[]{"13.5","14","13"}[model];
            Add(T("Setup downloads about "+gb+" GB from Apple, plus Ubuntu, tools"+(rt.Installed?".":" and the 78.4 MiB runtime.")+" It creates a dedicated WSL 2 environment.",13,Gray),14);
            var start=Add(Btn("Start setup",()=>{
                Save("setup",current,builder,model.ToString());target=current;build=builder;
                Operate("make",target,0);
            },true),14);
            start.IsEnabled=pc.RamGiB<0 || pc.RamGiB>=16;
            if(target!=null || build!=null && !File.Exists(Setting("builder"))) Add(Btn("Reset selection",()=>{target=null;build=null;model=0;Save("setup");LoadChoices();Home();}),8);
        }
        internal async void Review(string path) {
            Header("PHONE FOLDER","Start your phone","Checking the files and available memory…",Home);
            int watch=page;
            var error=await Task.Run(()=>Checks.CheckPhone(path));
            if(watch!=page)return;
            if(!String.IsNullOrEmpty(error)){
                Header("PHONE FOLDER","Check the folder",error,Home);
                Add(T(path,14,Gray),15);
                Add(Btn("Choose another folder",PickPhone,true),18);
                return;
            }
            var pc=await Task.Run(()=>Checks.Inspect(path,false));
            long n=await Task.Run(()=>Checks.SizeOnDisk(Path.Combine(path,"Disk.img")));
            if(watch!=page)return;
            ShowReady(path,pc,n);
        }
        internal void ShowReady(string path,PcInfo pc,long bytes) {
            Header("PHONE FOLDER","Ready to launch",path,Home);
            Space(6);
            KV("Phone","8 GiB RAM"+(pc.InheritedGuestLimit>0?"   ·   "+pc.InheritedGuestLimit+" CPUs":"")+
                (bytes<0?"":String.Format("   ·   {0:0.0} GiB on disk",bytes/1073741824.0)));
            KV("Graphics",pc.Gpu);
            Add(T("Translation cache",13,Gray,true),16);
            var profile=Add(Select("Translation cache",new []{
                "Automatic   ·   Up to "+pc.CacheMiB/1024+" GiB for this session",
                "Low memory   ·   2 GiB","Original   ·   Let vphone choose"},mode),6);
            profile.SelectionChanged+=(s,e)=>mode=profile.SelectedIndex;
            CheckBox branch=null, locality=null;
            if(pc.LargeCacheMask!=0) {
                localCpu=graphics!=2 && (cpuChoice ?? Checks.PreferLargeCache(pc));
                locality=Add(new CheckBox{Content=pc.LocalGuestLimit==6?
                    "Use six guest CPUs on the cores with more L3 cache":
                    "Keep the phone on the CPU cores with more L3 cache",
                    ToolTip="Keep the emulator on one cache group. With six physical cores in that group, the phone uses six guest CPUs.",
                    IsChecked=localCpu,IsEnabled=graphics!=2},10);
                locality.Click+=(s,e)=>cpuChoice=localCpu=locality.IsChecked==true;
            } else localCpu=false;
            if(rt.HasNative){
                branch=Add(new CheckBox{Content="Try experimental ARM branch optimization",IsChecked=branches,IsEnabled=graphics!=2},10);
                branch.Click+=(s,e)=>branches=branch.IsChecked==true;
            } else Add(T("A smaller cache saves memory and can slow app switching.",13,Gray),7);
            Add(T("Graphics mode",13,Gray,true),14);
            var renderer=Add(Select("Graphics mode",new []{
                "Standard   ·   Device defaults",
                "Extended cache   ·   Try for repeated stutters",
                "Safe graphics   ·   Driver compatibility"},graphics),6);
            string[] tips={
                "Uses the renderer’s standard cache and driver checks.",
                rt.HasNative?"Tries a larger pipeline and shader cache. Uses extra memory.":"Keeps up to 512 released pipelines for reuse. Uses more memory.",
                "Uses memory copies and disables selected graphics features. This can reduce speed."};
            var hint=Add(T(tips[graphics],13,Gray),6);
            renderer.SelectionChanged+=(s,e)=>{
                if(renderer.SelectedIndex<0)return;
                graphics=renderer.SelectedIndex;
                hint.Text=tips[graphics];
                if(locality!=null) {
                    locality.IsEnabled=graphics!=2;
                    locality.IsChecked=localCpu=graphics!=2 && (cpuChoice ?? Checks.PreferLargeCache(pc));
                }
                if(branch!=null) {
                    branch.IsEnabled=graphics!=2;
                    if(graphics==2)branch.IsChecked=branches=false;
                }
            };
            var check=Add(new CheckBox{Content="Show frame rates in this launcher",IsChecked=statistics,VerticalContentAlignment=VerticalAlignment.Center},14);
            check.Click+=(s,e)=>statistics=check.IsChecked==true;
            if(pc.CommitFreeMiB>=0 && pc.CommitFreeMiB<12288) Banner("Memory is tight. Close other applications before launching.",true);
            Add(Btn(rt.Installed?"Launch phone":"Download runtime (78.4 MiB) and launch",()=>Operate("launch",path,mode==2?0:mode==1?2048:pc.CacheMiB),true),16);
        }
    }
}
