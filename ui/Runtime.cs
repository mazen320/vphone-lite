using System;
using System.Diagnostics;
using System.IO;
using System.Net;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;

namespace Lite {
    internal sealed class Runtime {
        internal const string Version = "0.5.43";
        internal const string Source = "https://github.com/atomsprout/vphone-windows/releases/download/v0.5.43/vphone-windows-0.5.43-setup.exe";
        internal const long Bytes = 82208308;
        const string Digest = "dc6c5340f27a72384820f8b55e79eabdeb1c2c66b4d3e6876924058861bcc363";
        internal readonly string Root, Home, App;
        internal string Log { get { return Path.Combine(Root,"make.log"); } }
        internal string Engine { get { return Path.Combine(App,"lite-engine.exe"); } }
        internal bool Installed { get { return File.Exists(Path.Combine(Home,"vphone.ps1")); } }
        internal Runtime(string root, string app) {
            Root = root; App = app;
            Home = Path.Combine(root,"runtime-" + Version);
        }

        internal static string Quote(string value) {
            if(value.IndexOfAny(new [] { '"', '\r','\n','\0' }) >= 0) throw new ArgumentException("A path contains an invalid character.");
            return "\"" + value + new string('\\',value.Length - value.TrimEnd('\\').Length) + "\"";
        }
        internal static string Join(params string[] args) { return string.Join(" ", Array.ConvertAll(args,Quote)); }

        internal static int Run(string file, string args, string cwd, int cache, Action<string> line) {
            var info = new ProcessStartInfo(file,args) { UseShellExecute=false, CreateNoWindow=true, WorkingDirectory=cwd,
                RedirectStandardInput=true,RedirectStandardOutput=true,RedirectStandardError=true };
            if(cache>0) info.EnvironmentVariables["VPHONE_TB_SIZE"]=cache.ToString();
            var errors = new StringBuilder();
            string lastOutput = null;
            using(var p = new Process { StartInfo=info }) {
                p.OutputDataReceived += delegate(object _, DataReceivedEventArgs e) {
                    if(String.IsNullOrWhiteSpace(e.Data)) return;
                    lastOutput=e.Data.Substring(0, Math.Min(e.Data.Length, 512));
                    line(e.Data);
                };
                p.ErrorDataReceived += delegate(object _, DataReceivedEventArgs e) {
                    if(!String.IsNullOrWhiteSpace(e.Data)) lock(errors) if(errors.Length<2048) errors.AppendLine(e.Data);
                };
                p.Start(); p.StandardInput.Close(); p.BeginErrorReadLine(); p.BeginOutputReadLine();
                p.WaitForExit();
                if(p.ExitCode!=0) {
                    string text=errors.ToString().Trim();
                    throw new IOException(text.Length>0?text:(lastOutput??"The process stopped with code " + p.ExitCode + "."));
                }
                return p.ExitCode;
            }
        }
        static string Hash(string filename) {
            using(var f=File.OpenRead(filename)) using(var sha=SHA256.Create())
                return BitConverter.ToString(sha.ComputeHash(f)).Replace("-","").ToLowerInvariant();
        }
        internal static void CheckPackage(string filename) {
            if(new FileInfo(filename).Length!=Bytes || Hash(filename)!=Digest)
                throw new InvalidDataException("The downloaded file does not match vphone-windows " + Version + ". Download it again from the official release.");
        }
        static void Download(string path, Action<string,int> status, CancellationToken cancel) {
            ServicePointManager.SecurityProtocol |= SecurityProtocolType.Tls12;
            var request=(HttpWebRequest)WebRequest.Create(Source);
            request.UserAgent="VPhoneLite/0.1"; request.Timeout=30000; request.ReadWriteTimeout=30000;
            long have=File.Exists(path)?new FileInfo(path).Length:0;
            if(have==Bytes) return;
            if(have>Bytes) have=0;
            if(have>0) request.AddRange(have);
            using(cancel.Register(request.Abort))
            using(var response=(HttpWebResponse)request.GetResponse()) {
                if(response.ResponseUri.Scheme!="https") throw new IOException("An insecure download was refused.");
                if(response.StatusCode==HttpStatusCode.OK) have=0;
                else if(response.StatusCode!=HttpStatusCode.PartialContent ||
                    !(response.Headers["Content-Range"]??"").StartsWith("bytes "+have+"-",StringComparison.Ordinal))
                    throw new IOException("The server cannot resume this download. Try again.");
                using(var source=response.GetResponseStream())
                using(var output=new FileStream(path,have==0?FileMode.Create:FileMode.Append,FileAccess.Write,FileShare.None)) {
                    var buf=new byte[131072]; int n,shown=-1;
                    while((n=source.Read(buf,0,buf.Length))>0) {
                        cancel.ThrowIfCancellationRequested();
                        if((have+=n)>Bytes) throw new InvalidDataException("The download was larger than expected.");
                        output.Write(buf,0,n);
                        int pct=(int)(100*have/Bytes);
                        if(pct!=shown) { status("Downloading the Windows runtime",pct); shown=pct; }
                    }
                }
            }
        }
        // Never execute the upstream installer. Publish only a fully verified directory.
        internal void Ensure(string local, Action<string,int> status, CancellationToken cancel) {
            if(!File.Exists(Engine)) throw new IOException("Extract the entire release ZIP first. Keep lite-engine.exe beside VPhoneLite.exe.");
            Directory.CreateDirectory(Root);
            if(Directory.Exists(Home)) {
                status("Verifying the installed runtime",-1);
                try { Verify(Home); return; }
                catch(Exception ex) { throw new IOException("The runtime changed. Close the phone and move this runtime folder aside, then retry.\n"+Home+"\n"+ex.Message); }
            }
            string cached=Path.Combine(Root,"upstream-"+Version+".download");
            string file=local??cached;
            if(local==null) Download(file,status,cancel);
            cancel.ThrowIfCancellationRequested();
            status("Checking the release checksum",-1);
            try { CheckPackage(file); }
            catch(InvalidDataException) { if(local==null) File.Delete(cached); throw; }
            string stage=Path.Combine(Root,"staging-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(stage);
            try {
                status("Preparing a compact runtime",-1);
                Run(Engine,Join("unpack",file,stage),App,0,delegate{});
                cancel.ThrowIfCancellationRequested();
                // The extractor verifies every file before it exits successfully.
                Directory.Move(stage,Home);
            } finally {
                if(Directory.Exists(stage)) Directory.Delete(stage,true);
            }
            if(local==null) try { File.Delete(cached); } catch(IOException) {}
        }
        void Verify(string directory) {
            Run(Engine,Join("verify",directory),App,0,delegate{});
        }
        static string PowerShell { get { return Path.Combine(Environment.SystemDirectory,@"WindowsPowerShell\v1.0\powershell.exe"); } }
        static string Script(string path) {
            return "-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File " + Quote(path);
        }
        internal string StartArgs(string phone, bool safe) {
            return Script(Path.Combine(Home,"vphone.ps1"))+" -VM "+Quote(phone)+(safe?" -Safe":"");
        }
        internal void StartPhone(string phone,int cache,bool safe) {
            var error=Checks.CheckPhone(phone);
            if(!String.IsNullOrEmpty(error)) throw new IOException(error);
            Run(PowerShell,StartArgs(phone,safe),Home,cache,delegate{});
        }
        internal void CreatePhone(string target,string id,string build,Action<string> line) {
            var script=Path.Combine(App,@"maker\New-Phone.ps1");
            if(!File.Exists(script)) throw new FileNotFoundException("Extract the full ZIP. The phone maker is missing.");
            string args=Script(script)+" -Runtime "+Quote(Home)+" -Destination "+Quote(target)+" -Device "+Quote(id)+" -Log "+Quote(Log);
            if(!String.IsNullOrEmpty(build)) args+=" -WslFolder "+Quote(build);
            Run(PowerShell,args,App,0,line);
        }
    }
}
