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
using System.Windows.Input;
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
        readonly Button back;
        readonly Border actions;
        readonly ContentControl primary,launchNotice;
        readonly StackPanel nav;
        readonly ScrollViewer scroll;
        readonly Runtime rt;
        const string Repo="https://github.com/mazen320/vphone-lite";
        [System.Runtime.InteropServices.DllImport("dwmapi.dll")]
        static extern int DwmSetWindowAttribute(IntPtr window,int attribute,ref int value,int size);
        const string Ink="#F6F6F8", Gray="#A8ABB6", Black="#21100B", Accent="#FF8259", Light="#30221F", Amber="#FFC387";
        bool busy, making;
        Action previous;
        int page;
        string phone, target, build, local;
        int model;
        MemoryChoice memoryChoice;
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
            back=(Button)Win.FindName("Back"); actions=(Border)Win.FindName("Actions");
            launchNotice=(ContentControl)Win.FindName("LaunchNotice");
            primary=(ContentControl)Win.FindName("Primary"); nav=(StackPanel)Win.FindName("Nav");
            scroll=(ScrollViewer)Win.FindName("Scroll");
            back.Click+=(s,e)=>{ if(previous!=null) previous(); };
            Win.SourceInitialized+=delegate {
                // Windows 11 draws the native title bar to match the launcher.
                int dark=1;
                try { DwmSetWindowAttribute(new System.Windows.Interop.WindowInteropHelper(Win).Handle,20,ref dark,4); }
                catch(EntryPointNotFoundException) {} catch(DllNotFoundException) {}
            };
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
                button.Background=new LinearGradientBrush(Color.FromRgb(255,158,113),Color.FromRgb(255,121,75),90);
                button.Foreground=B(Black);
                button.BorderBrush=B("#80FFC6A8");
                button.BorderThickness=new Thickness(0,1,0,0);
                button.Padding=new Thickness(21,10,21,10);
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
        static TextBlock Glyph(string glyph,string color=Gray,int size=16) {
            var icon=T(glyph,size,color);
            icon.FontFamily=new FontFamily("Segoe MDL2 Assets");
            icon.VerticalAlignment=VerticalAlignment.Center;
            icon.TextWrapping=TextWrapping.NoWrap;
            return icon;
        }
        void Navigation(string section) {
            nav.Children.Clear();
            bool library=section=="GET STARTED" || section=="NEW PHONE" || section=="PHONE FOLDER" || section=="PHONE SESSION";
            Route("Phones","\uE8EA",Home,library);
            nav.Children.Add(new Border{Height=1,Margin=new Thickness(12,15,12,15),Background=B("#26272D")});
            Route("This PC","\uE7F8",Computer,section=="SYSTEM CHECK");
            Route("Runtime","\uE950",RuntimePage,section=="RUNTIME");
        }
        void Route(string label,string symbol,Action action,bool active) {
            var b=Btn(label,action);
            b.IsEnabled=!busy;
            b.Margin=new Thickness(0,2,0,2);
            b.Background=B(active?"#21FF9669":"#00000000");
            if(active)b.BorderBrush=B("#22FFC1A1");
            b.ToolTip=label;
            b.Padding=new Thickness(12,10,8,10);
            b.HorizontalContentAlignment=HorizontalAlignment.Left;
            var item=new StackPanel{Orientation=Orientation.Horizontal};
            string color=active?Accent:"#B8BAC6";
            var glyph=Glyph(symbol,color,16);
            glyph.Width=30;
            item.Children.Add(glyph);item.Children.Add(T(label,14,color,true));
            b.Content=item;
            nav.Children.Add(b);
        }
        Button Primary(string label,Action action,string icon=null) {
            var b=icon==null?Btn(label,action,true):ActionButton(label,icon,action,true);
            primary.Content=b;
            actions.Visibility=Visibility.Visible;
            return b;
        }
        Border Banner(string message,bool warning=false) {
            return Add(MessageBar(message,warning),14);
        }
        static Border MessageBar(string message,bool warning) {
            return new Border {Padding=new Thickness(14,10,14,10),CornerRadius=new CornerRadius(7),
                Background=B(warning?"#34261B":Light),Child=T(message,13,warning?Amber:Accent)};
        }
        void Header(string section,string title,string note,Action returnTo,Button right=null) {
            if(sessionTimer!=null){ sessionTimer.Stop();sessionTimer=null; }
            page++; body.Children.Clear();scroll.ScrollToTop(); previous=returnTo;
            primary.Content=null;
            launchNotice.Content=null;
            back.Visibility=actions.Visibility=previous==null?Visibility.Collapsed:Visibility.Visible;
            Navigation(section);
            runtimeTag.Text=rt.Installed?"Runtime "+Runtime.Version:"Runtime on demand";
            var heading=T(title,28,Ink,true);
            if(right==null) Add(heading); else Add(Split(heading,right));
            heading.FontFamily=new FontFamily("Segoe UI Variable Display, Segoe UI");
            if(note.Length!=0) Add(T(note,14,Gray),4);
        }
        TextBlock KV(string label,string value) {
            var key=T(label,13,Gray);key.Width=120;key.VerticalAlignment=VerticalAlignment.Center;
            var field=T(value,14,Ink,true);
            var row=new DockPanel();row.Children.Add(key);row.Children.Add(field);
            Add(new Border{Child=row,Padding=new Thickness(0,9,0,9),BorderBrush=B("#2B2C33"),BorderThickness=new Thickness(0,0,0,1)});
            return field;
        }
        void Space(int v){Add(new Border{Height=v});}
        static Button ActionButton(string title,string icon,Action click,bool primary=false) {
            var button=Btn(title,click,primary);
            var panel=new StackPanel{Orientation=Orientation.Horizontal};
            var glyph=Glyph(icon,primary?Black:Ink,14);
            glyph.Margin=new Thickness(0,0,9,0);
            panel.Children.Add(glyph);
            panel.Children.Add(T(title,14,primary?Black:Ink,true));
            button.Content=panel;
            return button;
        }
        void ShowPhone(string path) {
            var name=Path.GetFileName(path.TrimEnd('\\'));
            var icon=Glyph("\uE8EA",Ink,23);
            icon.Width=40;
            var info=new StackPanel();
            var title=T(name,16,Ink,true);
            var address=T(path,13,Gray);
            foreach(var line in new[]{title,address}) {
                line.TextTrimming=TextTrimming.CharacterEllipsis;
                line.TextWrapping=TextWrapping.NoWrap;
                line.ToolTip=path;
                info.Children.Add(line);
            }
            var label=new DockPanel();
            label.Children.Add(icon);
            label.Children.Add(info);
            var open=Btn("Open "+name,()=>Review(path));
            open.Background=Brushes.Transparent;
            open.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            open.Padding=new Thickness(16,12,13,12);
            open.Content=Split(label,Glyph("\uE76C",Gray,13));
            var forget=Btn("Remove "+name+" from recent phones",()=>{ForgetPhone(path);Home();});
            forget.ToolTip="Remove from this list. Files stay on disk.";
            forget.Content=Glyph("\uE711",Gray,12);
            forget.Background=Brushes.Transparent;
            forget.Padding=new Thickness(11,9,11,9);
            forget.Margin=new Thickness(0,0,9,0);
            var row=new DockPanel();
            DockPanel.SetDock(forget,Dock.Right);
            row.Children.Add(forget);row.Children.Add(open);
            KeyboardNavigation.SetTabIndex(open,0);
            KeyboardNavigation.SetTabIndex(forget,1);
            KeyboardNavigation.SetTabNavigation(row,KeyboardNavigationMode.Local);
            Add(new Border {Child=row,Background=B("#11FFFFFF"),BorderBrush=B("#1FFFFFFF"),
                BorderThickness=new Thickness(1),CornerRadius=new CornerRadius(10)},8);
        }
        void FolderTarget(bool empty) {
            var browse=Btn("Open a phone folder",PickPhone);
            browse.HorizontalContentAlignment=HorizontalAlignment.Stretch;
            browse.Padding=empty?new Thickness(18,36,18,36):new Thickness(16,14,16,14);
            browse.Background=B("#0AFFFFFF");
            browse.BorderBrush=B("#30FFFFFF");
            var labels=new StackPanel();
            var icon=Glyph("\uED25",Accent,empty?30:19);
            var name=T(empty?"Open a phone folder":"Open another folder",empty?17:14,Ink,true);
            var desc=T("Drop a folder here or click to browse.",13,Gray);
            if(empty) {
                icon.HorizontalAlignment=HorizontalAlignment.Center;
                labels.Children.Add(icon);
                name.Margin=new Thickness(0,14,0,3);
                name.TextAlignment=desc.TextAlignment=TextAlignment.Center;
            }
            labels.Children.Add(name);labels.Children.Add(desc);
            if(empty) browse.Content=labels;
            else {
                icon.Width=40;
                var row=new DockPanel();
                row.Children.Add(icon);row.Children.Add(labels);
                browse.Content=row;
            }
            browse.AllowDrop=true;
            var fill=browse.Background;
            browse.DragOver+=(s,e)=>{
                bool files=e.Data.GetDataPresent(DataFormats.FileDrop) && (e.AllowedEffects & DragDropEffects.Copy)!=0;
                e.Effects=files?DragDropEffects.Copy:DragDropEffects.None;
                browse.Background=files?B(Light):fill;
                e.Handled=true;
            };
            browse.DragLeave+=(s,e)=>browse.Background=fill;
            browse.Drop+=(s,e)=>{
                browse.Background=fill;
                e.Handled=true;
                e.Effects=DragDropEffects.None;
                var paths=e.Data.GetData(DataFormats.FileDrop) as string[];
                if(paths==null || paths.Length!=1 || !SavedFolder(paths[0]) || !Directory.Exists(paths[0])) {
                    Alert("Choose one local folder that contains your phone.");return;
                }
                // Review performs the same validation as the folder picker. Nothing is copied.
                Review(paths[0]);
            };
            Add(browse,empty?22:14);
        }
        internal void Home() {
            var create=ActionButton(target==null?"New phone":"Continue setup",target==null?"\uE710":"\uE768",Setup,true);
            Header("GET STARTED","Phones","",null,create);
            string[] recent=RecentPhones();
            if(recent.Length>0) {
                Space(12);
                foreach(string path in recent) ShowPhone(path);
            }
            FolderTarget(recent.Length==0);
            if(recent.Length==0) {
                var help=Btn("Check this PC",Computer);
                help.Content=Split(T("Check this PC",14,Ink,true),Glyph("\uE76C",Gray,12));
                help.HorizontalContentAlignment=HorizontalAlignment.Stretch;
                help.Background=Brushes.Transparent;
                help.Padding=new Thickness(0,8,0,8);
                Add(help,20);
                Add(T("See if your memory, graphics and storage are ready for iOS.",13,Gray));
            }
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
                Primary("Download runtime",()=>Operate("runtime",null),"\uE896");
                Add(Btn("Choose a downloaded installer…",()=>{
                    var f=new Microsoft.Win32.OpenFileDialog {Filter="Official vphone-windows installer|*.exe"};
                    if(f.ShowDialog(Win)==true){ local=f.FileName;Operate("runtime",null); }
                }),10);
            } else {
                Primary("Verify runtime files",()=>Operate("runtime",null),"\uE73E");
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
