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
                VerticalContentAlignment=VerticalAlignment.Center};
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
            Add(T("Checking hardware and WSL…",14,Accent,true),18);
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
            var plan=MemoryPlan.Select(info,MemoryChoice.Automatic);
            KV("Automatic",(plan.SmallPhone?"4 GiB phone (test)":"8 GiB phone")+"   ·   "+plan.CacheMiB/1024+" GiB cache");
            KV("Free space",Capacity(info.FreeGiB)+" on "+Path.GetPathRoot(target??rt.Root));
            KV("Builder",info.Wsl);
            Notice(info);
            Banner(result.Replace("Vulkan devices: ","Vulkan on ").Replace("VK_EXT_external_memory_host present","host memory supported").Replace("VK_EXT_external_memory_host absent","host memory unavailable"),!result.Contains("memory_host present"));
            Add(T("This checks driver capabilities. Only a boot test can confirm that the phone renders correctly.",13,Gray),10);
            Primary("Check again",Computer,"\uE72C");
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
            var label=Add(T("Checking space on your drives…",14,Accent,true),15);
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
            var start=Primary("Start setup",()=>{
                Save("setup",current,builder,model.ToString());target=current;build=builder;
                Operate("make",target);
            },"\uE896");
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
        ComboBox LaunchChoice(string name,string[] items,int selected,int space) {
            var row=Add(new DockPanel(),space);
            var label=T(name,13,Gray,true);
            label.Width=120; label.VerticalAlignment=VerticalAlignment.Center;
            row.Children.Add(label);
            var box=Select(name,items,selected);
            row.Children.Add(box);
            return box;
        }
        static string MemoryReading(int available,int budget) {
            if(available<0)return "Unknown";
            string value=available.ToString("N0")+" MiB";
            return available>=budget?value:value+"   ·   "+(budget-available).ToString("N0")+" MiB below estimate";
        }
        internal void ShowMemoryPause(string path,PcInfo pc,MemoryPlan plan) {
            int budget=Checks.ProfileEstimateMiB(pc,plan.CacheMiB,plan.SmallPhone);
            bool low=Checks.BelowBudget(pc,budget);
            Header("PHONE FOLDER",low?"Memory is low":"Memory check incomplete",
                low?"The phone hasn’t started. Close unused apps, then recheck.":
                    "The phone hasn’t started. Windows couldn’t report both memory readings. Try again.",()=>Review(path));
            Space(8);
            KV("Automatic",(plan.SmallPhone?"4 GiB phone (test)":"8 GiB phone")+"   ·   "+plan.CacheMiB/1024+" GiB cache");
            KV("Launch estimate",budget.ToString("N0")+" MiB");
            KV("Available RAM",MemoryReading(pc.AvailableMiB,budget));
            KV("Free commit",MemoryReading(pc.CommitFreeMiB,budget));
            Add(T("Free commit is how much memory Windows can still reserve across RAM and the paging file.",13,Gray),8);
            Banner("Launching now may slow Windows or fail to start the phone.",true);
            // Both actions revalidate the runtime and carry forward the reduced plan.
            // The override is local to this attempt, never saved as a preference.
            var options=new StackPanel{Orientation=Orientation.Horizontal};
            var proceed=Btn("Launch anyway",()=>Operate("launch",path,plan,launchAnyway:true));
            proceed.Margin=new Thickness(0,0,10,0);
            options.Children.Add(proceed);
            options.Children.Add(Btn("Recheck and launch",()=>Operate("launch",path,plan,rechecking:true),true));
            primary.Content=options;
        }
        internal void ShowReady(string path,PcInfo pc,long bytes) {
            Header("PHONE FOLDER","Launch phone",path,Home);
            Space(6);
            string details=(pc.InheritedGuestLimit>0?"   ·   "+pc.InheritedGuestLimit+" CPUs":"")+
                (bytes<0?"":String.Format("   ·   {0:0.0} GiB on disk",bytes/1073741824.0));
            var phoneInfo=KV("Phone","");
            KV("Graphics",pc.Gpu);
            var automatic=MemoryPlan.Select(pc,MemoryChoice.Automatic);
            var profile=LaunchChoice("Memory profile",new []{
                automatic.SmallPhone?"Automatic   ·   4 GiB phone (test)":"Automatic   ·   Up to "+automatic.CacheMiB/1024+" GiB cache",
                "8 GiB phone   ·   2 GiB cache","Original   ·   Let vphone choose",
                "4 GiB phone   ·   2 GiB cache (test)"},(int)memoryChoice,14);
            const string profileHint="On a 16 GB PC, Automatic can reduce phone memory before launch. Apps may reload sooner with 4 GiB.";
            CheckBox locality=null;
            ComboBox cpu=null;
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
                cpu=LaunchChoice("CPU translator",new []{
                    "Original   ·   vphone-windows",
                    "Compact   ·   Saves memory",
                    "Compact   ·   Test ARM branches",
                    "Compact   ·   Test call cache"},(int)translator,10);
                cpu.ToolTip="Compact uses smaller records for translated code. The call cache also remembers recent branch destinations. All compact modes are experimental.";
                cpu.IsEnabled=graphics!=2;
            }
            var memoryHint=rt.HasNative?null:Add(T("",13,Gray),7);
            var renderer=LaunchChoice("Graphics mode",new []{
                "Standard   ·   Device defaults",
                "Extended cache   ·   Reuse more",
                "Safe graphics   ·   Compatibility"},graphics,10);
            Func<string> tip=()=>graphics==2?"Uses the original translator and compatibility settings. This can reduce speed.":
                graphics==0?"Uses the renderer’s standard cache and driver checks.":
                translator!=Translator.Original?"Tries a larger pipeline and shader cache. Uses extra memory.":
                "Keeps up to 512 released pipelines for reuse. Uses more memory.";
            var hint=Add(T(tip(),13,Gray),6);
            if(cpu!=null)cpu.SelectionChanged+=(s,e)=>{
                if(cpu.SelectedIndex<0)return;
                translator=(Translator)cpu.SelectedIndex;
                hint.Text=tip();
            };
            renderer.SelectionChanged+=(s,e)=>{
                if(renderer.SelectedIndex<0)return;
                graphics=renderer.SelectedIndex;
                hint.Text=tip();
                if(locality!=null) {
                    locality.IsEnabled=graphics!=2;
                    locality.IsChecked=localCpu=graphics!=2 && (cpuChoice ?? Checks.PreferLargeCache(pc));
                }
                if(cpu!=null) {
                    cpu.IsEnabled=graphics!=2;
                    if(graphics==2)cpu.SelectedIndex=0;
                }
            };
            var check=Add(new CheckBox{Content="Show frame rates in this launcher",IsChecked=statistics,VerticalContentAlignment=VerticalAlignment.Center},14);
            check.Click+=(s,e)=>statistics=check.IsChecked==true;
            MemoryPlan plan=null;
            var warning=MessageBar("",true);
            warning.Margin=new Thickness(0,0,0,12);
            launchNotice.Content=warning;
            Func<int,string> displayMemory=mib=>mib<0?"Unknown":mib.ToString("N0")+" MiB";
            Action updateMemory=()=>{
                plan=MemoryPlan.Select(pc,memoryChoice);
                if(memoryHint!=null) memoryHint.Text=plan.SmallPhone?
                    "A 4 GiB phone leaves more RAM for Windows. Apps may reload sooner.":
                    "A smaller cache saves memory and can slow app switching.";
                phoneInfo.Text=(plan.SmallPhone?"4":"8")+" GiB RAM"+details;
                string advice=Checks.MemoryAdvice(pc,plan.CacheMiB,plan.SmallPhone);
                ((TextBlock)warning.Child).Text=advice??"";
                string readings="Estimated launch budget    "+displayMemory(Checks.ProfileEstimateMiB(pc,plan.CacheMiB,plan.SmallPhone))+
                    "\nAvailable RAM    "+displayMemory(pc.AvailableMiB)+
                    "\nWindows commit headroom    "+displayMemory(pc.CommitFreeMiB)+
                    "\n\nCommit headroom is the memory Windows can still reserve\nacross RAM and the paging file. Both readings can change.";
                warning.ToolTip=readings;
                profile.ToolTip=profileHint+"\n\n"+readings;
                AutomationProperties.SetHelpText(profile,(advice==null?"":advice+" ")+profileHint+"\n"+readings);
                warning.Visibility=advice!=null?Visibility.Visible:Visibility.Collapsed;
            };
            profile.PreviewKeyDown+=(s,e)=>{
                if(e.Key!=System.Windows.Input.Key.F1)return;
                e.Handled=true;
                Alert(AutomationProperties.GetHelpText(profile));
            };
            profile.SelectionChanged+=(s,e)=>{
                if(profile.SelectedIndex<0)return;
                memoryChoice=(MemoryChoice)profile.SelectedIndex;
                updateMemory();
            };
            updateMemory();
            Primary(rt.Installed?"Launch phone":"Download (78.4 MiB) and launch",()=>
                Operate("launch",path,plan),"\uE768");
        }
    }
}
