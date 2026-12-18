using System;
using System.IO;
using System.Collections;
using System.Globalization;
using System.Linq;
using UnityEngine;

namespace VLEOOrbitLab {
 internal static class Lab {
   internal static Guid newProbe;
   internal static readonly CultureInfo CI=CultureInfo.InvariantCulture;
   internal static readonly string[] Args=Environment.GetCommandLineArgs();
   internal static string Arg(string k) {
     string value;if(Desk.args.TryGetValue(k,out value))return value;
     foreach(string a in Args) if(a.StartsWith(k+"=",StringComparison.OrdinalIgnoreCase)) return a.Substring(k.Length+1);
     return "";
   }
   internal static bool Flag(string k) {bool value;if(Desk.flags.TryGetValue(k,out value))return value;return Array.Exists(Args, x=>x.Equals(k,StringComparison.OrdinalIgnoreCase));}
   internal static bool test=Flag("-vleotest"), consumed=false;
   internal static string folder="";
   internal static string Root {get {return KSPUtil.ApplicationRootPath;}}
   internal static string Output {get {string path=Path.Combine(Root,"OrbitData");Directory.CreateDirectory(path);return path;}}
   internal static bool NBody {get{return Directory.Exists(Path.Combine(Root,"GameData","Principia"));}}
   internal static bool RO {get{return Directory.Exists(Path.Combine(Root,"GameData","RealismOverhaul"));}}
   internal static bool Cube {get{return Flag("-vleo2u");}}
   internal static bool Decay {get{return Directory.Exists(Path.Combine(Root,"GameData","SpaceWeatherAndAtmosphericOrbitalDecay"));}}
   internal static bool Earth(CelestialBody b){return b!=null && Math.Abs(b.Radius-6371000)<5 && Math.Abs(b.gravParameter/3.98600435436096e14-1)<1e-5;}
   internal static void Log(string s) {
     var m=DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss",CI)+" "+s;
     Debug.Log("[VLEOOrbitLab] "+s);
     try{File.AppendAllText(Path.Combine(Output,"session.log"),m+"\n");}catch(Exception){}
   }
   internal static void Shot(string name) {
     string f=Path.Combine(Output,name+"_"+DateTime.Now.ToString("yyyyMMdd_HHmmss_fff",CI)+".png");
     ScreenCapture.CaptureScreenshot(f);
     if(HighLogic.LoadedSceneIsFlight && FlightGlobals.ActiveVessel!=null){
       try{
         var v=FlightGlobals.ActiveVessel;
         double ut=Planetarium.GetUniversalTime();
         LabFrame b=new LabFrame();b.Update(v,ut);
         Camera cam=FlightCamera.fetch==null?null:FlightCamera.fetch.mainCamera;
         if(cam==null)return;
         string m=Path.Combine(Output,"frames.csv");
         if(!File.Exists(m))File.WriteAllText(m,"file,save,ut_s,geoc_lat_deg,lon_deg,h_rss_m,h_ell_m,w_px,h_px,vfov_deg,fx_e,fy_e,fz_e,ux_e,uy_e,uz_e\n");
         Vector3d a=b.Fixed(cam.transform.forward),u=b.Fixed(cam.transform.up);
         File.AppendAllText(m,String.Format(CI,"{0},{1},{2:R},{3:R},{4:R},{5:R},{6:R},{7},{8},{9:R},{10:R},{11:R},{12:R},{13:R},{14:R},{15:R}\n",
            Path.GetFileName(f),HighLogic.SaveFolder,ut,b.latitude,b.longitude,b.h,b.hell,Screen.width,Screen.height,cam.fieldOfView,a.x,a.y,a.z,u.x,u.y,u.z));
       }catch(Exception e){Log("Frame metadata unavailable "+e.Message);}
     }
   }
   internal static double Number(string s, double fallback, double min, double max) {
     double value;
     return double.TryParse(s,NumberStyles.Float,CI,out value)&&value>=min&&value<=max?value:fallback;
   }
 }

 // Optional sandbox initializer. The regular game menu is unchanged without the command-line flag.
 [KSPAddon(KSPAddon.Startup.MainMenu,false)]
 public sealed class StartDemo : MonoBehaviour {
   void OnGUI(){Desk.Draw();}
   void OnDestroy(){Desk.Leave();}
   IEnumerator Start(){
     if (Lab.consumed || (Lab.Arg("-vleodemo")==""&&!Lab.Flag("-vleorocket")))yield break;
     Lab.consumed=true;
     Application.runInBackground=true;
     Lab.Log("RSS sandbox initialization requested. NBody="+Lab.NBody+" decay="+Lab.Decay);
     for(int i=0;i<180 && (FlightGlobals.Bodies==null || FlightGlobals.Bodies.Count<7 || !PartLoader.LoadedPartsList.Exists(x=>x!=null));i++)
       yield return new WaitForSecondsRealtime(0.5f);
     yield return new WaitForSecondsRealtime(4f);
     if(Lab.test)Lab.Shot("menu");
     yield return new WaitForSecondsRealtime(1.5f);
     if(Lab.Cube&&!Lab.Flag("-vleopulse")){
       yield return Desk.Boot();
       if(!Desk.Ready)yield break;
     }
     try{Begin();}catch(Exception ex){
       Lab.Log("Sandbox startup failed: "+ex);
       if(Lab.test&&Lab.Flag("-vleoexit"))Application.Quit();
     }
   }
   // A self-contained flight in a previously unused, timestamped sandbox. No changes to any prior saves.
   void Begin(){
     CelestialBody earth=FlightGlobals.GetHomeBody();
     Lab.Log("Home="+(earth==null?"null":earth.bodyName+" index="+earth.flightGlobalsIndex+" radius="+earth.Radius+" mu="+earth.gravParameter.ToString("R",Lab.CI)+" bodies="+FlightGlobals.Bodies.Count));
     if(!Lab.Earth(earth)||Lab.NBody==Lab.Decay)throw new InvalidOperationException("Expected RSS Earth and one orbital physics profile.");
     double h=Lab.Number(Lab.Arg("-vleodemo"),225,150,300);
     double far=Lab.Number(Lab.Arg("-vleoapo"),h,h,300);
     double inc=Lab.Number(Lab.Arg("-vleoinc"),90,0,180);
     double lan=Lab.Number(Lab.Arg("-vleolan"),48.777261,0,360);
     double anomaly=Lab.Number(Lab.Arg("-vleophase"),33.5,0,360);
     double ut=Lab.Number(Lab.Arg("-vleout"),2315044800,60,2350000000);
     bool rockets=Lab.Flag("-vleorocket");
     string id=(rockets?"VLEO-RO-":("VLEO-"+(Lab.NBody?"N":"D")+"-"+h.ToString("0",Lab.CI)+"-"))+DateTime.Now.ToString("yyyyMMdd-HHmmss-fff",Lab.CI);
     string dir=Path.Combine(Lab.Root,"saves",id);
     if(Directory.Exists(dir))throw new InvalidOperationException("Will not overwrite an existing sandbox");
     Lab.folder=id;
     Navigation.AlignEarth(earth,ut);
     Cleanup.Install();
     HighLogic.SaveFolder=id;
     var parameters=GameParameters.GetDefaultParameters(Game.Modes.SANDBOX,GameParameters.Preset.Normal);
     parameters.Difficulty.AllowStockVessels=true;
     parameters.Difficulty.EnableCommNet=Lab.RO && !Lab.Flag("-vleolocal");
     if(parameters.Difficulty.EnableCommNet)parameters.CustomParams<CommNet.CommNetParams>().requireSignalForControl=false;
     var scene=rockets?GameScenes.SPACECENTER:GameScenes.FLIGHT;
     Game game=GamePersistence.CreateNewGame(id,Game.Modes.SANDBOX,parameters,"Squad/Flags/default",scene,EditorFacility.VAB);
     if(game==null)throw new InvalidOperationException("CreateNewGame returned null");
     foreach(string child in new[]{"Ships/VAB","Ships/SPH","Subassemblies","Backup"}) Directory.CreateDirectory(Path.Combine(dir,child));
     game.Title=id; game.Mode=Game.Modes.SANDBOX;
     game.Seed=571004; game.Status=Game.GameStatus.ONGOING;
     game.flagURL="Squad/Flags/default";
     if(game.CrewRoster==null)game.CrewRoster=KerbalRoster.GenerateInitialCrewRoster(game.Mode);
     if(game.flightState==null)game.flightState=new FlightState();
     game.flightState.universalTime=ut;
     game.flightState.activeVesselIdx=rockets?-1:0;
     game.launchID=rockets?1u:2u;game.startScene=scene;
     HighLogic.CurrentGame=game;
     GamePersistence.UpdateScenarioModules(game);
     Nominal.Configure(game);
     // Isolate the controlled trial from random asteroid/comet injection at scene creation.
     if(Lab.RO)game.RemoveProtoScenarioModule(typeof(ScenarioDiscoverableObjects));
     Lab.Log("Scenarios: "+String.Join(", ",game.scenarios.Select(x=>x.moduleName).ToArray()));
     Lab.Log("Created sandbox "+id+" UT="+ut);
     if(rockets){
       GamePersistence.SaveGame(game,"persistent",id,SaveMode.OVERWRITE);
       Lab.Log("Starting rocket sandbox at space center, no injected flight.");
       game.Start();return;
     }
     double sma=earth.Radius+(h+far)*500;
     Orbit orbit=new Orbit(inc,(far-h)*500/sma,sma,lan,0,anomaly*Math.PI/180,ut,earth);
     var parts=Parts(h);
     ConfigNode n=ProtoVessel.CreateVesselNode("VLEO-01",VesselType.Probe,orbit,0,parts,new ConfigNode[0]);
     Set(n,"sit","ORBITING");Set(n,"landed","False");Set(n,"splashed","False");
     Set(n,"lct",ut);Set(n,"met",0);Set(n,"lastUT",ut);Set(n,"alt",h*1000);
     Set(n,"hgt",-1); Set(n,"ctrl","True");Set(n,"prst","False");
     Set(n,"rot","0,0,0,1");Set(n,"nrm","0,1,0");Set(n,"ref",1000001);Set(n,"root",0);
     if(Lab.Cube){
       Set(n,"vesselSpawning","False");
       var rr=Navigation.EarthLocal(orbit.getRelativePositionAtUT(ut),ut);
       var vv=Navigation.EarthLocal(orbit.getOrbitalVelocityAtUT(ut),ut);
       var pose=Quaternion.LookRotation(Vector3.Cross(rr.normalized,vv.normalized),-rr.normalized);
       Set(n,"rot",KSPUtil.WriteQuaternion(pose));Set(n,"alt",orbit.getRelativePositionAtUT(ut).magnitude-earth.Radius);
       Lab.Log("Cube inject local r="+rr.normalized.ToString("F5")+" q="+KSPUtil.WriteQuaternion(pose)+" a="+sma+" e="+orbit.eccentricity);
     }
     Set(n,"cPch",0.32); Set(n,"cHdg",2.4);
     ConfigNode vesselOutput=new ConfigNode();
     vesselOutput.AddNode(n);
     vesselOutput.Save(Path.Combine(Lab.Output,"last-injection.cfg"));
     ProtoVessel pv=new ProtoVessel(n,game);
     if(Lab.Cube && !Lab.Flag("-vleoslew")){
       Lab.newProbe=new Guid(n.GetValue("pid"));
       FirstLoad.Install();
     }
     game.flightState.protoVessels.Add(pv);
     Navigation.Populate(game,earth,ut);
     Lab.Log("Parts="+pv.protoPartSnapshots.Count+" vessel="+pv.vesselName+" orbit r="+orbit.semiMajorAxis+" inc="+inc+" LAN="+lan+" phase="+anomaly);
     GamePersistence.SaveGame(game,"persistent",id,SaveMode.OVERWRITE);
     Lab.Log("Saved initial state "+id);
     FlightDriver.StartAndFocusVessel(game,0);
   }
   static void Set(ConfigNode n,string key,object obj) {
     n.SetValue(key,Convert.ToString(obj,Lab.CI),true);
   }
   internal static ConfigNode PartNode(string name,int ix,int parent,Vector3 pos,Quaternion rot,string stack,string surface) {
     if(Lab.RO && name=="batteryBank")name="VLEOLabBattery";
     if(Lab.RO && name=="ServiceBay_125_v2")name="VLEOLabBay";
     name=name.Replace('_','.');
     if(PartLoader.getPartInfoByName(name)==null)throw new InvalidOperationException("Missing part "+name);
     uint uid=1000001u+(uint)ix;
     ConfigNode p=ProtoVessel.CreatePartNode(name,uid,new ProtoCrewMember[0]);
     Set(p,"name",name);Set(p,"uid",uid);Set(p,"cid",uid+100);Set(p,"mid",571004);Set(p,"launchID",1);
     Set(p,"parent",parent);Set(p,"position",KSPUtil.WriteVector(pos));Set(p,"rotation",KSPUtil.WriteQuaternion(rot));
     Set(p,"mirror","1,1,1");Set(p,"symMethod","Radial");Set(p,"attached","True");
     Set(p,"attm",surface!=""?1:0);
     Set(p,"srfN",surface!=""?"srfAttach, "+parent:", -1");
     Set(p,"state",0); Set(p,"flag","Squad/Flags/default");
     p.RemoveValues("attN");
     foreach(string a in stack.Split('|'))if(a.Length>0)p.AddValue("attN",a);
     return p;
   }
   static ConfigNode[] Parts(double h){
     if(Lab.Cube)return new[]{PartNode("VLEO2U",0,0,Vector3.zero,Quaternion.identity,"","")};
     // Nose +Y carries the optical camera. Independent telescoping panels are mounted on the service bay.
     var nodes=new[] {
       PartNode("probeStackSmall",0,0,Vector3.zero,Quaternion.identity,"top, 1|bottom, 2",""),
       PartNode("batteryBank",1,0,new Vector3(0,.2108553f,0),Quaternion.identity,"bottom, 0|top, 3",""),
       PartNode("ServiceBay_125_v2",2,0,new Vector3(0,-.4f,0),Quaternion.identity,"top, 0",""),
       PartNode("scansat-recon-worldview-3-1",3,1,new Vector3(0,1.1707106f,0),Quaternion.identity,"bottom, 1",""),
       PartNode("solarPanels5",4,2,new Vector3(0,-.4f,.625f),Quaternion.AngleAxis(90,Vector3.right),"","srf"),
       PartNode("solarPanels4",5,2,new Vector3(.625f,-.4f,0),Quaternion.AngleAxis(180,Vector3.up),"","srf"),
       PartNode("solarPanels4",6,2,new Vector3(-.625f,-.4f,0),Quaternion.identity,"","srf"),
       PartNode("solarPanels5",7,2,new Vector3(0,-.701f,0),Quaternion.AngleAxis(-90,Vector3.right),"","srf")
     };
     return nodes;
   }
 }
}
