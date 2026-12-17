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
            if(args.Length==1 && args[0]=="--vulkan-probe") return VulkanProbe.Run();
            string root=Path.Combine(Directory.GetCurrentDirectory(),".build","test space "+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(root);
            try {
                var rt=new Runtime(root,args[0]);
                var app=new Application();
                var l=new Launcher(rt);
                var pc=new PcInfo { Cpu="8 performance cores",Gpu="Vulkan graphics",RamGiB=32,
                    AvailableMiB=18000,CacheMiB=4096,FreeGiB=180,Sparse=true,Wsl="WSL 2",WslReady=true };
                Render(l,"welcome",932,645);
                Render(l,"compact",710,475);
                Expect(Launcher.SavedFolder(@"D:\my phone") && !Launcher.SavedFolder(@"D:\") && !Launcher.SavedFolder(@"D:\foo\..\") && !Launcher.SavedFolder("relative"),"Remembered folder validation");
                l.ShowComputer(pc,"Vulkan detected on test adapter (VK_EXT_external_memory_host present)");
                Render(l,"computer",932,645);
                l.ShowReady(@"D:\Phones\iPhone 16",pc,18L<<30);
                Render(l,"launch",932,645);
                l.RuntimePage();Render(l,"runtime",932,645);
                Expect(rt.StartArgs(@"C:\a b\foo",true).EndsWith(" -VM \"C:\\a b\\foo\" -Safe"),"Quoted path");
                Expect(Launcher.Latest("STEP old\nSomething else\nSTEP new\n","STEP ")=="STEP new","Latest setup progress");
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
                    Expect(files.Length==195 && size==180627621,"Unexpected runtime size");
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
