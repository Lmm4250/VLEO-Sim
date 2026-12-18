using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Net;
using System.Text;
using System.Threading;
namespace VleoSetup {
 internal sealed class Network {
    readonly Options opts;
    readonly string cache,home;
    readonly Dictionary<string,string> mapped=new Dictionary<string,string>();
    readonly CancellationToken stop;
    public Network(Options o,string c,CancellationToken t){
        opts=o;cache=c;stop=t;home=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
        if(!String.IsNullOrEmpty(opts.Map)){
            if(!opts.Offline)throw new IOException("本地离线清单只用于 --offline 模式。");
            foreach(string row in File.ReadLines(opts.Map,Encoding.UTF8)){
                var entry=row.Split('\t');mapped.Add(entry[0],Disk.Full(entry[1]));
            }
        }
    }
    IEnumerable<string> Candidates(Part x){
        string local;
        if(mapped.TryGetValue(x.Hash,out local))yield return local;
        foreach(string root in new[]{opts.Pool,home,Path.Combine(home,"packages")}){
            if(String.IsNullOrWhiteSpace(root))continue;
            yield return Disk.In(root,x.Name);yield return Disk.In(root,x.Hash+".zip");
        }
    }
    static string ProxyOption(string url){
        if(!String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("HTTPS_PROXY")) ||
           !String.IsNullOrWhiteSpace(Environment.GetEnvironmentVariable("ALL_PROXY")))return "";
        try{
            Uri u=new Uri(url);var proxy=WebRequest.GetSystemWebProxy();Uri v=proxy.GetProxy(u);
            if(v!=null && v!=u && v.Scheme=="http" && v.UserInfo=="" && Uri.CheckHostName(v.Host)!=UriHostNameType.Unknown)
                return " --proxy \"http://"+v.Authority+"\"";
        }catch(Exception){}
        return "";
    }
    // Only transport failures get extra attempts. Content, trust and HTTP
    // failures keep the short limit. Every completed archive still requires SHA-256.
    static bool Transient(string error){
        switch(error){
            case "curl 5":case "curl 6":case "curl 7":case "curl 16":
            case "curl 18":case "curl 28":case "curl 35":case "curl 52":
            case "curl 55":case "curl 56":case "curl 92":return true;
            default:return false;
        }
    }
    string Fetch(Part a,string address,string work,int turn,Action<long,string> report){
        string exe=Path.Combine(Environment.SystemDirectory,"curl.exe");
        if(!File.Exists(exe))throw new IOException("系统缺少 curl.exe，请使用已更新的 Windows 10 或 11 x64。");
        Disk.NoLink(work);
        // Give slow endpoints a full handshake window on the first and every fourth attempt.
        string connect=turn==0 || (turn+1)%4==0?"24":"10";
        var args="-q -fsSL --proto =https --proto-redir =https --max-redirs 12 --connect-timeout "+connect+" --speed-time 65 --speed-limit 512 --max-filesize "+
            a.Size+" -A \"VLEOSim-13/1.0 (Windows x64, academic use)\" "+(address.Contains("drive.usercontent.google.com")?"-H \"Accept: application/octet-stream\" ":"")+"--continue-at -"+ProxyOption(address)+" --output \""+work+"\" \""+address+"\"";
        var info=new ProcessStartInfo(exe,args){UseShellExecute=false,CreateNoWindow=true,WorkingDirectory=cache,RedirectStandardError=true,RedirectStandardOutput=true};
        info.EnvironmentVariables["TEMP"]=cache; info.EnvironmentVariables["TMP"]=cache;
        using(var proc=new Process{StartInfo=info}){
            proc.Start();proc.BeginErrorReadLine();proc.BeginOutputReadLine();
            try{
                while(!proc.WaitForExit(250)){
                    stop.ThrowIfCancellationRequested();
                    long len=File.Exists(work)?new FileInfo(work).Length:0;
                    if(len>a.Size)throw new IOException("下载大小超出预期 "+a.Name);
                    report(len,"下载中");
                }
                stop.ThrowIfCancellationRequested();
                return proc.ExitCode==0?"":"curl "+proc.ExitCode;
            } finally {
                if(!proc.HasExited){try{proc.Kill();proc.WaitForExit(3000);}catch(InvalidOperationException){}}
            }
        }
    }
    public string FileName(Part a){return Disk.In(cache,a.Hash+".part");}
    public void Drop(Part a,string work){
        if(work==FileName(a) && File.Exists(work)){
            Disk.NoLink(work);
            File.Delete(work);
        }
    }
    public string Get(Part a,Action<long,string> report){
        string cause="";
        foreach(string f in Candidates(a).Distinct(StringComparer.OrdinalIgnoreCase)){
            stop.ThrowIfCancellationRequested();
            if(!File.Exists(f))continue;
            Disk.NoLink(f);report(0,"校验本地包");
            if(Disk.Same(f,a.Size,a.Hash,stop))return f;
            cause="本地文件内容不同 "+a.Name+"。";
        }
        string part=FileName(a);
        Disk.NoLink(part);
        if(Disk.Same(part,a.Size,a.Hash,stop))return part;
        if(opts.Offline || a.Links.Length==0)throw new IOException(cause+(a.Own && a.Links.Length==0?"当前程序未绑定仓库。请从 Release 取得正式安装器，或把配套文件放在安装器旁边。":"离线包缺失。")+" 需要 "+a.Name+"，SHA-256 "+a.Hash);
        int normalLimit=Math.Max(3,a.Links.Length*2);
        int totalLimit=Math.Max(16,normalLimit),normalFailures=0;
        for(int turn=0;turn<totalLimit;turn++){
            stop.ThrowIfCancellationRequested();
            if(File.Exists(part)&&new FileInfo(part).Length>=a.Size)Drop(a,part);
            string url=a.Links[turn%a.Links.Length];
            string counter=turn==0?"":"  ·  第 "+(turn+1)+" 次尝试";
            string problem=Fetch(a,url,part,turn,delegate(long len,string hint){
                report(len,hint+counter);
            });
            if(File.Exists(part)&&new FileInfo(part).Length==a.Size){
                report(a.Size,"检查 SHA-256");
                if(Disk.Same(part,a.Size,a.Hash,stop))return part;
                problem="SHA-256 校验失败";
                Drop(a,part);
            } else if(problem==""||problem=="curl 33"||problem=="curl 63"||problem=="curl 36"){
                if(problem=="")problem="返回的内容不完整";
                Drop(a,part);
            }
            cause=problem+" · "+new Uri(url).Host;
            if(!Transient(problem) && ++normalFailures>=normalLimit)break;
            if(turn+1>=totalLimit)break;
            int delay=Math.Min(4000,800*(turn+1));
            Disk.NoLink(part);
            long done=File.Exists(part)?new FileInfo(part).Length:0;
            report(done,"正在重试  ·  "+cause);
            if(stop.WaitHandle.WaitOne(delay))stop.ThrowIfCancellationRequested();
        }
        throw new IOException(a.Name+" 下载未成功（"+cause+"）。\r\n请检查网络或代理，重新点安装即可续传。也可把对应原包命名为 "+a.Name+" 放在安装器旁。需要的 SHA-256 为 "+a.Hash+"。");
    }
 }
}
