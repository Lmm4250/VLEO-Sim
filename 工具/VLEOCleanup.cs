using System;
using UnityEngine;
using System.Reflection;
using System.Reflection.Emit;
using System.Collections.Generic;
using HarmonyLib;
using KSP.UI.Screens;
namespace VLEOOrbitLab {
  // Narrow lifetime guards. RO v18 and scatterer 0.0878 can outlive a toolbar
  // and can be destroyed before their atmosphere textures were allocated.
  // Keep all normal calls, callbacks, teardown and exception reporting intact.
  internal static class Cleanup {
    static bool done;
    internal static bool quitting;
    static bool WhileLive(){return !quitting;}
    static readonly string[] textureFields={"ozoneTransmittanceRT","irradianceT","inscatterT","deltaET","deltaSRT","deltaSMT","deltaJT"};
    static readonly List<FieldInfo> slots=new List<FieldInfo>();
    internal static void Install(){
      if((!Lab.Cube&&!Lab.Flag("-vleorocket"))||done||Lab.folder=="")return;
      done=true;
      var h=new Harmony("vleoorbitlab.cube.lifecycle");
      try{
        // A map focus change can arrive after ApplicationQuit while the
        // knowledge panel / Kopernicus' target game objects are already gone.
        foreach(var method in typeof(KnowledgeBase).GetMethods(BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance)){
          if(method.Name=="ActivateApps")h.Patch(method,prefix:new HarmonyMethod(typeof(Cleanup),"WhileLive"));
        }
        // During exit the stock hatch can try to construct an already destroyed
        // dialog canvas to hide its tooltip. Keep every call in active flight.
        var hide=AccessTools.Method(AccessTools.TypeByName("CrewHatchController"),"HideTooltip",Type.EmptyTypes);
        if(hide!=null)h.Patch(hide,prefix:new HarmonyMethod(typeof(Cleanup),"WhileLive"));
        var drag=AccessTools.Method(AccessTools.TypeByName("DragPanel"),"OnGameSettingsApplied",Type.EmptyTypes);
        if(drag!=null)h.Patch(drag,prefix:new HarmonyMethod(typeof(Cleanup),"WhileLive"));
      }catch(Exception e){Lab.Log("Map lifetime guard unavailable "+e.Message);}
      try{
        Type engine=AccessTools.TypeByName("EngineGroupController.EngineFlightControl");
        if(engine!=null){
          var release=AccessTools.Method(engine,"OnDestroy",Type.EmptyTypes);
          if(release!=null)h.Patch(release,transpiler:new HarmonyMethod(typeof(Cleanup),"GuardToolbar"));
        }
        Type shader=AccessTools.TypeByName("Scatterer.AtmoPreprocessor");
        if(shader==null)return;
        // 0.0878 checks near and far cameras but dereferences scaledSpaceCamera
        // even if KSP has already removed its GameObject. Keep the other cleanup.
        Type scatter=AccessTools.TypeByName("Scatterer.Scatterer");
        if(scatter!=null){
          var release=AccessTools.Method(scatter,"OnDestroy",Type.EmptyTypes);
          if(release!=null)h.Patch(release,transpiler:new HarmonyMethod(typeof(Cleanup),"GuardScaledCamera"));
        }
        foreach(string name in textureFields){
          var fld=AccessTools.Field(shader,name);
          if(fld==null||(fld.FieldType!=typeof(RenderTexture)&&fld.FieldType!=typeof(RenderTexture[])))return;
          slots.Add(fld);
        }
        var destroy=AccessTools.Method(shader,"OnDestroy",Type.EmptyTypes);
        if(destroy!=null)h.Patch(destroy,prefix:new HarmonyMethod(typeof(Cleanup),"CheckTextures"));
        Lab.Log("RO lifetime guards ready");
      }catch(Exception e){Lab.Log("Optional lifecycle guards unavailable "+e.Message);}
    }
    static IEnumerable<CodeInstruction> GuardScaledCamera(IEnumerable<CodeInstruction> original){
      var code=new List<CodeInstruction>(original);
      var getOwner=AccessTools.PropertyGetter(typeof(Component),"gameObject");
      var getComponent=AccessTools.Method(typeof(GameObject),"GetComponent",new[]{typeof(Type)});
      var lookup=AccessTools.Method(typeof(Cleanup),"ComponentIfPresent");
      var camera=AccessTools.Field(AccessTools.TypeByName("Scatterer.Scatterer"),"scaledSpaceCamera");
      int guards=0;
      for(int i=1;i+3<code.Count;i++){
        if(!code[i-1].LoadsField(camera)||!code[i].Calls(getOwner)||code[i+1].opcode!=OpCodes.Ldtoken||!code[i+3].Calls(getComponent))continue;
        // The run-time type argument is unchanged. Pass the actual camera to the
        // wrapper instead of invoking get_gameObject before testing its lifetime.
        code[i].opcode=OpCodes.Nop;code[i].operand=null;
        code[i+3].opcode=OpCodes.Call;code[i+3].operand=lookup;guards++;
      }
      Lab.Log("Scatterer scaled camera cleanup guards="+guards);
      return code;
    }
    static Component ComponentIfPresent(Component source,Type type){
      if(source==null||source.gameObject==null){
        Lab.Log("Scatterer scaled camera already released");
        return null;
      }
      return source.gameObject.GetComponent(type);
    }
    static IEnumerable<CodeInstruction> GuardToolbar(IEnumerable<CodeInstruction> original){
      var remove=AccessTools.Method(typeof(ApplicationLauncher),"RemoveModApplication",new[]{typeof(ApplicationLauncherButton)});
      var safe=AccessTools.Method(typeof(Cleanup),"RemoveIfPresent");
      foreach(var line in original){
        if(remove!=null&&line.Calls(remove)){line.opcode=OpCodes.Call;line.operand=safe;}
        yield return line;
      }
    }
    static void RemoveIfPresent(ApplicationLauncher toolbar,ApplicationLauncherButton button){
      if(toolbar!=null&&button!=null)toolbar.RemoveModApplication(button);
    }
    static bool CheckTextures(object __instance){
      var resources=new List<RenderTexture>();
      bool complete=true;
      foreach(var fld in slots){
        object value=fld.GetValue(__instance);
        if(fld.FieldType==typeof(RenderTexture[])){
          var a=value as RenderTexture[];
          if(a==null){complete=false;continue;}
          if(a.Length!=2)complete=false;
          resources.AddRange(a);
        }else resources.Add(value as RenderTexture);
      }
      if(complete&&resources.TrueForAll(x=>x!=null))return true;
      // Only the null-array case uses an alternate cleanup. No textures are created here.
      foreach(var tex in resources)if(tex!=null&&tex.IsCreated())tex.Release();
      return false;
    }
  }
}
