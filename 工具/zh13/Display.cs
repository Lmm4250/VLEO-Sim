using System;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Reflection.Emit;
using System.Collections.Generic;
using System.Text;
using HarmonyLib;
using UnityEngine;
using KSP.Localization;

namespace VLEOChinese13 {
  // A late, display-only adapter. No config, save, assembly or simulation writes.
  [KSPAddon(KSPAddon.Startup.MainMenu,true)]
  public sealed class VLEOChineseDisplay : MonoBehaviour {
    static readonly Dictionary<MethodBase,Dictionary<int,string[]>> lookup = new Dictionary<MethodBase,Dictionary<int,string[]>>();
    static readonly HashSet<MethodBase> translated = new HashSet<MethodBase>();
    static bool once;
    static int literals;
    const string ID = "vleo.portable.v13.zhcn.labels";
    static string Decode(string s) {return Encoding.UTF8.GetString(Convert.FromBase64String(s));}
    static string SafeName(string s){return (s??"").Replace('_','.');}

    // Each entry is bound to a particular module build, method, ldstr index
    // and original string. A changed instruction stream is left untouched.
    internal static IEnumerable<CodeInstruction> Rewrite(IEnumerable<CodeInstruction> source,MethodBase original) {
      var code=source.ToList();
      Dictionary<int,string[]> rules;
      if(!lookup.TryGetValue(original,out rules))return code;
      var strings=code.Where(c=>c.opcode==OpCodes.Ldstr).ToArray();
      if(rules.Any(r=>r.Key<0||r.Key>=strings.Length||!object.Equals(strings[r.Key].operand,r.Value[0])))return code;
      foreach(var r in rules)strings[r.Key].operand=r.Value[1];
      if(translated.Add(original))literals+=rules.Count;
      return code;
    }
    internal static int Parts(string folder) {
      var tab=new Dictionary<string,string[]>(StringComparer.Ordinal);
      foreach(var line in File.ReadLines(Path.Combine(folder,"Titles.tsv"))){
        string[] row=line.Split('\t');
        if(row.Length==3)tab.Add(SafeName(row[0]),new[]{Decode(row[1]),Decode(row[2])});
      }
      int n=0;
      foreach(var p in PartLoader.LoadedPartsList){
        string[] row;
        if(p==null||!tab.TryGetValue(SafeName(p.name),out row)||p.title!=row[0])continue;
        p.title=row[1];n++;
      }
      return n;
    }
    internal static int EnglishFallbacks(string folder) {
      int n=0;
      var tags=Localizer.Tags;
      foreach(var line in File.ReadLines(Path.Combine(folder,"Existing.tsv"))){
        string[] row=line.Split('\t');
        string value;
        if(row.Length!=3||!tags.TryGetValue(row[0],out value)||value!=Decode(row[1]))continue;
        tags[row[0]]=Decode(row[2]);n++;
      }
      return n;
    }
    internal static int Menus(string folder) {
      var modules=new Dictionary<string,Module>(StringComparer.Ordinal);
      foreach(var a in AppDomain.CurrentDomain.GetAssemblies()){
        try{
          if(a.IsDynamic)continue;
          var mod=a.ManifestModule;
          modules[mod.ModuleVersionId.ToString("N")]=mod;
        }catch{}
      }
      int skipped=0;
      foreach(var line in File.ReadLines(Path.Combine(folder,"Menus.tsv"))){
        string[] r=line.Split('\t');Module mod;
        if(r.Length!=5||!modules.TryGetValue(r[0],out mod)){skipped++;continue;}
        try{
          MethodBase m=mod.ResolveMethod(int.Parse(r[1]));
          if(m==null||m.IsConstructor||m.ContainsGenericParameters||m.IsAbstract){skipped++;continue;}
          Dictionary<int,string[]> entries;
          if(!lookup.TryGetValue(m,out entries))lookup.Add(m,entries=new Dictionary<int,string[]>());
          entries.Add(int.Parse(r[2]),new[]{Decode(r[3]),Decode(r[4])});
        }catch{skipped++;}
      }
      var harmony=new Harmony(ID);
      var patch=new HarmonyMethod(typeof(VLEOChineseDisplay).GetMethod("Rewrite",BindingFlags.Static|BindingFlags.NonPublic));
      foreach(var kv in lookup){
        try{
          var prior=Harmony.GetPatchInfo(kv.Key);
          if(prior!=null&&prior.Transpilers.Count>0){skipped+=kv.Value.Count;continue;}
          harmony.Patch(kv.Key,transpiler:patch);
          if(!translated.Contains(kv.Key))skipped+=kv.Value.Count;
        }catch(Exception e){
          skipped+=kv.Value.Count;
          Debug.LogWarning("[VLEOChinese13] skipped "+kv.Key.DeclaringType+"."+kv.Key.Name+" "+e.GetType().Name);
        }
      }
      return skipped;
    }
    void Start(){
      if(once||!string.Equals(Localizer.CurrentLanguage,"zh-cn",StringComparison.OrdinalIgnoreCase))return;
      once=true;
      string folder=Path.Combine(KSPUtil.ApplicationRootPath,"GameData","VLEOChinese13","PluginData");
      int titles=0, skipped=0, fallback=0;
      try{fallback=EnglishFallbacks(folder);}catch(Exception e){Debug.LogWarning("[VLEOChinese13] texts skipped "+e.Message);}
      try{titles=Parts(folder);}catch(Exception e){Debug.LogWarning("[VLEOChinese13] titles skipped "+e.Message);}
      try{skipped=Menus(folder);}catch(Exception e){Debug.LogWarning("[VLEOChinese13] menus skipped "+e.Message);}
      Debug.Log("[VLEOChinese13] zh-cn dictionary="+fallback+" titles="+titles+" methods="+translated.Count+" menuSites="+literals+" skipped="+skipped);
    }
  }
}
