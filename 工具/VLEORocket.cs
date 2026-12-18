using System;
using System.Linq;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
namespace VLEOOrbitLab {
  // Only for the optional stand-alone rocket sandbox. Never spawns a craft,
  // starts a flight, or touches any save selected from KSP's normal menu.
  [KSPAddon(KSPAddon.Startup.SpaceCentre,false)]
  public sealed class RocketSandbox : MonoBehaviour {
    void OnApplicationQuit(){Cleanup.quitting=true;}
    // KSP stores underscores in PART names as dots in the editor and craft files.
    static string Id(string name){return (name??"").Replace('_','.');}
    static void CheckExtras(AvailablePart[] selectable){
      var loaded=PartLoader.LoadedPartsList.Where(p=>p!=null&&p.partPrefab!=null).ToArray();
      foreach(string pack in new[]{"KCLV","KCDE","KCHS"}){
        Func<AvailablePart,bool> member=p=>Id(p.name).StartsWith(pack+".",StringComparison.Ordinal);
        var visible=selectable.Where(member).ToArray();
        Func<string,int> withModule=tag=>visible.Count(p=>p.partPrefab.Modules.Cast<PartModule>()
          .Any(m=>m!=null&&m.moduleName!=null&&m.moduleName.StartsWith(tag,StringComparison.Ordinal)));
        Lab.Log("KIU pack="+pack+" prefabs="+loaded.Count(member)+" selectable="+visible.Length+
          " engines="+withModule("ModuleEngines")+" engineRF="+withModule("ModuleEnginesRF")+
          " engineConfigs="+withModule("ModuleEngineConfigs")+" tanks="+withModule("ModuleFuelTanks")+
          " command="+withModule("ModuleCommand")+" antenna="+withModule("ModuleRealAntenna")+
          " crew="+visible.Count(p=>p.partPrefab.CrewCapacity>0)+" waterfall="+withModule("ModuleWaterfallFX")+
          " tqSwitch="+withModule("ModuleTQEngineModeSwitch")+" unifiedGimbal="+withModule("ModuleUnifiedGimbalController")+
          " interstage="+withModule("MyInterstage")+" deployAero="+withModule("ModuleDeployableAero"));
      }
      var assemblies=AppDomain.CurrentDomain.GetAssemblies().Select(a=>a.GetName().Name).ToArray();
      Lab.Log("Extras assemblies "+string.Join(" ",new[]{"KIU","DeployableAeroSurfaces","TUFX","Firefly","FireflyAPI","TextureReplacer"}
        .Select(n=>n+"="+assemblies.Count(x=>string.Equals(n,x,StringComparison.OrdinalIgnoreCase))).ToArray()));
      var known=new HashSet<string>(loaded.Select(p=>Id(p.name)));
      var shown=new HashSet<string>(selectable.Select(p=>Id(p.name)));
      string dir=Path.Combine(Lab.Root,"Ships","VAB");
      var files=Directory.Exists(dir)?Directory.GetFiles(dir,"KIU-*.craft"):new string[0];
      int references=0,missing=0,hidden=0,invalid=0;
      foreach(string file in files.OrderBy(x=>x)){
        var ids=new List<string>();
        foreach(var line in File.ReadLines(file)){
          int split=line.IndexOf('=');
          if(split<0||line.Substring(0,split).Trim()!="part")continue;
          string value=line.Substring(split+1).Trim();
          int suffix=value.LastIndexOf('_');
          ids.Add(Id(suffix>0?value.Substring(0,suffix):value));
        }
        var absent=ids.Where(x=>!known.Contains(x)).ToArray();
        var excluded=ids.Where(x=>known.Contains(x)&&!shown.Contains(x)).ToArray();
        references+=ids.Count;missing+=absent.Length;hidden+=excluded.Length;
        if(ids.Count==0||absent.Length!=0)invalid++;
        if(ids.Count==0||absent.Length+excluded.Length>0)
          Lab.Log("KIU sample="+Path.GetFileName(file)+" refs="+ids.Count+" missingIDs=["+
            string.Join(",",absent.Distinct().ToArray())+"] hiddenIDs=["+string.Join(",",excluded.Distinct().ToArray())+"]");
      }
      Lab.Log("KIU samples="+files.Length+" expected=27 refs="+references+" expectedRefs=706 missingRefs="+missing+
        " hiddenRefs="+hidden+" invalidSamples="+invalid);
    }
    IEnumerator Start(){
      if(!Lab.Flag("-vleorocket")||Lab.folder==""||HighLogic.SaveFolder!=Lab.folder)yield break;
      yield return new WaitForSecondsRealtime(2);
      foreach(var component in UnityEngine.Object.FindObjectsOfType<MonoBehaviour>()){
        if(component==null||component.GetType().FullName!="LunarTransferPlanner.LunarTransferPlanner")continue;
        var fld=component.GetType().GetField("isWindowOpen",System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.Static|System.Reflection.BindingFlags.NonPublic);
        if(fld!=null&&fld.FieldType==typeof(bool))fld.SetValue(component,false);
      }
      yield return new WaitForSecondsRealtime(8);
      Game g=HighLogic.CurrentGame;
      var parts=PartLoader.LoadedPartsList.Where(p=>p!=null&&p.partPrefab!=null&&p.category.ToString()!="none").ToArray();
      Func<string,int> count=tag=>parts.Count(p=>p.partPrefab.Modules.Cast<PartModule>().Any(m=>m.moduleName.IndexOf(tag,StringComparison.OrdinalIgnoreCase)>=0));
      Lab.Log("Rocket sandbox reached scene="+HighLogic.LoadedScene+" mode="+g.Mode+" save="+HighLogic.SaveFolder+" parts="+parts.Length+
        " engines="+count("ModuleEngines")+" parachutes="+count("Chute")+" fairings="+count("Fairing")+" crew="+parts.Count(p=>p.partPrefab.CrewCapacity>0));
      try{CheckExtras(parts);}catch(Exception ex){Lab.Log("KIU diagnostics failed "+ex.Message);}
      if(Lab.test&&Lab.Flag("-vleoexit")){
        Lab.Shot("rocket");yield return new WaitForSecondsRealtime(4);
        Cleanup.quitting=true;Lab.Log("Rocket sandbox check ended.");Application.Quit();
      }
    }
  }
}
