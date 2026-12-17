using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Threading;

namespace Lite {
    internal sealed partial class Launcher {
        static readonly Regex RateLine=new Regex(
            @"reims-vgpu stats: port 0: guest ([0-9.]+)/s, max gap (?:([0-9.]+) ms|-)" +
            @"(?:; window ([0-9.]+)/s, max gap (?:([0-9.]+) ms|-))?");
        internal static string FrameSummary(string tail) {
            int end=tail.LastIndexOf('\n');
            if(end<0) return null;
            int start=tail.LastIndexOf("reims-vgpu stats: port 0: ",end,StringComparison.Ordinal);
            if(start<0) return null;
            var m=RateLine.Match(tail.Substring(start,end-start));
            if(!m.Success) return null;
            string line="Guest   "+m.Groups[1].Value+" fps";
            if(m.Groups[3].Success)line+="     ·     Window   "+m.Groups[3].Value+" fps";
            var gap=m.Groups[m.Groups[3].Success?4:2];
            if(gap.Success)line+="\nLongest gap in this interval   "+gap.Value+" ms";
            return line;
        }
        void SessionStats(string folder) {
            var path=Path.Combine(folder,"qemu.err.log");
            var rates=Add(T("Waiting for frame data…",15,Accent,true),14);
            Add(T("Updates about once a second. A static screen can show zero frames.",13,Gray),4);
            int watch=page;
            var timer=new DispatcherTimer{Interval=TimeSpan.FromSeconds(1)};
            sessionTimer=timer;
            long last=-1;
            DateTime updated=DateTime.UtcNow;
            timer.Tick+=async delegate {
                timer.Stop();
                string line=await Task.Run(()=>{
                    try {
                        using(var f=new FileStream(path,FileMode.Open,FileAccess.Read,FileShare.ReadWrite|FileShare.Delete)) {
                            if(f.Length==last)return null;
                            f.Position=Math.Max(0,f.Length-16384);
                            using(var reader=new StreamReader(f,Encoding.UTF8)) {
                                string data=reader.ReadToEnd();
                                last=f.Position;
                                return FrameSummary(data);
                            }
                        }
                    } catch(IOException) {return null;} catch(UnauthorizedAccessException) {return null;}
                });
                if(page!=watch || timer!=sessionTimer || !Win.IsVisible)return;
                if(line!=null){ rates.Text=line;updated=DateTime.UtcNow; }
                else if((DateTime.UtcNow-updated).TotalSeconds>5)rates.Text="No recent frame data";
                timer.Start();
            };
            timer.Start();
        }
    }
}
