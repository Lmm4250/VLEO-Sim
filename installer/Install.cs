using System;
using System.Linq;
using System.IO;
using System.IO.Compression;
using System.Text;
using System.Collections.Generic;
using System.Diagnostics;
using System.Threading;
namespace VleoSetup {
 internal sealed class Options {
    public string Source="",Target="",Pool="",Map="";
    public bool Offline,Keep,CheckOnly;
 }
 internal sealed class Installation {
    readonly Catalog cat;
    readonly Options o;
    readonly CancellationToken stop;
    readonly Action<double,string,string> notify;
    string src,dest,work,tree,cache;
    readonly HashSet<string> ready=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    readonly Stopwatch clock=Stopwatch.StartNew();
    long last=-5000;
    public Installation(Catalog c,Options options,CancellationToken token,Action<double,string,string> progress){
        cat=c;o=options;stop=token;notify=progress;
    }
    void Report(double p,string s,string detail,bool force=false){
        stop.ThrowIfCancellationRequested();
        if(!force && clock.ElapsedMilliseconds-last<220)return;
        last=clock.ElapsedMilliseconds;notify(Math.Min(1,p),s,detail);
    }
    string StockPath(Item f){return Disk.In(src,f.Name.Substring(7));}
    void Host(){
        Report(0,"检查原版与两项 DLC","读取游戏版本和本地文件，不改动原版。",true);
        src=Disk.Full(o.Source);Disk.Basic(src);
        long sum=cat.Stock.Sum(x=>x.Size),done=0;
        var dirs=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var faults=new List<string>();int k=0;
        foreach(Item f in cat.Stock.OrderByDescending(z=>z.Name.EndsWith("buildID64.txt") || z.Name.EndsWith("KSP_x64.exe"))){
            stop.ThrowIfCancellationRequested();
            string p=StockPath(f);
            if(dirs.Add(Path.GetDirectoryName(p)))Disk.NoLink(Path.GetDirectoryName(p));
            if(!File.Exists(p) || (File.GetAttributes(p)&FileAttributes.ReparsePoint)!=0 || !Disk.Same(p,f.Size,f.Hash,stop)){
                faults.Add(f.Name.Substring(7));
                if(faults.Count==3)break;
            }
            done+=f.Size;++k;
            Report(.07*done/sum,"检查原版与两项 DLC",k.ToString("N0")+" / "+cat.Stock.Count.ToString("N0")+"   ·   "+Path.GetFileName(p));
        }
        if(faults.Count!=0)throw new InvalidDataException("本地原版或 DLC 与 KSP 1.12.5 简体中文 Steam 版不一致。\r\n"+String.Join("\r\n",faults)+"\r\n请核对游戏版本、语言与两项 DLC，必要时先备份自己的更改，再从 Steam 验证游戏文件。");
        Report(.07,"原版校验通过",cat.Stock.Count.ToString("N0")+" 个文件与参考版本一致。",true);
    }
    void Paths(){
        dest=Disk.Full(o.Target);src=Disk.Full(o.Source);
        if(dest.Length>70)throw new IOException("请选较短的目标路径，建议 D:\\VLEO-13。");
        foreach(string n in cat.Files.Keys)Disk.In(dest+".v13-work\\tree",n);
        work=dest+".v13-work";tree=Disk.In(work,"tree");cache=Disk.In(work,"cache");
        if(Disk.Overlap(src,dest)||Disk.Overlap(src,work)||
           Disk.Inside(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'),dest)||
           Disk.Inside(AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\'),work))
            throw new IOException("目标、安装器位置和原版游戏需要分开。请选择独立的新目录。");
        if(!String.IsNullOrWhiteSpace(o.Pool)){
            o.Pool=Disk.Full(o.Pool);
            if(Disk.Overlap(work,o.Pool)||Disk.Overlap(dest,o.Pool))throw new IOException("离线包和目标需要分开。");
        }
        Disk.NoLink(dest);Disk.NoLink(work);Disk.RejectExisting(dest);
        var drive=new DriveInfo(Path.GetPathRoot(dest));
        if(!drive.IsReady || drive.DriveType!=DriveType.Fixed || !drive.DriveFormat.Equals("NTFS",Disk.CI))
            throw new IOException("请选择本机 NTFS 固定磁盘，中文路径兼容和断点恢复需要此格式。");
    }
    string Marker {get{return Disk.In(work,"owner.txt");}}
    string Mark {get{return "VLEO Sim "+Catalog.Tag+"\n"+dest+"\n"+cat.Files["核对/文件清单.sha256"].Hash;}}
    void Guard(){
        Disk.NoLink(work);Disk.NoLink(Marker);
        if(!File.Exists(Marker)||new FileInfo(Marker).Length>1000||File.ReadAllText(Marker,Encoding.UTF8)!=Mark)
            throw new IOException("同名工作目录没有匹配的安装记录。为保护已有文件，请另选新目录。");
    }
    void Init(){
        if(!Directory.Exists(work)){
            Directory.CreateDirectory(work);Disk.NoLink(work);
            using(var s=new FileStream(Marker,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            using(var w=new StreamWriter(s,Encoding.UTF8))w.Write(Mark);
        }
        Guard();
        foreach(var p in new[]{tree,cache,Disk.In(work,"scratch")}){Disk.NoLink(p);Directory.CreateDirectory(p);}
    }
    IEnumerable<string> EnumerateTree(string folder){
        foreach(var path in Directory.EnumerateFileSystemEntries(folder)){
            var mode=File.GetAttributes(path);
            if((mode&FileAttributes.ReparsePoint)!=0)throw new IOException("临时目录中存在链接，已停止。");
            if((mode&FileAttributes.Directory)==0)yield return path;
            else foreach(var p in EnumerateTree(path))yield return p;
        }
    }
    void ScanPartial(){
        long bytes=0;
        foreach(string path in EnumerateTree(tree)){
            string n=path.Substring(tree.Length+1).Replace('\\','/');
            Item f;
            if(!cat.Files.TryGetValue(n,out f))throw new IOException("临时副本中出现清单外文件。请先保留这个目录，另选新位置。\r\n"+n);
            Report(.07,"检查上次中断的位置",n);
            if(Disk.Same(path,f.Size,f.Hash,stop)){ready.Add(f.Name);bytes+=f.Size;}
            else{
                // Preserve the broken file as a separate recovery copy, never overwrite it.
                string save=Disk.In(work,"scratch/"+Guid.NewGuid().ToString("N")+".saved");
                if(!Disk.Inside(path,tree))throw new IOException("恢复路径异常。");
                File.Move(path,save);
            }
        }
        long reserve=o.Keep?cat.Traffic:cat.Parts.Max(p=>p.Size);
        long needed=cat.Total-bytes+reserve+1536L*1048576;
        long free=new DriveInfo(Path.GetPathRoot(dest)).AvailableFreeSpace;
        if(needed>free)throw new IOException("空间不足。预计还需 "+Catalog.GiB(needed)+"，可用 "+Catalog.GiB(free)+"。请改选其他磁盘，原版未变动。");
    }
    void Save(Item f,Stream input){
        string p=Disk.In(tree,f.Name);
        string parent=Path.GetDirectoryName(p);
        if(!Directory.Exists(parent)){Disk.NoLink(parent);Directory.CreateDirectory(parent);}
        string tmp=Disk.In(work,"scratch/"+Guid.NewGuid().ToString("N")+".tmp");
        bool created=false;
        try{
            string digest;
            using(var output=new FileStream(tmp,FileMode.CreateNew,FileAccess.Write,FileShare.None,262144,FileOptions.SequentialScan)){
                created=true;digest=Disk.Digest(input,output,f.Size,stop,null);
            }
            if(digest!=f.Hash)throw new InvalidDataException("释放的文件与参考哈希不一致 "+f.Name);
            File.Move(tmp,p);created=false;ready.Add(f.Name);
        }finally{if(created && File.Exists(tmp))File.Delete(tmp);}
    }
    void Stock(){
        long all=cat.Stock.Sum(x=>x.Size),n=0;
        foreach(Item f in cat.Stock){
            if(!ready.Contains(f.Name))using(var s=Disk.Read(StockPath(f)))Save(f,s);
            n+=f.Size;
            Report(.07+.12*n/all,"建立独立的游戏副本","只取原版和已购买的扩展   ·   "+Path.GetFileName(f.Name));
        }
    }
    static string Amount(long value,long size){
        double unit=size<1048576?1024d:1048576d;
        return (value/unit).ToString("0.0")+" / "+(size/unit).ToString("0.0")+(size<1048576?" KiB":" MiB");
    }
    void Rebuild(Network net){
        if(cat.Products.All(f=>ready.Contains(f.Name)))return;
        var raw=new Dictionary<Part,string>();int i=0;
        foreach(var a in cat.Parts.Where(p=>p.Native)){
            ++i;string label=i+" / 7   ·   "+a.Info;
            Report(.80+.01*(i-1),"获取科学模型与便携工具",label,true);
            raw.Add(a,net.Get(a,delegate(long n,string hint){
                Report(.80+.01*(i-1+n/(double)a.Size),hint,label+"   ·   "+Amount(n,a.Size));
            }));
        }
        Report(.87,"在本机构建科学模型","准备临时编译器，不修改系统环境。",true);
        var parent=Disk.In(work,"scratch");
        string job=Disk.In(parent,"job-"+Guid.NewGuid().ToString("N").Substring(0,12));
        if(Directory.Exists(job)||File.Exists(job))throw new IOException("无法创建独立构建目录。");
        Disk.NoLink(parent);Directory.CreateDirectory(job);
        string inputs=Disk.In(job,"inputs.tsv"),build=Disk.In(job,"run");
        Directory.CreateDirectory(build);
        try{
            File.WriteAllLines(inputs,raw.Select(a=>a.Key.Info+"\t"+a.Value),new UTF8Encoding(false));
            string py=Disk.In(tree,"runtime/python.exe");
            string code=Disk.In(tree,"许可与对应源码/构建/rebuild.py");
            var pi=new ProcessStartInfo(py,"-I -B -X utf8 \""+code+"\" \""+tree+"\" \""+inputs+"\" \""+build+"\""){
                WorkingDirectory=job,UseShellExecute=false,CreateNoWindow=true,
                RedirectStandardError=true,RedirectStandardOutput=true,
                StandardOutputEncoding=Encoding.UTF8,StandardErrorEncoding=Encoding.UTF8
            };
            pi.EnvironmentVariables["TEMP"]=job;pi.EnvironmentVariables["TMP"]=job;
            pi.EnvironmentVariables["PATH"]=Environment.SystemDirectory;
            using(var proc=Process.Start(pi)){
                var err=proc.StandardError.ReadToEndAsync();var stdout=proc.StandardOutput.ReadToEndAsync();
                // Allow a running compiler to finish and release its temporary toolchain on cancellation.
                var watch=Stopwatch.StartNew();
                while(!proc.WaitForExit(400)){
                    if(!stop.IsCancellationRequested)
                       Report(.87,"在本机构建科学模型","编译和复核 7 个模块   ·   "+(long)watch.Elapsed.TotalSeconds+" 秒");
                }
                string messages=err.GetAwaiter().GetResult();stdout.GetAwaiter().GetResult();
                stop.ThrowIfCancellationRequested();
                if(proc.ExitCode!=0){
                    string last=messages.Trim().Split('\n').LastOrDefault()??"";
                    if(last.Length>280)last=last.Substring(0,280);
                    throw new IOException("模型构建未通过。请检查目标盘的空间与写入权限，优先选择如 D:\\VLEO-13 的短路径。没有启用简化模型。\r\n"+last);
                }
            }
            string output=Disk.In(build,"out");
            foreach(var f in cat.Products){
                if(ready.Contains(f.Name))continue;
                string p=Disk.In(output,f.Name);Disk.NoLink(p);
                using(var s=Disk.Read(p))Save(f,s);
            }
            if(!o.Keep)foreach(var entry in raw)net.Drop(entry.Key,entry.Value);
        }finally{
            // Only our fresh random job folder can be disposed. Never follow junctions.
            if(Directory.Exists(job) && Path.GetDirectoryName(job).Equals(parent,Disk.CI)
                && Path.GetFileName(job).StartsWith("job-",StringComparison.Ordinal)
                && parent==Disk.In(work,"scratch") && work==dest+".v13-work"){
                Guard();Disk.NoLink(job);
                foreach(var child in EnumerateTree(job))if(!Disk.Inside(child,job))throw new IOException("暂存文件路径异常。");
                Directory.Delete(job,true);
            }
        }
    }
    void Packages(){
        var net=new Network(o,cache,stop);
        long total=cat.Parts.Where(x=>!x.Native).Sum(x=>x.Size),done=0;int i=0;
        foreach(Part a in cat.Parts.Where(x=>!x.Native).OrderBy(x=>x.Own?0:1).ThenBy(x=>x.Size)){
            ++i;
            if(a.Files.All(f=>ready.Contains(f.Name))){done+=a.Size;continue;}
            string label=i+" / "+cat.Parts.Count(x=>!x.Native)+"   ·   "+a.Info;
            Report(.19+.61*done/total,"准备模组、地图和仿真组件",label,true);
            string zip=net.Get(a,delegate(long len,string hint){
                Report(.19+.61*(done+.68*len)/total,hint,label+"   ·   "+Amount(len,a.Size));
            });
            using(var s=Disk.Read(zip))
            using(var z=new ZipArchive(s,ZipArchiveMode.Read)){
                int j=0;
                foreach(Item f in a.Files){
                    stop.ThrowIfCancellationRequested();
                    ++j;
                    if(ready.Contains(f.Name))continue;
                    if(f.Index<0||f.Index>=z.Entries.Count)throw new InvalidDataException("压缩包目录不匹配 "+a.Name);
                    var member=z.Entries[f.Index];
                    if((f.Fix.Length==0 && member.Length!=f.Size)||(f.Fix.Length!=0&&member.Length>400000))
                        throw new InvalidDataException("压缩包成员长度不一致 "+f.Name);
                    // Never use an upstream path as an output path.
                    using(var input=member.Open()){
                        if(f.Fix.Length>0)using(var modified=Disk.Patch(input,f))Save(f,modified);
                        else Save(f,input);
                    }
                    Report(.19+.61*(done+a.Size*(.68+.32*j/a.Files.Count))/total,"安装并逐项校验",label+"   ·   "+j+" / "+a.Files.Count);
                }
            }
            if(!o.Keep)net.Drop(a,zip);
            done+=a.Size;
        }
        Rebuild(net);
    }
    void Verify(){
        long bytes=0,total=cat.Total;int count=0;
        Report(.88,"完整复核","正在按文件清单复读安装结果。",true);
        foreach(string p in EnumerateTree(tree)){
            string key=p.Substring(tree.Length+1).Replace('\\','/');
            Item f;
            if(!cat.Files.TryGetValue(key,out f) || !Disk.Same(p,f.Size,f.Hash,stop))throw new InvalidDataException("最终校验不符 "+key);
            bytes+=f.Size;count++;
            Report(.88+.119*bytes/total,"完整复核",count.ToString("N0")+" / "+cat.Files.Count.ToString("N0")+"   ·   "+Path.GetFileName(key));
        }
        if(count!=cat.Files.Count||bytes!=total)throw new InvalidDataException("安装清单不完整。");
    }
    public void Run(){
        if(o.CheckOnly){Host();notify(1,"原版检查完成","未改动任何文件。");return;}
        Paths();Host();Init();
        using(var locked=new FileStream(Disk.In(work,"running.lock"),FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.None)){
            Guard();ScanPartial();Stock();Packages();
            foreach(string d in cat.Dirs)Directory.CreateDirectory(Disk.In(tree,d));
            Verify();
            stop.ThrowIfCancellationRequested();
            Guard();Disk.NoLink(tree);Disk.NoLink(dest);Disk.RejectExisting(dest);
            if(tree!=Disk.In(work,"tree")||work!=dest+".v13-work"||Disk.Overlap(src,dest))throw new InvalidDataException("最终路径不匹配。");
            Directory.Move(tree,dest);
        }
        notify(1,"安装完成",cat.Files.Count.ToString("N0")+" 个文件全部通过 SHA-256。打开启动台开始使用。");
    }
 }
}
