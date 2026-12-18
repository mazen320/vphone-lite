using System;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Threading;

namespace Lite {
    internal sealed partial class Launcher {
        TextBlock current, secondary;
        ProgressBar bar;
        Button cancel;
        DispatcherTimer timer;
        Stopwatch clock;

        void Cancel() {
            if(cancellation==null)return;
            cancellation.Cancel();
            if(making) File.WriteAllText(rt.Log+".cancel","");
            cancel.IsEnabled=false;
            current.Text="Stopping safely…";
            secondary.Text="This can take a few minutes while setup closes.";
        }
        static string ReadTail(string path) {
            try {
                using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite)) {
                    f.Position=Math.Max(0,f.Length-16384);
                    using(var reader=new StreamReader(f,Encoding.UTF8))return reader.ReadToEnd();
                }
            } catch(IOException){return "";}
        }
        internal static string Latest(string log, string prefix) {
            return log.Split('\n').Select(v=>v.Trim().TrimStart('\uFEFF')).LastOrDefault(v=>v.StartsWith(prefix,StringComparison.Ordinal));
        }
        internal static string SetupDetail(string tail) {
            // The Linux builder uses ANSI colors and can run for hours between maker steps.
            // Only show known phases from its output. Never display arbitrary log lines here.
            string detail=null;
            foreach(string line in Regex.Replace(tail,@"\x1B\[[0-9;]*m","").Split('\n')) {
                string s=line.Trim().TrimStart('\uFEFF');
                if(s.StartsWith("STEP ",StringComparison.Ordinal))detail="Working…";
                if(s.StartsWith("PROGRESS ",StringComparison.Ordinal) && s.Length<240)detail=s.Substring(9);
                switch(s) {
                    case "==> ▶ firmware":detail="Downloading and checking the firmware…";break;
                    case "==> ▶ gpu-driver":detail="Restoring the temporary system for the graphics driver…";break;
                    case "==> ▶ prepare":detail="Preparing the phone files…";break;
                    case "==> ▶ patch":detail="Preparing iOS for the virtual hardware…";break;
                    case "==> ▶ restore":detail="Restoring iOS to the virtual phone. This can take a while.";break;
                    case "==> ▶ cfw":detail="Finishing the phone installation…";break;
                    case "Restoring image (13)":detail="Copying the iOS system image…";break;
                    case "Verifying restore (14)":detail="Checking the restored system…";break;
                    case "Sending SystemImageCanonicalMetadata now...":detail="Preparing the system file checks…";break;
                    case "Sealing System Volume (77)":detail="Sealing the iOS system volume. This can take over 20 minutes.";break;
                    case "WARN restore attempt 1 of 3 failed":detail="Retrying the restore (2 of 3) with the downloaded firmware…";break;
                    case "WARN restore attempt 2 of 3 failed":detail="Retrying the restore (3 of 3) with the downloaded firmware…";break;
                }
            }
            return detail;
        }
        void Tick() {
            if(!busy || cancellation==null || cancellation.IsCancellationRequested)return;
            if(making) {
                string log=ReadTail(rt.Log);
                string step=Latest(log,"STEP ");
                if(step!=null)current.Text=step.Substring(5);
                string msg=SetupDetail(log);
                if(msg!=null)secondary.Text=msg;
            }
            if(clock.Elapsed.TotalSeconds>4)runtimeTag.Text="Elapsed   "+clock.Elapsed.ToString(@"hh\:mm\:ss");
        }
        void Status(string message,int percent) {
            Win.Dispatcher.Invoke(()=>{
                if(!busy || cancellation!=null && cancellation.IsCancellationRequested)return;
                current.Text=message;bar.IsIndeterminate=percent<0;
                if(percent>=0) {bar.Value=percent;secondary.Text=percent+"% of 78.4 MiB";}
                else secondary.Text="Please keep this window open.";
            });
        }
        internal async void Operate(string operation,string folder,MemoryPlan plan=null,bool launchAnyway=false,bool rechecking=false) {
            if(busy) return;
            bool smallPhone=false;
            var launch=LaunchResult.Requested;
            int cache=0;
            string installer=local;local=null;
            busy=true;making=false;
            cancellation=new CancellationTokenSource();
            var token=cancellation.Token;
            Header("IN PROGRESS",operation=="make"?"Creating your phone":operation=="launch"?"Launching your phone":"Preparing the runtime",
                operation=="make"?"Completed setup steps can be reused if you need to stop.":"Each application file is verified before use.",null);
            current=Add(T("Preparing…",16,Ink,true),24);
            bar=Add(new ProgressBar { Height=6,Foreground=B(Accent),IsIndeterminate=true },14);
            secondary=Add(T("Please keep this window open.",14,Gray),12);
            cancel=Add(Btn("Cancel",Cancel),22);
            if(operation=="make")Add(Btn("View setup log",()=>{ if(File.Exists(rt.Log))Open(rt.Log);else Alert("The maker has not started yet."); }),10);
            timer=new DispatcherTimer {Interval=TimeSpan.FromSeconds(1)};
            timer.Tick+=delegate{Tick();};
            clock=Stopwatch.StartNew();timer.Start();
            Exception error=null;
            string memoryAdvice=null;
            PcInfo paused=null;
            try {
                await Task.Run(()=>rt.Ensure(installer,Status,token));
                token.ThrowIfCancellationRequested();
                if(operation=="make") {
                    File.Delete(rt.Log+".cancel");
                    making=true;
                    Status("Starting setup",-1);
                    await Task.Run(()=>rt.CreatePhone(folder,ids[model],build,delegate{}));
                    string invalid=Checks.CheckPhone(folder);
                    if(invalid!=null)throw new IOException(invalid);
                    Save("builder",build); Save("setup"); target=null;
                }
                if(operation=="launch"){
                    // The first download or a long review can change available memory.
                    // Never exceed the amount shown on the review screen.
                    var memory=new PcInfo();
                    Checks.UpdateMemory(memory);
                    plan=plan.Recheck(memory);
                    if(plan.PauseForMemory(memory,launchAnyway,rechecking)) paused=memory;
                    else {
                        cancel.IsEnabled=false; Status("Starting the emulator",-1);
                        smallPhone=plan.SmallPhone;
                        cache=plan.CacheMiB;
                        memoryAdvice=Checks.MemoryAdvice(memory,cache,smallPhone);
                        if(memoryAdvice!=null) Banner(memoryAdvice,true);
                        var session=new LaunchSettings(graphics,statistics,translator,rt.HasNative,localCpu);
                        launch=await Task.Run(()=>rt.StartPhone(folder,cache,session,smallPhone));
                    }
                }
                if(paused==null && operation!="runtime" && launch!=LaunchResult.Reopened)RememberPhone(folder);
            } catch(Exception ex) { error=ex; }
            finally {timer.Stop();busy=false;making=false;cancellation.Dispose();cancellation=null;}
            if(error!=null) {
                bool stopped=token.IsCancellationRequested;
                Header("VPHONE LITE",stopped?"Operation stopped":"We couldn’t finish",
                    stopped?"You can try again when you’re ready.":error.Message,Home);
                if(memoryAdvice!=null) Banner(memoryAdvice,true);
                if(operation=="make") {
                    if(File.Exists(rt.Log))Add(Btn("View setup log",()=>Open(rt.Log)),16);
                    Add(Btn("Review setup",Setup,true),12);
                } else if(operation=="launch")Add(Btn("Review launch settings",()=>Review(folder),true),16);
                else Add(Btn("Runtime options",RuntimePage,true),16);
                return;
            }
            // No background task, timer or cancellation token survives the pause.
            if(paused!=null){ShowMemoryPause(folder,paused,plan);return;}
            if(operation=="make"){Review(folder);return;}
            if(operation=="runtime"){
                Header("RUNTIME","Runtime verified","All 195 files passed the integrity check. You can open a phone or create one on this PC.",Home);
                Space(14);KV("App files","172.3 MiB"); KV("Upstream","vphone-windows "+Runtime.Version);
                Add(Btn("Continue",Home,true),22);return;
            }
            if(launch==LaunchResult.Reopened) {
                Header("PHONE SESSION","Window reopened",
                    "A phone was already running. It kept its existing settings. Shut it down first to switch phones or apply changes.",Home);
                KV("Home or unlock","Ctrl + H");
                Add(Btn("Back to phones",Home,true),16);
                return;
            }
            Header("PHONE SESSION","Launch requested","The phone window may be black before the Apple logo appears. First startup can take several minutes.",Home);
            if(memoryAdvice!=null) Banner(memoryAdvice,true);
            if(statistics) SessionStats(folder);
            Space(14);KV("Requested RAM",smallPhone?"4 GiB (experimental)":"8 GiB");
            KV("Requested cache",cache>0?cache/1024+" GiB":"Original");
            KV("Home or unlock","Ctrl + H"); KV("Pause or resume","Ctrl + P");KV("Lock or wake","Ctrl + L");
            Banner("Use Phone → Shut down in the phone window before restarting your PC.");
            Add(Btn("Open phone folder",()=>Open(folder)),16);
        }
    }
}
