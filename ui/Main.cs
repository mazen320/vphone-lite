using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Threading.Tasks;
using System.Windows;
using System.Windows.Automation;
using System.Windows.Controls;
using System.Windows.Markup;
using System.Windows.Media;
using System.Windows.Threading;
using Forms = System.Windows.Forms;

[assembly: AssemblyTitle("vphone lite")]
[assembly: AssemblyVersion("0.2.0.0")]
namespace Lite {
    internal sealed partial class Launcher {
        internal readonly Window Win;
        readonly StackPanel body;
        readonly TextBlock runtimeTag;
        readonly Button back, details;
        readonly ScrollViewer scroll;
        readonly Runtime rt;
        const string Repo="https://github.com/mazen320/vphone-lite";
        const string Ink="#102825", Gray="#4C625E", Green="#086B55", Light="#E4F6ED", Amber="#884D0B";
        bool busy, making;
        Action previous;
        int page;
        string phone, target, build, local;
        int model, mode;
        int graphics;
        bool statistics, localCpu;
        Translator translator;
        bool? cpuChoice;
        DispatcherTimer sessionTimer;
        CancellationTokenSource cancellation;
        readonly string[] models={"iPhone 16   ·   iOS 27.0.1","iPhone Duo   ·   iOS 27.1","iPad mini   ·   iPadOS 27.0.1"};
        readonly string[] ids={"iPhone17,3","iPhone19,4","iPad16,1"};
        static readonly string UserData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        internal Launcher(Runtime runtime) {
            rt=runtime;
            using(var xml=Assembly.GetExecutingAssembly().GetManifestResourceStream("Shell.xaml"))
                Win=(Window)XamlReader.Load(xml);
            body=(StackPanel)Win.FindName("Body"); runtimeTag=(TextBlock)Win.FindName("RuntimeTag");
            back=(Button)Win.FindName("Back"); details=(Button)Win.FindName("Details");
            scroll=(ScrollViewer)Win.FindName("Scroll");
            back.Click+=(s,e)=>{ if(previous!=null) previous(); };
            details.Click+=(s,e)=>RuntimePage();
            ((Button)Win.FindName("Guide")).Click+=(s,e)=>Open(Repo+"#getting-started");
            Win.Closing+=(s,e)=>{
                if(!busy) { if(sessionTimer!=null)sessionTimer.Stop(); return; }
                e.Cancel=true;
                if(cancellation!=null && cancel!=null && cancel.IsEnabled && MessageBox.Show(Win,"Stop this operation safely? You can retry later.","Cancel operation",MessageBoxButton.YesNo)==MessageBoxResult.Yes) Cancel();
            };
            Win.Width=Math.Min(Win.Width,SystemParameters.WorkArea.Width);
            Win.Height=Math.Min(Win.Height,SystemParameters.WorkArea.Height);
            LoadChoices(); Home();
        }
        void Open(string path) {
            try { Process.Start(new ProcessStartInfo(path) {UseShellExecute=true}); } catch(Exception e) { Alert(e.Message); }
        }
        void Alert(string text) { MessageBox.Show(Win,text,"vphone lite",MessageBoxButton.OK,MessageBoxImage.Information); }
        static Brush B(string hex) { return (Brush)new BrushConverter().ConvertFromString(hex); }
        static TextBlock T(string text, double size=14, string color=Ink,bool bold=false) {
            return new TextBlock {Text=text,FontSize=size,Foreground=B(color),TextWrapping=TextWrapping.Wrap,
                FontWeight=bold?FontWeights.SemiBold:FontWeights.Normal,LineHeight=Math.Ceiling(size*1.4)};
        }
        U Add<U>(U element, double margin=0) where U:FrameworkElement {
            element.Margin=new Thickness(0,margin,0,0);body.Children.Add(element);return element;
        }
        static Button Btn(string label,Action click,bool primary=false) {
            var button=new Button {Content=label};
            if(primary) {
                button.Background=B(Green); button.Foreground=Brushes.White; button.BorderBrush=B(Green);
                button.Padding=new Thickness(20,12,20,12);
            }
            AutomationProperties.SetName(button,label);
            button.Click+=delegate{ try{click();}catch(Exception ex){MessageBox.Show(ex.Message,"vphone lite");} };
            return button;
        }
        static Grid Split(FrameworkElement left,FrameworkElement right) {
            var g=new Grid(); g.ColumnDefinitions.Add(new ColumnDefinition());
            g.ColumnDefinitions.Add(new ColumnDefinition {Width=GridLength.Auto});
            Grid.SetColumn(right,1); left.VerticalAlignment=right.VerticalAlignment=VerticalAlignment.Center;
            left.Margin=new Thickness(0,0,10,0); g.Children.Add(left);g.Children.Add(right); return g;
        }
        Button Choice(string icon,string title,string desc,Action action,bool highlight=false) {
            var b=Btn(title,action); b.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            b.Padding=new Thickness(17,16,18,16);
            var labels=new StackPanel(); labels.Children.Add(T(title,17,Ink,true));
            var d=T(desc,13,Gray); d.Margin=new Thickness(0,3,0,0); labels.Children.Add(d);
            var glyph=T(icon,20,Green); glyph.FontFamily=new FontFamily("Segoe MDL2 Assets");
            glyph.HorizontalAlignment=HorizontalAlignment.Center;glyph.VerticalAlignment=VerticalAlignment.Center;
            var box=new Border {Background=B(Light),CornerRadius=new CornerRadius(9),Child=glyph,Width=42,Height=42,Margin=new Thickness(0,0,15,0),VerticalAlignment=VerticalAlignment.Center};
            var item=new DockPanel(); item.Children.Add(box);item.Children.Add(labels);
            b.Content=Split(item,T("›",24,Green));
            if(highlight) {b.Background=B("#F1FBF6");b.BorderBrush=B("#78BEA8");}
            return Add(b,12);
        }
        Border Banner(string message,bool warning=false) {
            return Add(new Border {Padding=new Thickness(14,10,14,10),CornerRadius=new CornerRadius(7),
                Background=B(warning?"#FFF1D9":Light),Child=T(message,13,warning?Amber:Green)},14);
        }
        void Header(string section,string title,string note,Action returnTo) {
            if(sessionTimer!=null){ sessionTimer.Stop();sessionTimer=null; }
            page++; body.Children.Clear();scroll.ScrollToTop(); previous=returnTo;
            back.Visibility=previous==null?Visibility.Collapsed:Visibility.Visible;
            details.IsEnabled=!busy && section!="RUNTIME";
            runtimeTag.Text=rt.Installed?"Runtime "+Runtime.Version+" installed":"Runtime available on demand";
            Add(T(section,12,Green,true)); Add(T(title,30,Ink,true),6);
            if(note.Length!=0) Add(T(note,15,Gray),6);
        }
        TextBlock KV(string label,string value) {
            var key=T(label,13,Gray);key.Width=110;key.VerticalAlignment=VerticalAlignment.Center;
            var field=T(value,14,Ink,true);
            var row=new DockPanel();row.Children.Add(key);row.Children.Add(field);
            Add(new Border{Child=row,Padding=new Thickness(0,9,0,9),BorderBrush=B("#DFE7E4"),BorderThickness=new Thickness(0,0,0,1)});
            return field;
        }
        void Space(int v){Add(new Border{Height=v});}
        internal void Home() {
            bool recent=phone!=null && Directory.Exists(phone);
            bool pending=target!=null;
            Header("GET STARTED",recent?"Welcome back":"Your virtual phone",
                recent?"Open your last phone or choose a different one.":"Run iOS in a window on your Windows PC. Choose how you want to start.",null);
            Space(14);
            if(recent) Choice("\uE768","Open "+Path.GetFileName(phone),"Review memory and graphics settings",()=>Review(phone),true);
            Choice("\uE710",pending?"Continue setup":"Create a phone",
                pending?"Resume your saved configuration":"Check this PC and set up iOS with WSL 2",Setup,!recent);
            Choice("\uED25","Open a phone folder","Use an existing Disk.img without WSL",PickPhone);
            Choice("\uE9D9","Check this PC","Review memory, graphics and storage",Computer);
            if(!recent && !pending) Add(T("You’ll review the download and disk space before setup begins.",13,Gray),18);
        }
        string Pick(string description,string path) {
            using(var f=new Forms.FolderBrowserDialog {Description=description, ShowNewFolderButton=true}) {
                if(Directory.Exists(path)) f.SelectedPath=path;
                var owner=new NativeOwner { Handle=new System.Windows.Interop.WindowInteropHelper(Win).Handle };
                return f.ShowDialog(owner)==Forms.DialogResult.OK?f.SelectedPath:null;
            }
        }
        sealed class NativeOwner : Forms.IWin32Window {public IntPtr Handle{get;set;}}
        void PickPhone() {
            string selection=Pick("Choose the folder that contains Disk.img, config.plist and both boot ROMs.",phone);
            if(selection!=null) Review(selection);
        }
        internal void RuntimePage() {
            Header("RUNTIME","Windows runtime","vphone lite uses the emulator from atomsprout/vphone-windows. Get it once, or use a copy of the official installer.",Home);
            Space(14); KV("Version",Runtime.Version+"   ·   Windows x64");
            KV("Download","78.4 MiB from GitHub");KV("App files","172.3 MiB after local extraction");
            Add(T("The Rust helper verifies the installer and extracts the runtime without running the installer. No Apple software is included.",14,Gray),16);
            if(!rt.Installed) {
                Add(Btn("Download and prepare runtime",()=>Operate("runtime",null,0),true),20);
                Add(Btn("Choose a downloaded installer…",()=>{
                    var f=new Microsoft.Win32.OpenFileDialog {Filter="Official vphone-windows installer|*.exe"};
                    if(f.ShowDialog(Win)==true){ local=f.FileName;Operate("runtime",null,0); }
                }),10);
            } else {
                Add(Btn("Verify runtime files",()=>Operate("runtime",null,0),true),20);
                Add(Btn("Open runtime folder",()=>Open(rt.Home)),10);
            }
            Add(Btn("Upstream release  ↗",()=>Open("https://github.com/atomsprout/vphone-windows/releases/tag/v"+Runtime.Version)),10);
        }

        string Setting(string key) { return Path.Combine(rt.Root,key+".txt"); }
        void Save(string key, params string[] lines) {
            Directory.CreateDirectory(rt.Root);
            if(lines.Length==0) File.Delete(Setting(key)); else File.WriteAllLines(Setting(key),lines,Encoding.UTF8);
        }
        internal static bool SavedFolder(string path) {
            if(string.IsNullOrWhiteSpace(path) || !Regex.IsMatch(path,@"^[a-zA-Z]:\\[^\\]") || path.IndexOfAny(Path.GetInvalidPathChars())>=0) return false;
            try { return string.Equals(Path.GetFullPath(path),path,StringComparison.OrdinalIgnoreCase); }
            catch { return false; }
        }
        void LoadChoices(){
            try {
                if(File.Exists(Setting("builder"))) {
                    var path=File.ReadAllText(Setting("builder")).Trim();
                    if(SavedFolder(path))build=path;
                }
                if(File.Exists(Setting("phone"))) {
                    var path=File.ReadAllText(Setting("phone")).Trim();
                    if(SavedFolder(path))phone=path;
                }
                if(File.Exists(Setting("setup"))) {
                    var a=File.ReadAllLines(Setting("setup")); int parsed;
                    if(a.Length==3 && int.TryParse(a[2],out parsed) && parsed>=0 && parsed<models.Length && SavedFolder(a[0]) && SavedFolder(a[1])) {
                        target=a[0];build=a[1];model=parsed;
                    }
                }
            } catch(IOException) {} catch(UnauthorizedAccessException) {}
        }
    }

    internal static class Program {
        [STAThread] public static int Main(string[] args) {
            if(args.Length==1 && args[0]=="--vulkan-probe") return VulkanProbe.Run();
            using(var singleton=new Mutex(false,@"Local\VPhoneLite-780dbf9d-4208-4486-a72f-77de519aafad")) {
                bool held;
                try {held=singleton.WaitOne(0);} catch(AbandonedMutexException){held=true;}
                if(!held){MessageBox.Show("vphone lite is already open.","vphone lite");return 1;}
                try {
                    var app=new Application();
                    var runtime=new Runtime(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),"VPhoneLite"),AppDomain.CurrentDomain.BaseDirectory);
                    var launcher=new Launcher(runtime);
                    return app.Run(launcher.Win);
                } catch(Exception e) {MessageBox.Show(e.Message,"vphone lite");return 1;}
                finally {singleton.ReleaseMutex();}
            }
        }
    }
}
