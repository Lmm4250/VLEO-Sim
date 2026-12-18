using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Reflection;
using System.Text;
using System.Text.RegularExpressions;
namespace VleoSetup {
 internal sealed class Part {
    public string Name, Hash;
    public long Size;
    public string[] Links;
    public bool Own, Native;
    public readonly List<Item> Files=new List<Item>();
    public string Info {get {return Path.GetFileNameWithoutExtension(Name);}}
 }
 internal sealed class Item {
    public string Name, Hash, Source;
    public long Size;
    public int Index;
    public byte[] Fix;
 }
 internal sealed class Catalog {
    public const string Tag="v13.0.0";
    static readonly Regex Hex = new Regex("^[0-9a-f]{64}$",RegexOptions.CultureInvariant);
    public readonly List<Part> Parts=new List<Part>();
    public readonly List<Item> Stock=new List<Item>();
    public readonly List<Item> Products=new List<Item>();
    public readonly Dictionary<string,Item> Files=new Dictionary<string,Item>(StringComparer.OrdinalIgnoreCase);
    public readonly List<string> Dirs=new List<string>();
    public readonly string Repo;
    public long Total { get{return Files.Values.Sum(x=>x.Size);} }
    public long Traffic { get{return Parts.Sum(x=>x.Size);} }
    public string BaseUrl { get{return Repo==""?"":"https://github.com/"+Repo+"/releases/download/"+Tag+"/";} }
    public static string GiB(long n){return (n/1073741824d).ToString("F2",CultureInfo.InvariantCulture)+" GiB";}
    static Stream Resource(string key){
        Stream s=Assembly.GetExecutingAssembly().GetManifestResourceStream(key);
        if(s==null)throw new InvalidDataException("缺少内置清单 "+key);
        return s;
    }
    public static void CheckName(string n){
        if (String.IsNullOrEmpty(n) || Path.IsPathRooted(n) || n.IndexOf('\\')>=0 ||
            n.Split('/').Any(t=>t=="" || t.Trim()!=t || t.EndsWith(".") ||
                t.IndexOfAny(Path.GetInvalidFileNameChars())>=0 ||
                Regex.IsMatch(t,@"^(con|prn|aux|nul|com[0-9]|lpt[0-9])(\.|$)",RegexOptions.IgnoreCase)))
            throw new InvalidDataException("清单中的路径无效 "+n);
    }
    public Catalog(){
        using(var r=new StreamReader(Resource("repo"),Encoding.UTF8))Repo=r.ReadToEnd().Trim();
        if(Repo!="" && !Regex.IsMatch(Repo,@"^[a-zA-Z0-9][\w-]{0,38}/[a-zA-Z0-9_.-]{1,100}$"))throw new InvalidDataException("仓库地址异常");
        var lookup=new Dictionary<string,Part>();
        using(var r=new StreamReader(new GZipStream(Resource("vleo"),CompressionMode.Decompress),new UTF8Encoding(false,true))){
            string[] head=r.ReadLine().Split('\t');
            if(head[0]!="V"||head[1]!="13"||head[2]!=Tag)throw new InvalidDataException("清单版本与程序不同");
            string line;
            while((line=r.ReadLine())!=null){
                string[] v=line.Split('\t');
                if(v[0]=="D"){CheckName(v[1]);Dirs.Add(v[1]);continue;}
                CheckName(v[3]);
                long size=long.Parse(v[2],CultureInfo.InvariantCulture);
                if(size<0||!Hex.IsMatch(v[1]))throw new InvalidDataException("无效文件指纹");
                if(v[0]=="A"||v[0]=="N"){
                    if(!Regex.IsMatch(v[3],@"^[\w.-]+\.(zip|txt)$"))throw new InvalidDataException("异常压缩包名");
                    bool own=v[4]=="@";
                    string[] urls=own?(Repo==""?new string[0]:new[]{BaseUrl+v[3]}):v.Skip(4).ToArray();
                    foreach(string url in urls) {
                        var u=new Uri(url,UriKind.Absolute);
                        if(u.Scheme!="https" || u.UserInfo!="" || u.IsLoopback || (u.Query!="" && u.Host!="drive.usercontent.google.com") ||
                            !Regex.IsMatch(url,@"^https://[a-zA-Z0-9%._()':/+~?=&-]+$"))throw new InvalidDataException("来源不是公开的 HTTPS 地址");
                    }
                    var part=new Part{Hash=v[1],Size=size,Name=v[3],Own=own,Native=v[0]=="N",Links=urls};
                    lookup.Add(part.Hash,part); Parts.Add(part);
                } else if(v[0]=="F"){
                    var f=new Item{Name=v[3],Hash=v[1],Size=size,Source=v[4],Index=int.Parse(v[5],CultureInfo.InvariantCulture),Fix=Convert.FromBase64String(v[6])};
                    Files.Add(f.Name,f);
                    if(f.Source=="-"){
                        if(!f.Name.StartsWith("KSP-RO/",StringComparison.Ordinal) || f.Index!=-1)throw new InvalidDataException("异常宿主条目");
                        Stock.Add(f);
                    }else if(f.Source=="+")Products.Add(f);
                    else lookup[f.Source].Files.Add(f);
                }else throw new InvalidDataException("错误清单行");
            }
            if(Files.Count!=int.Parse(head[3])||Stock.Count!=int.Parse(head[4])||Parts.Count!=int.Parse(head[5])||
               Stock.Count!=3935||Parts.Any(x=>!x.Native && x.Files.Count==0)||Parts.Count(x=>!x.Own && !x.Native)!=108 ||
               Parts.Count(x=>x.Native)!=7 || Products.Count!=75)throw new InvalidDataException("清单不完整");
        }
    }
 }
}
