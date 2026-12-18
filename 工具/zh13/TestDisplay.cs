// Offline test doubles. No Unity, game assembly or plugin is launched.
using System;
using System.Collections.Generic;
using System.Linq;
using System.IO;
using System.Reflection;
using System.Reflection.Emit;
using System.Text;
using HarmonyLib;
using VLEOChinese13;
namespace UnityEngine {
  public class MonoBehaviour {}
  public static class Debug {
    public static void Log(string s){Console.WriteLine(s);}
    public static void LogWarning(string s){throw new Exception(s);}
  }
}
public class KSPAddon : Attribute {
  public enum Startup {MainMenu}
  public KSPAddon(Startup a,bool b){}
}
public static class KSPUtil {public static string ApplicationRootPath;}
namespace KSP.Localization {
  public static class Localizer {
    public static string CurrentLanguage;
    public static readonly Dictionary<string,string> Tags=new Dictionary<string,string>();
  }
}
public class AvailablePart {public string name,title;}
public static class PartLoader {public static List<AvailablePart> LoadedPartsList=new List<AvailablePart>();}
public class TestDisplay {
  static void Check(bool v,string s){if(!v)throw new Exception(s);}
  static string Decode(string s){return Encoding.UTF8.GetString(Convert.FromBase64String(s));}
  public static void Main(string[] args){
    AppDomain.CurrentDomain.AssemblyResolve+=(o,e)=>new AssemblyName(e.Name).Name=="0Harmony"?Assembly.LoadFrom(Path.GetFullPath(args[0])):null;
    Test(args[1]);
  }
  static void Test(string dir){
    KSPUtil.ApplicationRootPath=dir;
    var folder=Path.Combine(dir,"GameData","VLEOChinese13","PluginData");
    Func<string,List<string[]>> open=n=>File.ReadAllLines(Path.Combine(folder,n+".tsv"))
      .Select(line=>line.Split('\t')).ToList();
    var titles=open("Titles");var existing=open("Existing");var sites=open("Menus");
    foreach(var r in titles)PartLoader.LoadedPartsList.Add(new AvailablePart{name=r[0].Replace('_','.'),title=Decode(r[1])});
    foreach(var r in existing)KSP.Localization.Localizer.Tags.Add(r[0],Decode(r[1]));
    var pt=PartLoader.LoadedPartsList[0];pt.title="已有中文";
    KSP.Localization.Localizer.Tags[existing[0][0]]="已有中文";
    KSP.Localization.Localizer.CurrentLanguage="en-us";
    typeof(VLEOChineseDisplay).GetMethod("Start",BindingFlags.NonPublic|BindingFlags.Instance).Invoke(new VLEOChineseDisplay(),null);
    Check(PartLoader.LoadedPartsList[1].title==Decode(titles[1][1]),"language guard");
    Check(VLEOChineseDisplay.Parts(folder)==titles.Count-1&&pt.title=="已有中文","part guard");
    Check(VLEOChineseDisplay.Parts(folder)==0,"title idempotence");
    Check(VLEOChineseDisplay.EnglishFallbacks(folder)==existing.Count-1&&KSP.Localization.Localizer.Tags[existing[0][0]]=="已有中文","dictionary guard");
    Check(VLEOChineseDisplay.EnglishFallbacks(folder)==0,"dictionary idempotence");
    MethodBase target=typeof(TestDisplay).GetMethod("Main",BindingFlags.Public|BindingFlags.Static);
    var look=(Dictionary<MethodBase,Dictionary<int,string[]>>)typeof(VLEOChineseDisplay).GetField("lookup",BindingFlags.Static|BindingFlags.NonPublic).GetValue(null);
    int verified=0;
    foreach(var grp in sites.GroupBy(r=>r[0]+"-"+r[1])){
      var tbl=grp.ToDictionary(r=>int.Parse(r[2]),r=>new[]{Decode(r[3]),Decode(r[4])});
      look[target]=tbl;
      var fake=Enumerable.Range(0,tbl.Keys.Max()+2).Select(i=>new CodeInstruction(OpCodes.Ldstr,tbl.ContainsKey(i)?tbl[i][0]:"raw")).ToList();
      fake.Insert(0,new CodeInstruction(OpCodes.Ldc_I4,12345));
      var first=tbl.Keys.Min();
      fake[first+1].operand="changed";
      var before=fake.Select(c=>c.operand).ToArray();
      var untouched=VLEOChineseDisplay.Rewrite(fake,target).ToArray();
      Check(before.SequenceEqual(untouched.Select(c=>c.operand)),"mismatch");
      fake[first+1].operand=tbl[first][0];
      var after=VLEOChineseDisplay.Rewrite(fake,target).ToArray();
      Check((int)after[0].operand==12345&&after.Length==before.Length,"instruction shape");
      for(int i=1;i<after.Length;i++){
        Check(after[i].opcode==OpCodes.Ldstr&&(string)after[i].operand==(tbl.ContainsKey(i-1)?tbl[i-1][1]:"raw"),"literal");
      }
      verified+=tbl.Count;
    }
    Console.WriteLine("PASS locale, conditional titles="+titles.Count+", key guards="+existing.Count+", UI literals="+verified+", mismatch and repeat checks.");
  }
}
