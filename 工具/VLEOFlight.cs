using System;
using System.Collections;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Globalization;
using UnityEngine;
namespace VLEOOrbitLab {
 [KSPAddon(KSPAddon.Startup.Flight,false)]
 public sealed partial class FlightLab : MonoBehaviour {
   readonly Forces forces=new Forces();
   readonly Attitude wheels=new Attitude();
   readonly Small cube=new Small();
   readonly Surface surface=new Surface();
   readonly bool pulse=Lab.test&&Lab.Cube&&Lab.Flag("-vleopulse");
   readonly bool lap=Lab.Cube&&Lab.Flag("-vleolap");
   readonly float batch=Lab.test&&Lab.Flag("-vleoexit")&&Lab.Flag("-vleonosurface")?(float)Lab.Number(Lab.Arg("-vleobatch"),1,1,8):1f;
   bool fast;
   Vector3d previousRadius;
   double swept,startWall;
   bool cubeInitialized,isCube;
   int pulseTick;
   LabFrame f;
   StreamWriter writer,spotWriter;
   Loop pilot;
   bool pilotFailure;
   string stem="",label=""; Guid captureId;
   bool visible,ready,failed,auto;
   double last=-1,begin=-1,duration=150,firstUt=-1;
   int rows=0;
   double nadir;
   GUIStyle head,info,badge;
   string Status {get{return Lab.NBody?"Principia":"SWAOD";}}
   void TidyDemo(){
     if(!auto || !Lab.RO)return;
     foreach(PopupDialog pop in UnityEngine.Object.FindObjectsOfType<PopupDialog>()){
       if(pop.dialogToDisplay!=null && pop.dialogToDisplay.title=="Initial Retirement Dates"){
         Lab.Log("Closed retirement list in uncrewed demo");pop.Dismiss();
       }
     }
     foreach(MonoBehaviour component in UnityEngine.Object.FindObjectsOfType<MonoBehaviour>()){
       if(component==null)continue;
       Type t=component.GetType();
       string fld=t.FullName=="KerbalChangelog.ChangelogController"?"showChangelog":t.FullName=="LunarTransferPlanner.LunarTransferPlanner"?"isWindowOpen":null;
       if(fld==null)continue;
       try{
         var b=t.GetField(fld,System.Reflection.BindingFlags.Instance|System.Reflection.BindingFlags.Static|System.Reflection.BindingFlags.NonPublic);
         if(b!=null && b.FieldType==typeof(bool) && (bool)b.GetValue(component)){b.SetValue(component,false);Lab.Log("Collapsed "+t.FullName+" for sandbox");}
       }catch(Exception e){Lab.Log("Info window remains open "+e.Message);}
     }
   }
   void HideInitialWindow(){
     foreach(var b in UnityEngine.Object.FindObjectsOfType<KSP.UI.Screens.ApplicationLauncherButton>()){
       if(b.onTrue!=null && b.onTrue.Method.DeclaringType!=null && b.onTrue.Method.DeclaringType.Assembly.GetName().Name=="principia.ksp_plugin_adapter"){
         b.SetFalse(true);Lab.Log("Initial Principia window collapsed. Toolbar retains controls.");return;
       }
     }
   }
   bool ToggleCam(Vessel v) {
     foreach(Part p in v.parts)if(p.partInfo.name=="VLEO2U"||p.partInfo.name=="hc.scicam"||p.partInfo.name.StartsWith("scansat-recon-"))
       foreach(PartModule m in p.Modules)if(m.Events.Contains("ActivateCamera")){
         var e=m.Events["ActivateCamera"];
         if(e.active){Lab.Log("Hullcam "+e.guiName);e.Invoke();return true;}
       }
     return false;
   }
   bool Lens(Vessel v,float deg){
     foreach(Part p in v.parts)if(p.partInfo.name=="VLEO2U"||p.partInfo.name.StartsWith("scansat-recon-"))
       foreach(PartModule m in p.Modules)if(m.moduleName=="MuMechModuleHullCameraZoom"){
         var field=m.GetType().GetField("cameraFoV");
         if(field!=null && field.FieldType==typeof(float)){
           field.SetValue(m,deg);FlightCamera.fetch.SetFoV(deg);return true;
         }
       }
     return false;
   }
   double rateError;
   bool stable;
   void SearchScanner(Vessel v){
     foreach(Part p in v.parts)if(p.partInfo.name=="VLEO2U"||p.partInfo.name.StartsWith("scansat-recon-"))
       foreach(PartModule m in p.Modules)if(m.moduleName=="SCANsat"){
         foreach(BaseEvent e in m.Events)if(e.active&&e.guiActive)Lab.Log("SCANsat command "+e.name+" "+e.guiName);
         if(m.Events.Contains("startScan") && m.Events["startScan"].active && v.altitude>=20000 && v.altitude<=1000000){
           m.Events["startScan"].Invoke();Lab.Log("Started visual scan");
         }
       }
   }
   IEnumerator Start() {
     try{forces.Init();}catch(Exception e){forces.failed=true;Lab.Log("Weather error: "+e);}
     Lab.Log("Flight plugin created. Profile "+Status);
     for(int i=0;i<600 && (FlightGlobals.ActiveVessel==null||!FlightGlobals.ready||FlightGlobals.ActiveVessel.packed);i++)yield return new WaitForSecondsRealtime(.25f);
     var v=FlightGlobals.ActiveVessel;
     if(v==null||v.packed||!FlightGlobals.ready){Lab.Log("No unpacked flight yet.");yield break;}
     auto=Lab.folder!="" && HighLogic.SaveFolder==Lab.folder && v.vesselName=="VLEO-01";
     visible=auto||v.vesselName=="VLEO-01";
     own=auto&&Lab.Cube&&Desk.Ready;ownID=v.id;
     Lab.Log("Active "+v.vesselName+" on "+v.mainBody.bodyName+" h="+v.altitude+" m, parts="+v.parts.Count+" UT="+Planetarium.GetUniversalTime().ToString("R",Lab.CI)+" demo="+auto);
     bool hasPrincipia=false;
     foreach(ScenarioModule m in ScenarioRunner.GetLoadedModules())if(m!=null){
       if(m.GetType().Name=="PrincipiaPluginAdapter")hasPrincipia=true;
       if(m.GetType().Name=="SCANcontroller"||m.GetType().Name=="PrincipiaPluginAdapter"||m.GetType().Name.Contains("Decay")) Lab.Log("Loaded scenario "+m.GetType().Name);
     }
     if(Lab.NBody&&!hasPrincipia){
       failed=true;Lab.Log("ERROR: missing Principia scenario. No recording.");
       if(auto&&Lab.test&&Lab.Flag("-vleoexit"))Application.Quit();
       yield break;
     }
     if(!auto)yield break;
     Lab.folder="";
     Navigation.Dump(v,"start");
     if(FlightCamera.fetch!=null){
       if(Lab.Cube){FlightCamera.fetch.minDistance=.36f;FlightCamera.fetch.SetDistanceImmediate(.54f);}
       else FlightCamera.fetch.SetDistanceImmediate(8.5f);
     }
     // Only the fresh demonstration sandbox is put into a nadir-hold mode. No forced edits of a saved orbit.
     double epoch=Lab.Number(Lab.Arg("-vleout"),2315044800,60,2350000000);
     while(Planetarium.GetUniversalTime()-epoch<2.0)yield return new WaitForFixedUpdate();
     if(v!=FlightGlobals.ActiveVessel)yield break;
     if(v.GetReferenceTransformPart()==null)v.SetReferenceTransform(v.rootPart,true);
     Lab.Log("Control reference="+(v.GetReferenceTransformPart()==null?"null":v.GetReferenceTransformPart().partInfo.name));
     if(Lab.NBody)HideInitialWindow();
     TidyDemo();
     label="SETUP";
     foreach(Part p in v.parts){
       var panel=p.FindModuleImplementing<ModuleDeployableSolarPanel>();
       if(panel!=null && p.partInfo.name=="solarPanels4")panel.Extend();
     }
     if(Lab.Cube){
       var p=v.rootPart;VLEOCubeBody.Calibrate(p);
       Lab.Log("Cube check mass="+v.GetTotalMass()*1000+" rbMass="+p.rb.mass*1000+" inertia="+(p.rb.inertiaTensor*1000f).ToString("F7")+" world="+(v.MOI*1000f).ToString("F7")+" com="+p.rb.centerOfMass.ToString("F6")+" nadirDeg="+nadir+" axisXdotT="+Vector3d.Dot(f.side,v.obt_velocity.normalized)+" up="+f.Fixed(f.axis).ToString("F6")+" r="+f.Fixed(f.r.normalized).ToString("F6"));
       cubeInitialized=true;
     }else v.ActionGroups.SetGroup(KSPActionGroup.SAS,true);
     while(Planetarium.GetUniversalTime()-epoch<4.0)yield return new WaitForFixedUpdate();
     if(v!=FlightGlobals.ActiveVessel)yield break;
     // KSP 1.12.5 names are reversed relative to kRPC and the measured boresight.
     // RadialOut maps to kRPC anti_radial. Verify by acos(+Y dot -r/|r|), not by the label.
     bool pointing=!Lab.Cube&&v.Autopilot.SetMode(VesselAutopilot.AutopilotMode.RadialOut);
     Lab.Log("SAS nadir command result="+pointing+" SAS="+v.ActionGroups[KSPActionGroup.SAS]+" KSP enum="+v.Autopilot.Mode);
     SearchScanner(v);
     if(own){
       FrameEarth(v,.76f);
       if(Lab.test&&Lab.Flag("-vleoinspect"))yield return InspectExterior(v);
     }
     // A fixed recording window. Test tracking for at least 1 s before handing off;
     // always log the handoff result, even in trials failing the stability gate.
     int good=0;
     while(Planetarium.GetUniversalTime()-epoch<28.0)yield return new WaitForFixedUpdate();
     while(Planetarium.GetUniversalTime()-epoch<34.0 && v==FlightGlobals.ActiveVessel){
       yield return new WaitForFixedUpdate();
       good=nadir<.12&&rateError<.00045?good+1:0;
       if(good>=50)break;
     }
     if(v!=FlightGlobals.ActiveVessel)yield break;
     stable=good>=50;
     Lab.Log("Handoff stable="+stable+" nadirDeg="+nadir+" rateErrorRadPerS="+rateError+" ut="+Planetarium.GetUniversalTime().ToString("R",Lab.CI));
     if(wheels.limitedMode&&!Lab.Cube)wheels.Arm(v);
     while(Planetarium.GetUniversalTime()-epoch<40.0)yield return new WaitForFixedUpdate();
     if(v!=FlightGlobals.ActiveVessel)yield break;
     Capture(v,lap?5900:Lab.Number(Lab.Arg("-vleoseconds"),180,5,7200));
     Navigation.Dump(v,"record");
     if(!Lab.test && Lab.Flag("-vleonadir"))ToggleCam(v);
     if(Lab.test){
       if(Lab.Flag("-vleoinspect"))try{SurfaceProbe.Inspect(v.mainBody);}catch(Exception e){Lab.Log("Surface probe "+e);}
       yield return new WaitForSecondsRealtime(5f);
       Lab.Log("Check SAS="+v.ActionGroups[KSPActionGroup.SAS]+" mode="+v.Autopilot.Mode+" wheels="+(isCube?cube.active:wheels.active)+" control="+v.IsControllable+" pitch="+v.ctrlState.pitch+" yaw="+v.ctrlState.yaw+" nadir="+nadir);
       Lab.Shot("flight");
       if(Desk.Testing&&writer!=null){
         yield return new WaitForSecondsRealtime(.4f);
         Desk.TestFlight(true);yield return new WaitForSecondsRealtime(.8f);
         Lab.Shot("desk_live");yield return new WaitForSecondsRealtime(.4f);Desk.TestFlight(false);
         groupIndex=2;PickMetric(21);yield return new WaitForSecondsRealtime(.45f);Lab.Shot("monitor_aero");
         yield return new WaitForSecondsRealtime(.3f);
         folded=true;yield return new WaitForSecondsRealtime(.35f);Lab.Shot("monitor_compact");yield return new WaitForSecondsRealtime(.35f);
         folded=false;panels.Native=true;yield return new WaitForSecondsRealtime(.45f);Lab.Shot("monitor_native");
         yield return new WaitForSecondsRealtime(.3f);panels.Native=false;groupIndex=0;PickMetric(0);
       }
       yield return new WaitForSecondsRealtime(2f);
       visible=false;
       GameEvents.onHideUI.Fire();
       KSP.UI.UIMasterController.Instance.HideUI();
       yield return new WaitForSecondsRealtime(1f);
       Lab.Shot("probe");
       yield return new WaitForSecondsRealtime(1f);
       if(ToggleCam(v)){
         while(Planetarium.GetUniversalTime()-epoch<54.0 && writer!=null)yield return new WaitForFixedUpdate();
         if(surface.showing){
           // Photometric A/B only: hold physics while two game frames are rendered at the same simulation time.
           float speed=Time.timeScale;
           try{
             Time.timeScale=0;
             yield return new WaitForEndOfFrame();
             Lab.Log("Surface comparison "+surface.state+" tiles="+surface.Count+" at UT="+Planetarium.GetUniversalTime().ToString("R",Lab.CI));
             Lab.Shot("nadir");
             yield return new WaitForSecondsRealtime(.30f);
             surface.Toggle(false);
             yield return new WaitForSecondsRealtime(.25f);
             Lab.Shot("base");
             yield return new WaitForSecondsRealtime(.35f);
             surface.Toggle(true);
             if(Lens(v,12f)){
               yield return new WaitForSecondsRealtime(.45f);
               Lab.Shot("optical");
               yield return new WaitForSecondsRealtime(.35f);
               Lens(v,34f);
             }
           }finally{Time.timeScale=speed;surface.Toggle(true);}
         }else Lab.Shot("nadir");
         yield return new WaitForSecondsRealtime(1f);
         ToggleCam(v);
         yield return new WaitForSecondsRealtime(1f);
       }
       KSP.UI.UIMasterController.Instance.ShowUI();
       GameEvents.onShowUI.Fire();
       visible=true;
       if(batch>1&&writer!=null&&Time.timeScale==1f){
         // A batch throughput option for test copies only. No KSP time warp,
         // no packing. Wall-clock pacing only, preserving every integration step.
         fast=true;Time.timeScale=batch;
         Lab.Log("Test rendering pace "+batch+" dt="+Time.fixedDeltaTime);
       }
       while(writer!=null && FlightGlobals.ActiveVessel==v)yield return new WaitForSecondsRealtime(1f);
       yield return new WaitForSecondsRealtime(2f);
       Lab.Shot("finished");
       Navigation.Dump(v,"finish");
       yield return new WaitForSecondsRealtime(2f);
       if(Lab.Flag("-vleoexit")&&auto){Lab.Log("Test ended normally");Application.Quit();}
     }
   }
   void Update(){
     if(own&&FlightGlobals.ActiveVessel!=null&&FlightGlobals.ActiveVessel.id==ownID)Desk.Tick();
     MonitorTick();if(Desk.Visible)return;
     if(own&&Input.GetKeyDown(KeyCode.J)&&(Input.GetKey(KeyCode.LeftAlt)||Input.GetKey(KeyCode.RightAlt)))
       FrameEarth(FlightGlobals.ActiveVessel,.76f);
     if((auto || (FlightGlobals.ActiveVessel!=null && FlightGlobals.ActiveVessel.vesselName=="VLEO-01")) && ready)
       surface.Update(FlightGlobals.ActiveVessel,f);
     if(Input.GetKeyDown(KeyCode.G) && (Input.GetKey(KeyCode.LeftAlt)||Input.GetKey(KeyCode.RightAlt)))surface.Toggle(!surface.requested);
     if(wheels.active && (Input.GetKey(KeyCode.W)||Input.GetKey(KeyCode.A)||Input.GetKey(KeyCode.S)||Input.GetKey(KeyCode.D)||Input.GetKey(KeyCode.Q)||Input.GetKey(KeyCode.E)))wheels.Stop("manual attitude input");
     if(auto && wheels.limitedMode && Input.GetKeyDown(KeyCode.H) && (Input.GetKey(KeyCode.LeftAlt)||Input.GetKey(KeyCode.RightAlt))){
       if(wheels.active)wheels.Stop("manual");else if(ready)wheels.Arm(FlightGlobals.ActiveVessel);
     }
     if(Input.GetKeyDown(KeyCode.F8))visible=!visible;
     if(Input.GetKeyDown(KeyCode.F7)&&HighLogic.LoadedSceneIsFlight)Lab.Shot("frame");
     if(Input.GetKeyDown(KeyCode.F6)){
       if(writer!=null)CloseLog("manual stop");
       else if(FlightGlobals.ActiveVessel!=null)Capture(FlightGlobals.ActiveVessel,180);
     }
   }
   void Capture(Vessel v,double length){
     if(!Lab.Earth(v.mainBody)||v.packed||failed||writer!=null)return;
     if(isCube&&!pulse&&(cube.cfg==null||forces.applied==0)){Lab.Log("Capture waiting for 2U model");return;}
     if(own)Desk.BeginTrace();duration=length; rows=0; last=-1; begin=-1;captureId=v.id;
     swept=0;previousRadius=Vector3d.zero;startWall=Time.realtimeSinceStartup;
     stem="VLEO_"+Status+"_"+DateTime.Now.ToString("yyyyMMdd_HHmmss_fff",Lab.CI);
     if(isCube&&!pulse){Nominal.Verify(v);cube.cfg.Save(stem);cube.Sync();}
     writer=new StreamWriter(Path.Combine(Lab.Output,stem+".csv"),false,new UTF8Encoding(false));
     label="REC";
     writer.WriteLine("ut_s,t_s,step_s,lat_geoc_deg,lon_deg,h_rss_m,lat_geod_deg,h_ell_m,"+
       "xi_m,yi_m,zi_m,vxi_mps,vyi_mps,vzi_mps,xe_m,ye_m,ze_m,vxe_mps,vye_mps,vze_mps,"+
       "bx_i_x,bx_i_y,bx_i_z,by_i_x,by_i_y,by_i_z,bz_i_x,bz_i_y,bz_i_z,"+
       "wx_b_radps,wy_b_radps,wz_b_radps,nadir_deg,sma_m,ecc,inc_deg,lan_deg,period_s,mass_kg,"+
       "sun_fraction,area_drag_m2,area_sun_m2,"+(isCube?"":"wings,")+"rho_kgm3,T_K,drag_N,srp_N,applied,dv_drag_cum_mps,rel_speed_mps,"+
       "f107_prev,f107_mean81,ap_daily,ap_3h,interp81,gfz_quality,cd,cr,ut1_approx_s,ec,ec_cap,"+
       "rb_wx_world,rb_wy_world,rb_wz_world,fx_i_N,fy_i_N,fz_i_N,mu_m3s2,radius_m,rotation_s,sas,physics_dt_s,"+
       "sun_i_x_m,sun_i_y_m,sun_i_z_m,sas_nadir,vx_center_mps,vy_center_mps,vz_center_mps,"+
       "aero_x_Nm,aero_y_Nm,aero_z_Nm,srp_x_Nm,srp_y_Nm,srp_z_Nm,cp_drag_m,cp_sun_m,"+
       "wheel_x_Nm,wheel_y_Nm,wheel_z_Nm,hx_Nms,hy_Nms,hz_Nms,wheel_power_W,hold,limits,ix_kgm2,iy_kgm2,iz_kgm2,"+
       "rate_error_radps,"+(isCube?"":"comm_home,comm_quality,comm_delay_s,")+"activation_ok"+
       (isCube?",geomag_x_T,geomag_y_T,geomag_z_T,dipole_x_Am2,dipole_y_Am2,dipole_z_Am2,"+
       "mag_x_Nm,mag_y_Nm,mag_z_Nm,gg_x_Nm,gg_y_Nm,gg_z_Nm,gyro_x_Nm,gyro_y_Nm,gyro_z_Nm,"+
       "net_x_Nm,net_y_Nm,net_z_Nm,fa_x_N,fa_y_N,fa_z_N,vs_x_mps,vs_y_mps,vs_z_mps,"+
       "wheel_peak_ratio,unloading,field_ok,solar_W,mtq_W,adcs_W,unmet_W,q_Pa,Kn,"+
       "frac_He,frac_O,frac_N2,frac_O2,frac_Ar,frac_H,frac_N,number_m3,com_x_m,com_y_m,com_z_m"+(pulse?"":ExtendedHeader):""));
     writer.Flush();
     File.WriteAllText(Path.Combine(Lab.Output,stem+".txt"),
       "source=KSP 1.12.5 RSS "+Status+" | VLEOOrbitLab 13\nro="+Lab.RO+"\n"+
       (isCube&&!pulse?"environment_version=13\ncontract_gap="+Desk.Gap+"\ncontract_cadence="+Desk.Contract+"\n":"")+
       (isCube?"objectives=attitude,orbit,earth_observation,control\npilot="+Lab.Flag("-vleocontroller")+"\n":"")+
       (isCube&&!pulse?"neutral_model="+(cube.atmosphere==null?"NRLMSISE-00":"NRLMSIS-2.1")+"\nceres2018="+cube.walls.useMap+"\ngas_energy="+cube.walls.gasExchange+"\n":"")+
       (isCube&&!pulse?"testflight="+Nominal.check+"\nfault_injection=False\npanel_rotation="+cube.panels+"\nmag_feedback="+(cube.cfg.realistic&&cube.cfg.On("magnetometer"))+"\n":"")+
       "bus="+(isCube?"VLEO2U":"legacy")+"\napo_km="+Lab.Arg("-vleoapo")+"\ngps="+Lab.Flag("-vleogps")+"\ngps_start_registered="+Navigation.registered+"\nsurface="+(!Lab.Flag("-vleonosurface"))+"\n"+
       (isCube?"aero="+cube.kind+(pulse?"\npulse_only=True":"\nconfig="+stem+".ini\nseed="+cube.cfg.seed+"\nreference="+cube.cfg.rigid+
         "\nsensor_feedback="+cube.cfg.realistic+"\nnasa42=df4fbdf5bf75557a06b9dd3aeb8693b98392e334\nHWM14="+cube.cfg.On("wind"))+
         "\ninitial_hy_fraction="+cube.fill.ToString("R",Lab.CI)+
         "\ndipole_limit_Am2="+cube.dipole.ToString("R",Lab.CI)+"\ndrift="+cube.drift+"\npulse="+pulse+"\nacquire="+Lab.Flag("-vleoslew")+
         "\nbody_m=0.20,0.10,0.10\ncm_m="+(pulse?"see_csv":String.Format(Lab.CI,"{0:R},{1:R},{2:R}",cube.cfg.com.x,cube.cfg.com.y,cube.cfg.com.z))+"\npower_model=12 Wh chemical kJ, one RC branch, positive I discharge. EPS mask: 1 base clipped, 2 ADCS shed, 4 shunt.\n":
         "stack_and_couples="+forces.detailed+"\nwing_m2="+forces.wingArea.ToString("R",Lab.CI)+"\n")+
       "bounded_hold="+(isCube?cube.active:wheels.active)+"\nmax_torque_Nm="+(isCube?cube.maxTorque:wheels.maximum).ToString("R",Lab.CI)+"\ncapacity_Nms="+(isCube?cube.capacity:wheels.capacity).ToString("R",Lab.CI)+"\n"+
       "handoff_stable="+stable+"\n"+(isCube?"":"commnet="+HighLogic.CurrentGame.Parameters.Difficulty.EnableCommNet+"\n")+
       "save="+HighLogic.SaveFolder+"\nvessel="+v.vesselName+"\nguid="+v.id+"\n"+
       "demo_km="+Lab.Arg("-vleodemo")+"\ninc="+Lab.Arg("-vleoinc")+"\nlan="+Lab.Arg("-vleolan")+"\nphase="+Lab.Arg("-vleophase")+"\nepoch_ut_s="+Lab.Arg("-vleout")+"\n"+
       "seconds_requested="+duration.ToString("R",Lab.CI)+"\nstop_at_lap="+lap+"\nbatch="+batch.ToString("R",Lab.CI)+"\n"+
       "drag_requested="+(forces.requested&&forces.useDrag)+"\nsrp_requested="+(forces.requested&&forces.useLight)+"\n"+
       "flight_observations=simulation reference only, 1x unpacked FixedUpdate. Pauses and packed flight excluded.\n"+
       (isCube&&!pulse?"E: ITRF, I: RSS game inertial with nominal GCRS = Rz(+99.950408751145 deg) I. ie_ij maps I to E. f_i is non-gravitational. grav_add is differential.\n":
       "E: RSS body axes. I: rotated E by +2pi*UT/rotation_period.\n")+
       (isCube?"B: local +X,+Z,+Y, nominal T,-N,-R. Carrier torque in B. H, motor, fric, spin and axis torque in individual wheel axes. Wheel H logged after u(t)*dt. net includes -omega cross H but not -omega cross J omega. ix,iy,iz are principal moments.\n":
         "B: reference transform right, up, minus forward. Columns B in I. Angular rate from rigidbody (see calibration).\n")+
       "v*i_mps raw velocity; v*_center_mps uses previous/current mean for Principia to compensate the observed half-step offset.\n"+
       "srp_N and srp_*_Nm include Earth radiation and thermal recoil in the face model. cr is direct Sun only. T_K is air.\n"+
       "Wheel torques are on carrier. Motor and bearing columns use rotor sign. Wheel H, temperature and support motion are end-step.\n"+
       "Star q is an observation only if star_sample=star_valid=1. star_mask bits Sun 1 Earth 2 Moon 4 slew 8 power 16 other 32 identification 64. Body to I, scalar first.\n"+
       "All non-gravitational force fields describe VLEO module requests only. Zero is not proof of no other perturbations.\n");
     if(isCube&&!pulse){
       spotWriter=new StreamWriter(Path.Combine(Lab.Output,stem+".spots"),false,new UTF8Encoding(false));
       Desk.Archive(stem);
       if(Lab.Flag("-vleocontroller")){
         try {
           pilotFailure=false;
           if(!Navigation.registered)throw new InvalidOperationException("GPS not registered");
           pilot=new Loop(stem);cube.SetExternal(true);
         }catch(Exception ex){ControllerError(ex);return;}
       }
     }
     Lab.Log("Start recording "+stem+" duration="+duration);
   }
   void ControllerError(Exception ex){
     pilotFailure=true;
     Lab.Log("Local control stopped at row "+rows+": "+ex);
     CloseLog("controller error");label="CTRL ERR";
   }
   void CloseLog(string reason){
     if(writer==null)return;
     if(pilot!=null){
       cube.SetExternal(false);pilot.Dispose();pilot=null;
     }
     if(spotWriter!=null){spotWriter.Dispose();spotWriter=null;}
     Desk.Stop();var w=writer; writer=null; w.Flush();w.Dispose();label="SAVED";
     if(fast){Time.timeScale=1f;fast=false;}
     File.AppendAllText(Path.Combine(Lab.Output,stem+".txt"),
       "stop_reason="+reason+"\nrows="+rows+"\nspan_s="+(last-begin).ToString("R",Lab.CI)+"\n"+
       "angle_deg="+(swept*180/Math.PI).ToString("R",Lab.CI)+"\nwall_s="+(Time.realtimeSinceStartup-startWall).ToString("R",Lab.CI)+"\n");
     Lab.Log("Stop recording "+stem+" rows="+rows+" span="+(last-begin).ToString("F4",Lab.CI)+" reason="+reason);
   }
   void OnDestroy(){panels.Leave();chart.Dispose();Desk.Leave();surface.Dispose();cube.Dispose();CloseLog("left flight");}
   void OnApplicationQuit(){Cleanup.quitting=true;cube.Dispose();CloseLog("quit");}
   static void Field(StringBuilder sb,double value){if(sb.Length!=0)sb.Append(',');sb.Append(value.ToString("R",Lab.CI));}
   static void Vec(StringBuilder s,Vector3d v){Field(s,v.x);Field(s,v.y);Field(s,v.z);}
   const string ExtendedHeader=",rho_base_kgm3,rho_multiplier,wind_n_mps,wind_e_mps,"+
     "T_px_K,T_py_K,T_pz_K,T_mx_K,T_my_K,T_mz_K,T_core_K,core_rate_Kps,solar_abs_W,earth_abs_W,aero_heat_W,radiated_W,heat_residual_W,"+
     "residual_x_Nm,residual_y_Nm,residual_z_Nm,photon_x_N,photon_y_N,photon_z_N,direct_N,earthlight_N,recoil_N,"+
     "fric_x_Nm,fric_y_Nm,fric_z_Nm,motor_x_Nm,motor_y_Nm,motor_z_Nm,spin_x_radps,spin_y_radps,spin_z_radps,"+
     "bend_x_rad,bend_y_rad,bend_z_rad,flex_x_rad,flex_y_rad,flex_z_rad,mount_x_rad,mount_y_rad,mount_z_rad,"+
     "jitter_x_rad,jitter_y_rad,jitter_z_rad,imu_x_radps,imu_y_radps,imu_z_radps,bias_x_radps,bias_y_radps,bias_z_radps,"+
     "star_sample,star_valid,star_mask,sun_angle_deg,earth_margin_deg,moon_margin_deg,star_qw,star_qx,star_qy,star_qz,star_age_s,"+
     "control_qw,control_qx,control_qy,control_qz,control_err_rad,bus_power,sensor_feedback,wind_up_mps,"+
     "iri_ok,iri_ut_s,ne_m3,Te_K,Oplus_pct,tec_1500_TECU,float_V,charge_C,debye_m,ion_rho_kgm3,"+
     "lorentz_x_N,lorentz_y_N,lorentz_z_N,ion_x_N,ion_y_N,ion_z_N,plasma_x_Nm,plasma_y_Nm,plasma_z_Nm,"+
     "af_valid,af_wx_radps,af_wy_radps,af_wz_radps,"+
     "af_px_fx_N,af_px_fy_N,af_px_fz_N,af_px_tx_Nm,af_px_ty_Nm,af_px_tz_Nm," +
     "af_py_fx_N,af_py_fy_N,af_py_fz_N,af_py_tx_Nm,af_py_ty_Nm,af_py_tz_Nm," +
     "af_pz_fx_N,af_pz_fy_N,af_pz_fz_N,af_pz_tx_Nm,af_pz_ty_Nm,af_pz_tz_Nm," +
     "af_mx_fx_N,af_mx_fy_N,af_mx_fz_N,af_mx_tx_Nm,af_mx_ty_Nm,af_mx_tz_Nm," +
     "af_my_fx_N,af_my_fy_N,af_my_fz_N,af_my_tx_Nm,af_my_ty_Nm,af_my_tz_Nm," +
     "af_mz_fx_N,af_mz_fy_N,af_mz_fz_N,af_mz_tx_Nm,af_mz_ty_Nm,af_mz_tz_Nm," +
     "af_spin_x_Nm,af_spin_y_Nm,af_spin_z_Nm,tam_sample,tam_mask,tam_fresh,tam_age_s,"+
     "tam_x_T,tam_y_T,tam_z_T,tam_ctrl_x_T,tam_ctrl_y_T,tam_ctrl_z_T,tam_self_x_T,tam_self_y_T,tam_self_z_T,"+
     "rod_cmd_x_Am2,rod_cmd_y_Am2,rod_cmd_z_Am2,rod_heat_W,msis21,Texo_K,"+
     "earth_sw_in_W,earth_lw_in_W,gas_px_Wm2,gas_py_Wm2,gas_pz_Wm2,gas_mx_Wm2,gas_my_Wm2,gas_mz_Wm2,"+
     "cell_oc_V,cell_V,cell_A,cell_R_ohm,cell_polar_V,cell_rc_J,cell_rc_W,cell_W,cell_chemical_W,cell_heat_W,"+
     "eps_loss_W,eps_shunt_W,eps_base_W,eps_native_W,eps_available_W,eps_error_W,eps_mask,"+
     "request_x_Nm,request_y_Nm,request_z_Nm,axis_x_Nm,axis_y_Nm,axis_z_Nm,"+
     "set_x_Nm,set_y_Nm,set_z_Nm,servo_x_Nm,servo_y_Nm,servo_z_Nm,"+
     "motor_x_A,motor_y_A,motor_z_A,motor_rms_x_A,motor_rms_y_A,motor_rms_z_A,motor_rail_V,motor_fraction,drive_mask,cmd_age_s,pilot_frame,pilot_mode,"+
     "stop_x_Nm,stop_y_Nm,stop_z_Nm,star_mount_x_rad,star_mount_y_rad,star_mount_z_rad,star_rms_x_rad,star_rms_y_rad,star_rms_z_rad,"+
     "camera_extra_W,star_extra_W,gnss_extra_W,star_beta_ix,star_beta_iy,star_beta_iz,aberr_x_rad,aberr_y_rad,aberr_z_rad,"+
     "wave_rho_factor,wave_n_mps,wave_e_mps,wave_up_mps,wave_activity,aero_detail_mask,geom_unmasked_m2,"+
     "geom_shadow_m2,geom_facets,rail_drag_N,lens_drag_N,gsi_sigma_n,gsi_sigma_t,gsi_alpha,"+
     "gsi_coverage,rail_heat_W,lens_heat_W,geom_wetted_m2,star_bend_x_rad,star_bend_y_rad,star_bend_z_rad,"+
     "star_flex_x_rad,star_flex_y_rad,star_flex_z_rad,gyro_bend_x_rad,gyro_bend_y_rad,gyro_bend_z_rad,gyro_support_x_radps,"+
     "gyro_support_y_radps,gyro_support_z_radps,gnss_bend_x_rad,gnss_bend_y_rad,gnss_bend_z_rad,gnss_shift_x_m,gnss_shift_y_m,"+
     "gnss_shift_z_m,gnss_drift_x_mps,gnss_drift_y_mps,gnss_drift_z_mps,camera_shift_x_m,camera_shift_y_m,camera_shift_z_m,"+
     "panel_mode_rad,panel_rate_radps,support_rms_Nm,support_substeps,storm_valid,dst_nT,storm_x_T,"+
     "storm_y_T,storm_z_T,tam_platform_x_T,tam_platform_y_T,tam_platform_z_T,wheel_loop_x_Am2,wheel_loop_y_Am2,"+
     "wheel_loop_z_Am2,eps_loop_x_Am2,eps_loop_y_Am2,eps_loop_z_Am2,eddy_x_Am2,eddy_y_Am2,eddy_z_Am2,"+
     "disturbance_x_Am2,disturbance_y_Am2,disturbance_z_Am2,eddy_heat_W,eddy_stored_J,eddy_input_W,star_count,"+
     "star_matched,star_residual_px,osc_bias_s,osc_rate,osc_err,bus_work_s,gyro_bus_s,"+
     "gyro_tag_s,star_bus_s,star_tag_s,camera_bus_s,camera_tag_s,gnss_bus_s,gnss_tag_s,"+
     "tam_bus_s,tam_tag_s,hk_bus_s,hk_tag_s,gyro_a_x_mps2,gyro_a_y_mps2,gyro_a_z_mps2,"+
     "gyro_nl_x_radps,gyro_nl_y_radps,gyro_nl_z_radps,T_sample_K,optical_qw,optical_qx,optical_qy,"+
     "optical_qz,ie_00,ie_01,ie_02,ie_10,ie_11,ie_12,"+
     "ie_20,ie_21,ie_22,earth_wx_radps,earth_wy_radps,earth_wz_radps,eop_xp_arcsec,"+
     "eop_yp_arcsec,eop_ut1_s,eop_dx_mas,eop_dy_mas,grav_static_x_mps2,grav_static_y_mps2,grav_static_z_mps2,"+
     "grav_solid_x_mps2,grav_solid_y_mps2,grav_solid_z_mps2,grav_ocean_x_mps2,grav_ocean_y_mps2,grav_ocean_z_mps2,grav_pn_x_mps2,"+
     "grav_pn_y_mps2,grav_pn_z_mps2,grav_add_x_mps2,grav_add_y_mps2,grav_add_z_mps2,gg_extra_x_Nm,gg_extra_y_Nm,"+
     "gg_extra_z_Nm,ref_source,ref_age_s,ref_h_x_Nms,ref_h_y_Nms,ref_h_z_Nms,motor_rl,"+
     "motor_request_x_V,motor_request_y_V,motor_request_z_V,motor_applied_x_V,motor_applied_y_V,motor_applied_z_V,motor_start_x_A,"+
     "motor_start_y_A,motor_start_z_A,motor_end_x_A,motor_end_y_A,motor_end_z_A,motor_di_x_Aps,motor_di_y_Aps,"+
     "motor_di_z_Aps,motor_inductive_J,motor_inductive_W,motor_dump_W,motor_terminal_W,motor_mid_adjust_W,motor_brake_W,"+
     "motor_copper_W,body_flex_q_rad,body_flex_rate_radps,body_flex_h_x_Nms,body_flex_h_y_Nms,body_flex_h_z_Nms,body_flex_mean_h_x_Nms,"+
     "body_flex_mean_h_y_Nms,body_flex_mean_h_z_Nms,body_flex_tau_x_Nm,body_flex_tau_y_Nm,body_flex_tau_z_Nm,body_flex_energy_J,body_flex_heat_W";
   static void Quat(StringBuilder s,Att q){Field(s,q.w);Field(s,q.x);Field(s,q.y);Field(s,q.z);}
   void Extended(StringBuilder s){
     Instruments a=cube.sensor;
     Surfaces t=cube.walls;
     Field(s,cube.met.rhoModel);Field(s,cube.met.multiplier);Field(s,cube.met.wind[0]);Field(s,cube.met.wind[1]);
     for(int j=0;j<6;j++)Field(s,t.t[j]);
     Field(s,t.core);Field(s,t.dTdt);Field(s,t.absorbedW);Field(s,t.earthW);Field(s,t.airW);Field(s,t.emitW);Field(s,t.heatBalance);
     Vec(s,cube.residual);Vec(s,cube.photon);Field(s,cube.cfg.rigid?cube.photon.magnitude:t.lightForce.magnitude);
     Field(s,t.earthForce.magnitude);Field(s,t.thermalForce.magnitude);
     Vec(s,a.friction);Vec(s,a.motor);Vec(s,a.spin);Vec(s,t.bend);Vec(s,a.flexAtSample);Vec(s,a.exposure);Vec(s,a.rms);
     Vec(s,a.reading);Vec(s,a.bias);Field(s,a.sampled?1:0);Field(s,a.valid);Field(s,a.reason);
     for(int j=0;j<3;j++)Field(s,a.angles[j]);
     Quat(s,a.star);Field(s,a.age);Quat(s,a.estimate);Field(s,a.estError.magnitude);Field(s,cube.busPower?1:0);Field(s,cube.cfg.realistic?1:0);
     Space g=cube.space;
     Field(s,cube.met.up);Field(s,g.valid?1:0);Field(s,g.sampleUT);
     Field(s,g.iri[0]);Field(s,g.iri[3]);Field(s,g.iri[4]);Field(s,g.iri[5]);
     Field(s,g.potential);Field(s,g.charge);Field(s,g.debye);Field(s,g.ionDensity);
     Vec(s,g.lorentz);Vec(s,g.ionLoad);Vec(s,g.torque);
     Field(s,cube.load[47]);
     for(int j=0;j<3;j++)Field(s,cube.rate[j]);
     for(int j=11;j<47;j++)Field(s,cube.load[j]);
     for(int j=48;j<51;j++)Field(s,cube.load[j]);
     var tam=cube.tam;
     Field(s,tam.sample?1:0);Field(s,tam.mask);Field(s,tam.fresh?1:0);Field(s,tam.age);
     Vec(s,tam.measurement);Vec(s,tam.reading);Vec(s,tam.interference);
     Vec(s,tam.command);Field(s,tam.rodPower);
     var atm=cube.atmosphere;
     Field(s,atm!=null?1:0);Field(s,atm!=null?atm.exo:-1);
     Field(s,t.shortwave);Field(s,t.longwave);
     for(int j=0;j<6;j++)Field(s,t.gasFlux[j]);
     Electric e=cube.eps;
     Field(s,e.oc);Field(s,e.terminal);Field(s,e.current);Field(s,e.ohm);Field(s,e.polar);
     Field(s,e.storedRC);Field(s,e.rcPower);Field(s,e.dcPower);Field(s,e.chemical);Field(s,e.heat);
     Field(s,e.loss);Field(s,e.shunt);Field(s,e.baseLoad);Field(s,e.native);Field(s,e.available);Field(s,e.closure);Field(s,e.mask);
     Actuation d=cube.servo;
     Vec(s,d.wheelRequest);Vec(s,cube.axisTorque);Vec(s,d.target);Vec(s,d.mean);
     Vec(s,d.current);Vec(s,d.rmsCurrent);Field(s,d.rail);Field(s,d.fraction);Field(s,d.mask);Field(s,d.age);Field(s,d.frame);Field(s,d.mode);
     Vec(s,a.reaction);Vec(s,a.starExposure);Vec(s,a.starRms);
     Field(s,a.cameraW);Field(s,a.starW);Field(s,a.gpsW);
     Vec(s,a.stellarBeta);Vec(s,a.aberration);
     Field(s,cube.met.rhoWave);Field(s,cube.met.waveN);Field(s,cube.met.waveE);Field(s,cube.met.waveU);Field(s,cube.met.activity);
     for(int j=0;j<13;j++)Field(s,cube.aeroModel.diag[j]);
     a.structure.Append(s);tam.Append(s);
     Field(s,a.starCount);Field(s,a.starMatched);Field(s,a.starResidual);
     a.time.Append(s);Vec(s,a.gyro12.acceleration);Vec(s,a.gyro12.error);Field(s,a.time.temperature);Quat(s,a.starReference);
     Gravity12 geo=cube.geo;
     EarthPose po=geo.pose;
     Vec(s,po.cx);Vec(s,po.cy);Vec(s,po.cz);Vec(s,po.w);
     Field(s,po.xp);Field(s,po.yp);Field(s,po.ut1);Field(s,po.dxMas);Field(s,po.dyMas);
     Vec(s,geo.harmonic);Vec(s,geo.bodyTide);Vec(s,geo.seaTide);Vec(s,geo.pn);Vec(s,geo.acc);Vec(s,geo.extraTorque);
     Field(s,cube.guide.source);Field(s,cube.guide.age);Vec(s,cube.observedH);
     d.Append12(s);cube.flexBody.Append(s);
   }
   Vector3d previousVelocity;
   Guid previousId;
   double previousTime=-1;
   static bool SavedPrior(Vessel v){
     var p=v.rootPart.FindModuleImplementing<VLEOCubeBody>();
     return p!=null&&!String.IsNullOrEmpty(p.injectionPrior);
   }
   void FixedUpdate(){
     if(failed||FlightDriver.Pause)return;
     Vessel v=FlightGlobals.ActiveVessel;
     ready=v!=null&&v.loaded&&!v.packed&&v.rootPart!=null&&v.rootPart.rb!=null&&FlightGlobals.ready&&Lab.Earth(v.mainBody)&&TimeWarp.CurrentRateIndex==0;
     if(writer!=null&&(!ready||captureId!=v.id))CloseLog("left 1x physics or switched vessel");
     if(!ready && wheels.active)wheels.Stop("left physics");
     if(!ready)return;
     try{
       double ut=Planetarium.GetUniversalTime();
       if(firstUt<0)firstUt=ut;
       f.Update(v,ut);
       if(f.h<0||Math.Abs(f.h-v.altitude)>1500)return;
       if(writer!=null&&lap&&f.h<140001.0){CloseLog("RSS boundary");return;}
       if(writer!=null&&isCube&&Math.Abs(Time.fixedDeltaTime-.02)>1e-6){CloseLog("step changed");return;}
       if(cubeInitialized&&v.rootPart.partInfo.name=="VLEO2U"){
         Part main=v.rootPart;
         if(pulseTick==1||pulseTick==25||pulseTick==50||pulseTick==75||pulseTick==100||pulseTick==200||pulseTick==1999){
           Vector3d a=main.rb.angularVelocity;
           Lab.Log("Inertia t="+pulseTick+" rb="+(main.rb.inertiaTensor*1000f).ToString("F8")+" jKSP="+v.MOI.ToString("F8")+" w_body "+f.AxialBody(a).ToString("F10")+" nadir="+Vector3d.Angle(f.axis,-f.r)+" xdot="+Vector3d.Dot(f.side,v.obt_velocity.normalized));
         }
         VLEOCubeBody.Calibrate(main);
         if(pulse&&pulseTick<100)main.AddTorque(f.AxialWorld(new Vector3d(1e-8,2e-8,0))*(pulseTick<50?1:-1));
         pulseTick++;
       }
       isCube=v.rootPart.partInfo.name=="VLEO2U"&&v.vesselName=="VLEO-01"&&v.parts.Count==1;
       forces.Step(v,f,ut,isCube&&!pulse&&(cubeInitialized||(!auto&&Lab.folder==""&&SavedPrior(v)))?cube:null);
       wheels.Step(v,f);
       Vector3d rawVelocity=f.Inertial(v.obt_velocity);
       Vector3d centred=Lab.NBody&&v.id==previousId&&Math.Abs(ut-previousTime-Time.fixedDeltaTime)<1e-4 ?
         (previousVelocity+rawVelocity)*0.5:rawVelocity;
       previousVelocity=rawVelocity;previousId=v.id;previousTime=ut;
       nadir=Math.Atan2(Vector3d.Cross(f.axis,-f.r.normalized).magnitude,Vector3d.Dot(f.axis,-f.r.normalized))*180/Math.PI;
       rateError=(Vector3d.Cross(f.r,v.obt_velocity)/f.r.sqrMagnitude-(Vector3d)v.rootPart.rb.angularVelocity).magnitude;
       if(writer==null)return;
       if(isCube&&!pulse&&forces.applied==0){CloseLog("left coupled 2U domain");return;}
       if(last>=0&&ut<last){CloseLog("time reversal");return;}
       if(ut==last)return;
       var currentRadius=f.Inertial(f.r.normalized);
       if(begin<0)begin=ut;
       else swept+=Math.Atan2(Vector3d.Cross(previousRadius,currentRadius).magnitude,Vector3d.Dot(previousRadius,currentRadius));
       previousRadius=currentRadius;
       var sb=new StringBuilder(970);
       Field(sb,ut);Field(sb,ut-begin);Field(sb,last<0?0:ut-last);
       Field(sb,f.latitude);Field(sb,f.longitude);Field(sb,f.h);Field(sb,f.geodetic);Field(sb,f.hell);
       Vec(sb,f.Inertial(f.r));Vec(sb,f.Inertial(v.obt_velocity));Vec(sb,f.Fixed(f.r));Vec(sb,f.Fixed(f.surfaceVelocity));
       Vec(sb,f.Inertial(f.side));Vec(sb,f.Inertial(isCube?-f.back:f.axis));Vec(sb,f.Inertial(isCube?f.axis:f.back));
       Vector3d w=v.rootPart.rb.angularVelocity;
       Vec(sb,isCube?-f.Body(w):f.AxialBody(w));
       Field(sb,nadir);Field(sb,v.orbit.semiMajorAxis);Field(sb,v.orbit.eccentricity);Field(sb,v.orbit.inclination);
       Field(sb,v.orbit.LAN);Field(sb,v.orbit.period);Field(sb,forces.mass);Field(sb,forces.illumination);
       Field(sb,forces.area);Field(sb,forces.solarArea);if(!isCube)Field(sb,forces.panels);Field(sb,forces.rho);Field(sb,forces.temperature);
       Field(sb,forces.drag);Field(sb,forces.srp);Field(sb,forces.applied);Field(sb,forces.dragDV);Field(sb,forces.relSpeed);
       Field(sb,forces.sw.previous);Field(sb,forces.sw.average);Field(sb,forces.sw.ap);Field(sb,forces.sw.history[1]);
       Field(sb,forces.sw.interps);Field(sb,forces.sw.status);Field(sb,forces.cd);Field(sb,forces.cr);Field(sb,ut%86400);
       double ec=0,cap=0;
       foreach(Part p in v.parts)foreach(PartResource x in p.Resources)if(x.resourceName=="ElectricCharge"){ec+=x.amount;cap+=x.maxAmount;}
       Field(sb,ec);Field(sb,cap);Vec(sb,w);Vec(sb,f.Inertial(forces.dragN+forces.srpN+
           (isCube&&!pulse?f.World(cube.space.lorentz+cube.space.ionLoad):Vector3d.zero)));
       Field(sb,v.mainBody.gravParameter);Field(sb,v.mainBody.Radius);Field(sb,v.mainBody.rotationPeriod);
       Field(sb,v.ActionGroups[KSPActionGroup.SAS]?1:0);Field(sb,Time.fixedDeltaTime);
       Vec(sb,f.Inertial(Planetarium.fetch.Sun.position-v.mainBody.position));
       Field(sb,v.ActionGroups[KSPActionGroup.SAS]&&v.Autopilot.Mode==VesselAutopilot.AutopilotMode.RadialOut?1:0);
       Vec(sb,centred);
       Vec(sb,isCube?cube.aero:f.AxialBody(forces.torqueDrag));Vec(sb,isCube?cube.solar:f.AxialBody(forces.torqueSolar));
       Field(sb,forces.cpDrag.magnitude);Field(sb,forces.cpSun.magnitude);
       if(isCube){
         Vec(sb,cube.command);Vec(sb,cube.store);Field(sb,cube.wheelW);Field(sb,cube.active?1:0);Field(sb,cube.limits);
         Vector3d j=v.rootPart.rb.inertiaTensor;Vec(sb,new Vector3d(j.x,j.z,j.y)*1000.0);
       }else{
         Vec(sb,wheels.command);Vec(sb,wheels.store);Field(sb,wheels.power);Field(sb,wheels.active?1:0);
         Field(sb,wheels.limits);Vec(sb,(Vector3d)v.MOI*1000.0);
       }
       Field(sb,rateError);
       if(!isCube){
         bool radio=HighLogic.CurrentGame.Parameters.Difficulty.EnableCommNet && v.connection!=null;
         bool contact=radio&&v.connection.IsConnectedHome;
         Field(sb,radio?(contact?1:0):-1);
         Field(sb,contact?v.connection.SignalStrength:-1);Field(sb,contact?v.connection.SignalDelay:-1);
       }
       Field(sb,stable?1:0);
       if(isCube){
         Vec(sb,cube.fieldB);Vec(sb,cube.moment);Vec(sb,cube.mag);Vec(sb,cube.gg);Vec(sb,cube.gyro);Vec(sb,cube.tau);
         Vec(sb,cube.forceB);Vec(sb,cube.vs);
         Field(sb,cube.peak);Field(sb,cube.unloading?1:0);Field(sb,cube.validField?1:0);Field(sb,cube.sunW);
         Field(sb,cube.magW);Field(sb,cube.useW);Field(sb,cube.unmetW);Field(sb,cube.load[6]);Field(sb,cube.load[9]);
         for(int j=2;j<10;j++)Field(sb,cube.air[j]);
         Vector3d cm=v.rootPart.rb.centerOfMass;Vec(sb,new Vector3d(cm.x,cm.z,cm.y));
         if(!pulse)Extended(sb);
       }
       if(spotWriter!=null&&cube.sensor.sampled){
         var line=new StringBuilder(4096);
         Field(line,rows);Field(line,cube.sensor.starCount);
         if(cube.sensor.lastFrame!=null)foreach(StarPoint pt in cube.sensor.lastFrame.Points){
           Field(line,pt.U);Field(line,pt.V);Field(line,pt.Electrons);
         }
         spotWriter.WriteLine(line.ToString());spotWriter.Flush();
       }
       string record=sb.ToString();writer.WriteLine(record);
       if(isCube&&!pulse&&rows%10==0)Desk.Telemetry(record);
       int latest=rows++;
       if(pilot!=null&&latest%5==0){
         writer.Flush();
         try{pilot.Poll(latest,cube);}catch(Exception ex){ControllerError(ex);return;}
       }else if(rows%50==0)writer.Flush();
       last=ut;
       if(lap&&swept>=2*Math.PI)CloseLog("lap");
       else if(ut-begin>=duration-0.4*Time.fixedDeltaTime)CloseLog("complete");
     } catch(Exception e){failed=true;CloseLog("error");Lab.Log("Physics / record error: "+e);}
   }
   static void Swatch(float x,float y,float w,float h,Color color){
     Color original=GUI.color;GUI.color=color;
     GUI.DrawTexture(new Rect(x,y,w,h),Texture2D.whiteTexture);GUI.color=original;
   }
   void Meter(float x,float y,double percent,Color color){
     Swatch(x,y,136,4,new Color(.15f,.24f,.31f,1));
     if(percent>0)Swatch(x,y,136*Mathf.Clamp01((float)percent),4,color);
   }
   void CubeHud(){
     float x=16,y=Mathf.Clamp(Screen.height*.267f,Math.Min(202,Screen.height-364),Math.Max(205,Screen.height-381));
     bool error=failed||forces.failed||pilotFailure;
     var cyan=new Color(.26f,.83f,.97f);var mint=new Color(.39f,.91f,.71f);var amber=new Color(1f,.73f,.29f);
     Swatch(x,y,318,357,new Color(.025f,.065f,.103f,.93f));
     Swatch(x,y,318,33,new Color(.045f,.137f,.196f,.96f));Swatch(x,y,3,33,error?amber:cyan);
     GUI.Label(new Rect(x+11,y+5,215,23),"VLEO-01    /    2U     "+Status,head);
     badge.normal.textColor=error?amber:mint;
     GUI.Label(new Rect(x+221,y+4,84,24),error?"异常":pilot!=null?"本机闭环":label=="REC"?"记录中":label=="SAVED"?"已保存":"准备中",badge);
     if(!ready||cube.sensor==null){
       GUI.Label(new Rect(x+12,y+41,292,22),"等待一倍速物理步     /     F8 隐藏",info);return;
     }
     GUI.Label(new Rect(x+11,y+38,298,22),string.Format(Lab.CI,"{0:F2} km       {1:F3} km/s         {2:F2} kg",f.h/1000,FlightGlobals.ActiveVessel.obt_velocity.magnitude/1000,forces.mass),info);
     GUI.Label(new Rect(x+11,y+59,298,22),string.Format(Lab.CI,"对地偏角  {0:F4}°       日照  {1:F1}%",nadir,forces.illumination*100),info);
     GUI.Label(new Rect(x+11,y+80,298,22),forces.applied==0?"热层模型未启用":string.Format(Lab.CI,"MSIS   {0:E2} kg/m3       {1:F3} mN",forces.rho,forces.drag*1000),info);
     GUI.Label(new Rect(x+11,y+101,298,22),string.Format(Lab.CI,"北风 / 东风  {0:F0}/{1:F0} m/s    核心  {2:F1} K",cube.met.wind[0],cube.met.wind[1],cube.walls.core),info);
     Swatch(x+14,y+129,289,1,new Color(.18f,.34f,.42f));
     string mode=!cube.active?"自由":(cube.limits&2)!=0?"限幅":cube.unloading&&cube.dipole>0?"卸载":"跟踪";
     GUI.Label(new Rect(x+11,y+135,148,22),string.Format(Lab.CI,"飞轮  {0:F1}%  {1}",100*cube.peak,mode),info);
     GUI.Label(new Rect(x+164,y+135,139,22),string.Format(Lab.CI,"电池  {0:F1}%",cube.chargeFraction*100),info);
     Meter(x+14,y+160,cube.peak,cube.peak>=.60?amber:cyan);
     Meter(x+167,y+160,cube.chargeFraction,cube.chargeFraction<=.2?amber:mint);
     GUI.Label(new Rect(x+11,y+170,298,22),string.Format(Lab.CI,"H   {0:F3} / {1:F1} mN m s      MTQ   {2:F3} A m2",cube.peak*cube.capacity*1000,cube.capacity*1000,cube.moment.magnitude),info);
     GUI.Label(new Rect(x+11,y+191,298,22),string.Format(Lab.CI,"IGRF   {0:F1} uT    PV   {1:F2} W    ADCS   {2:F2} W",cube.fieldB.magnitude*1e6,cube.sunW,cube.useW),info);
     GUI.Label(new Rect(x+11,y+212,298,22),string.Format(Lab.CI,"星敏  {0}      姿态误差  {1:F1} µrad",cube.sensor.valid==1?"有效":"遮挡",cube.sensor.estError.magnitude*1e6),info);
     Swatch(x+14,y+239,289,1,new Color(.18f,.34f,.42f));
     GUI.Label(new Rect(x+11,y+245,298,22),string.Format(Lab.CI,"{0} 行     /     {1:F1} 秒     /     1 倍速",rows,Math.Max(0,last-begin)),info);
     GUI.Label(new Rect(x+11,y+266,298,22),"Alt+G    "+surface.state+"     NASA / ESA",info);
     GUI.Label(new Rect(x+11,y+287,298,23),"F6  记录          F7  截图          F8  面板",info);
     if(Desk.Ready){
       Swatch(x+10,y+316,298,32,new Color(.06f,.27f,.33f,.98f));
       GUI.Label(new Rect(x+72,y+319,235,26),"打开物理控制台    Alt + P",head);
       if(GUI.Button(new Rect(x+10,y+316,298,32),GUIContent.none,GUIStyle.none))Desk.OpenFlight();
     }
   }
   void OnGUI(){
     if(Desk.Visible){Desk.Draw();return;}
     if(!visible||!HighLogic.LoadedSceneIsFlight || FlightGlobals.ActiveVessel==null || KSP.UI.UIMasterController.Instance==null || !KSP.UI.UIMasterController.Instance.IsUIShowing)return;
     if(head==null){
       head=new GUIStyle(GUI.skin.label);head.font=Desk.Typeface;head.fontSize=15;head.fontStyle=FontStyle.Bold;head.normal.textColor=new Color(.49f,.93f,1f);
       info=new GUIStyle(GUI.skin.label);info.font=Desk.Typeface;info.fontSize=13;info.normal.textColor=Color.white;
       badge=new GUIStyle(info);badge.normal.textColor=new Color(.51f,.94f,.71f);badge.alignment=TextAnchor.MiddleRight;
     }
     if(isCube){if(own&&!displayFault&&FlightGlobals.ActiveVessel.id==ownID){try{MonitorWindow();}catch(Exception e){FailDisplay(e);}}else CubeHud();return;}
     float x=16,y=260;
     Color col=GUI.color;GUI.color=new Color(.018f,.05f,.09f,.91f);
     GUI.DrawTexture(new Rect(x,y,298,isCube?294:204),Texture2D.whiteTexture);GUI.color=col;
     GUI.Label(new Rect(x+12,y+7,260,23),(isCube?"VLEO  /  2U     ":"VLEO  /  EARTH     ")+Status,head);
     GUI.Label(new Rect(x+200,y+6,83,23),failed||forces.failed||pilotFailure?"ERROR":pilot!=null?"LIVE":label,badge);
     string state=!ready?"1x physics required":string.Format(Lab.CI,"{0:F2} km       {1:F2} km/s        {2:F1} kg",f.h/1000,FlightGlobals.ActiveVessel.obt_velocity.magnitude/1000,forces.mass);
     GUI.Label(new Rect(x+12,y+35,280,22),state,info);
     GUI.Label(new Rect(x+12,y+58,280,22),String.Format(Lab.CI,"Nadir   {0:F4} deg       Sun   {1:F0}%    ",nadir,forces.illumination*100),info);
     string atmosphere=Lab.Decay?"Decay handled by SWAOD":(forces.applied==0||!ready?"MSIS forces inactive":string.Format(Lab.CI,"MSIS   {0:E2} kg/m3       {1:F2} mN",forces.rho,forces.drag*1000));
     GUI.Label(new Rect(x+12,y+81,280,22),atmosphere,info);
     GUI.Label(new Rect(x+12,y+104,280,22),string.Format(Lab.CI,"{0} rows   /   {1:F1} s   /   1x",rows,Math.Max(0,last-begin)),info);
     GUI.Label(new Rect(x+12,y+127,280,23),"F6  record       F7  image       F8  panel",info);
     GUI.Label(new Rect(x+12,y+150,280,23),"Alt+G   "+surface.state+"     NASA / ESA",info);
     string mode=wheels.active?((wheels.limits&2)!=0?"SATURATED":"HOLD"):(FlightGlobals.ActiveVessel.ActionGroups[KSPActionGroup.SAS]?"SAS":"FREE");
     GUI.Label(new Rect(x+12,y+173,280,23),wheels.limitedMode?String.Format(Lab.CI,"Alt+H   {0}      |H|  {1:F2} N m s",mode,wheels.store.magnitude):mode,info);
   }
 }
}
