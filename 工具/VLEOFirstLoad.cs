using System;
using HarmonyLib;
namespace VLEOOrbitLab {
  // A packed part in Lindelöf has no attitude yet. Loading it later with the
  // same ID retains this earlier placeholder. Defer just this new probe until
  // the first tick with a real Rigidbody and complete initial data.
  internal static class FirstLoad {
    static bool installed,reported;
    internal static void Install(){
      if(installed)return;
      var type=AccessTools.TypeByName("principia.ksp_plugin_adapter.PrincipiaPluginAdapter");
      if(type==null)throw new InvalidOperationException("No Principia adapter");
      var method=AccessTools.Method(type,"UnmanageabilityReasons",new[]{typeof(Vessel)});
      if(method==null||method.ReturnType!=typeof(string))throw new InvalidOperationException("Unrecognized Principia version");
      new Harmony("vleoorbitlab.cube.deferfirstpacked").Patch(method,postfix:new HarmonyMethod(typeof(FirstLoad),"WaitForBody"));
      installed=true;Lab.Log("2U deferred first registration enabled for "+Lab.newProbe);
    }
    static void WaitForBody(Vessel __0,ref string __result){
      if(Lab.folder==""||__0==null||__0.id!=Lab.newProbe||!__0.packed||__result!=null)return;
      __result="VLEO-01 is waiting for first unpack";
      if(!reported){Lab.Log("2U first packed registration deferred");reported=true;}
    }
  }
}
