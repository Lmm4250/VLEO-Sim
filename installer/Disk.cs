using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
namespace VleoSetup {
 internal static class Disk {
    public static readonly StringComparison CI=StringComparison.OrdinalIgnoreCase;
    public static string Full(string s){
        if(String.IsNullOrWhiteSpace(s))throw new IOException("请先选择目录。");
        string v=Path.GetFullPath(s.Trim().Trim('"')).TrimEnd('\\');
        if(!Regex.IsMatch(v,@"^[A-Za-z]:\\")||v.Substring(3).IndexOf(':')>=0 ||
           v.Split('\\').Any(t=> t!=t.Trim()||t.EndsWith(".")))throw new IOException("请选择本地磁盘上的子目录。");
        if(v.Length>225)throw new IOException("路径太长，请选择更短的目录。");
        return v;
    }
    public static bool Inside(string f,string root){
        return f.Equals(root,CI)||f.StartsWith(root+"\\",CI);
    }
    public static bool Overlap(string a,string b){return Inside(a,b)||Inside(b,a);}
    public static string In(string root,string relative){
        string v=Path.GetFullPath(Path.Combine(root,relative.Replace('/','\\')));
        if(!v.StartsWith(root+"\\",CI)||v.Length>=255)throw new IOException("路径过长或超出安装目录 "+relative);
        return v;
    }
    public static void NoLink(string path){
        string x=Path.GetFullPath(path);
        while(x!=null){
            try{if((File.GetAttributes(x)&FileAttributes.ReparsePoint)!=0)throw new IOException("请选择真实目录，检测到链接 "+x);}
            catch(FileNotFoundException){}catch(DirectoryNotFoundException){}
            x=Path.GetDirectoryName(x);
        }
    }
    public static string PickSteam(){
        var candidates=new List<string>();
        try{
            string v=Microsoft.Win32.Registry.GetValue(@"HKEY_CURRENT_USER\Software\Valve\Steam","SteamPath","") as string;
            if(!String.IsNullOrEmpty(v))candidates.Add(v);
        } catch(Exception){}
        foreach(string d in Environment.GetLogicalDrives().OrderBy(p=>p.StartsWith("D",CI)?0:1)){
            try {if(new DriveInfo(d).DriveType!=DriveType.Fixed)continue;}catch(Exception){continue;}
            foreach(string s in new[]{@"Program Files (x86)\Steam",@"Program Files\Steam","Steam","SteamLibrary"})candidates.Add(Path.Combine(d,s));
        }
        foreach(string t in candidates.ToArray()){
            try {
                string v=Path.Combine(t,@"steamapps\libraryfolders.vdf");
                if(!File.Exists(v))continue;
                foreach(Match m in Regex.Matches(File.ReadAllText(v),"\"path\"\\s+\"([^\"]+)\"")){
                    string q=m.Groups[1].Value.Replace(@"\\",@"\");
                    if(Regex.IsMatch(q,@"^[a-zA-Z]:\\"))candidates.Add(q);
                }
            } catch(Exception){}
        }
        foreach(string d in candidates.Distinct(StringComparer.OrdinalIgnoreCase)){
            try {
                string p=Full(Path.Combine(d,@"steamapps\common\Kerbal Space Program"));
                if(File.Exists(Path.Combine(p,"KSP_x64.exe")))return p;
            }catch(Exception){}
        }
        return "";
    }
    public static string Destination(){
        foreach(string d in new[]{@"D:\",@"E:\"})try{
            var v=new DriveInfo(d);
            if(v.IsReady && v.DriveType==DriveType.Fixed && v.AvailableFreeSpace>=32L*1073741824)return d+"VLEO-13";
        }catch(Exception){}
        return Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile),"VLEO-13");
    }
    public static void Basic(string p){
        if(!Directory.Exists(p) || !File.Exists(In(p,"KSP_x64.exe")))throw new IOException("请选含 KSP_x64.exe 的 KSP 1 游戏目录，不要选 GameData 或 Steam 根目录。");
        NoLink(p);
        foreach(string q in new[]{"MakingHistory","Serenity"})if(!Directory.Exists(In(p,"GameData/SquadExpansion/"+q)))
            throw new IOException("缺少 "+(q=="MakingHistory"?"Making History":"Breaking Ground")+"。请在 Steam 的“属性 → DLC”中安装后重试。");
        string key=In(p,"buildID64.txt");
        NoLink(key);
        if(!File.Exists(key)||new FileInfo(key).Length>32768)throw new IOException("缺少版本文件 buildID64.txt，请检查游戏安装。");
        string b=File.ReadAllText(key);
        if(!Regex.IsMatch(b,@"(?im)^build id\s*=\s*0?3190\s*$"))throw new IOException("此版本只验证了 Windows x64 的 KSP 1.12.5（3190）。");
        if(!Regex.IsMatch(b,@"(?im)^language\s*=\s*zh-cn\s*$"))throw new IOException("请在 Steam 属性中把 KSP 语言切换为简体中文并完成更新，再重新运行安装器。");
    }
    public static void RejectExisting(string final){
        if(File.Exists(final)||Directory.Exists(final))throw new IOException("目标已经存在。为保护存档，不合并、不覆盖。请另选新目录，已有完整安装可直接双击其中的“启动仿真.cmd”。");
    }
    public static FileStream Read(string f){return new FileStream(f,FileMode.Open,FileAccess.Read,FileShare.Read,262144,FileOptions.SequentialScan);}
    [ThreadStatic]static byte[] buffer;
    public static string Digest(Stream source,Stream output,long expect,CancellationToken stop,Action<long> progress){
        if(buffer==null)buffer=new byte[262144];byte[] b=buffer;
        long done=0;int n;
        using(var hash=new SHA256Cng()){
            while((n=source.Read(b,0,b.Length))!=0){
                stop.ThrowIfCancellationRequested();done+=n;
                if(done>expect)throw new InvalidDataException("文件超过清单规定的大小。");
                hash.TransformBlock(b,0,n,null,0);
                if(output!=null)output.Write(b,0,n);
                if(progress!=null)progress(n);
            }
            if(done!=expect)throw new InvalidDataException("文件长度不符。需要 "+expect+" 字节，实际 "+done+" 字节。");
            hash.TransformFinalBlock(new byte[0],0,0);
            return BitConverter.ToString(hash.Hash).Replace("-","").ToLowerInvariant();
        }
    }
    public static bool Same(string path,long size,string hash,CancellationToken token){
        if(!File.Exists(path)||new FileInfo(path).Length!=size)return false;
        using(var s=Read(path))return Digest(s,null,size,token,null)==hash;
    }
    public static MemoryStream Patch(Stream input,Item item){
        if(item.Fix.Length<2 || item.Size>400000 || item.Index<0)throw new InvalidDataException("补丁格式错误。");
        byte[] data;
        using(var ms=new MemoryStream()){
            input.CopyTo(ms);data=ms.ToArray();
        }
        if(item.Fix[0]!=0){
            Encoding raw=Encoding.GetEncoding(28591);
            string v=raw.GetString(data).Replace("\r\n","\n");
            data=raw.GetBytes(item.Fix[0]==2?v.Replace("\n","\r\n"):v);
        }
        var target=new MemoryStream();
        using(var stream=new MemoryStream(item.Fix))
        using(var rd=new BinaryReader(stream)){
            stream.Position=1;
            while(stream.Position<stream.Length){
                int start=rd.ReadInt32(),count=rd.ReadInt32();
                if(count<0||target.Length+count>item.Size || start<-1 || start>data.Length-count && start>=0)throw new InvalidDataException("补丁范围错误。");
                if(start==-1)target.Write(rd.ReadBytes(count),0,count);else target.Write(data,start,count);
            }
        }
        target.Position=0;return target;
    }
 }
}
