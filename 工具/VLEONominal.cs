using System;
using System.Reflection;
namespace VLEOOrbitLab {
 // Scope: only a new VLEO 2U sandbox. Preserve CKAN dependencies, normal KSP saves,
 // finite power, aerodynamic loads, eclipse, saturation and sensor exclusions.
 internal static class Nominal {
   internal static string check="not_checked";
   static string scope;
   static void Clear(GameParameters g,string owner,string key,bool enabled=false){
     foreach(Type t in GameParameters.ParameterTypes)if(t.Name==owner){
       var node=g.CustomParams(t);
       var field=t.GetField(key,BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic);
       if(node==null||field==null)throw new InvalidOperationException("Unknown game parameter "+owner+"."+key);
       field.SetValue(node,enabled?(object)true:Activator.CreateInstance(field.FieldType));
       Lab.Log("Nominal "+owner+"."+key+"="+field.GetValue(node));
     }
   }
   internal static void Configure(Game game){
     if(game.Mode!=Game.Modes.SANDBOX)throw new InvalidOperationException("Only independent sandbox saves are supported");
     if((!Lab.Cube&&!Lab.Flag("-vleorocket"))||!Lab.RO)return;
     scope=HighLogic.SaveFolder;
     var g=game.Parameters;
     // First-run prompts are save-local. Use the stock CommNet-aware kOS plug-in.
     Clear(g,"CTB","showPopup");
     foreach(Type t in GameParameters.ParameterTypes)if(t.Name=="kOSConnectivityParameters"){
       var node=g.CustomParams(t);
       var fld=t.GetField("connectivityHandler",BindingFlags.Instance|BindingFlags.Public|BindingFlags.NonPublic);
       if(node!=null&&fld!=null&&fld.FieldType==typeof(string))fld.SetValue(node,"CommNetConnectivityManager");
     }
     foreach(string key in new[]{"CareerLogEnabled","IsTrainingEnabled","IsMissionTrainingEnabled",
       "IsRetirementEnabled","IsCrewRnREnabled","MakeAlarmRetirement","MakeAlarmProgramComplete",
       "NoActiveContractWarning","ShowToolingReminders"})Clear(g,"RP0Settings",key);
     Clear(g,"RP0Settings","NeverShowUntrainedReminders",true);
     Clear(g,"RP0Settings","NeverShowHSFProgramReminders",true);
     Clear(g,"KKCustomParameters2","disableCareerStrategyLayer",true);
     Lab.Log("RO sandbox: career log, training, retirement, contract prompts off. Rocket parts and scenery retained.");
     Clear(g,"TestFlightGameSettings","preLaunchFailures");
     Clear(g,"TestFlightGameSettings","dynPressurePenalties");
     Clear(g,"PreferencesReliability","mtbfFailures");
     Clear(g,"PreferencesReliability","criticalChance");
     Clear(g,"PreferencesReliability","safeModeChance");
     Clear(g,"PreferencesRadiation","stormFrequency");
     Clear(g,"PreferencesComfort","stressBreakdowns");
     foreach(var s in game.scenarios)if(s.moduleName=="TestFlightManagerScenario"){
       var node=s.GetData();
       if(node==null)throw new InvalidOperationException("TestFlight scenario missing state");
       node.SetValue("settingsEnabled",false,true);
       Lab.Log("Nominal new sandbox TestFlight node enabled="+node.GetValue("settingsEnabled"));
     }
   }
   internal static void Verify(Vessel v){
     check=Lab.RO?"not_checked":"absent";
     if(Lab.RO&&Lab.Cube&&HighLogic.SaveFolder==scope){
       check="not_loaded";
       foreach(ScenarioModule s in ScenarioRunner.GetLoadedModules())if(s!=null&&s.GetType().Name=="TestFlightManagerScenario"){
         var flag=s.GetType().GetProperty("SettingsEnabled");
         if(flag==null)throw new InvalidOperationException("TestFlight API changed");
         Lab.Log("Nominal TestFlight live startup enabled="+flag.GetValue(s,null));
         if((bool)flag.GetValue(s,null))flag.SetValue(s,false,null);
         if((bool)flag.GetValue(s,null))throw new InvalidOperationException("TestFlight still enabled");
         check="disabled";
       }
     }
     int faults=0;
     foreach(Part p in v.parts)foreach(PartModule m in p.Modules){
       string n=m.moduleName;
       if(n.StartsWith("TestFlight",StringComparison.Ordinal)||n=="Reliability"||n=="ModuleEngineReliability")faults++;
     }
     Lab.Log("Nominal runtime TestFlight="+check+" fault modules on "+v.vesselName+"="+faults);
     if(faults!=0)throw new InvalidOperationException("Unexpected failure modules on 2U");
   }
 }
}

