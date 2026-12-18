using System;
using System.Runtime.InteropServices;
using UnityEngine;
namespace VLEOOrbitLab {
 // Small satellite simulation. SI, right-handed B=(local +X,+Z,+Y), nominal (T,-N,-R).
 // Physical torques are applied on the game's own part, in kN m. No stock wheels.
 internal sealed class Small {
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_air(int doy,double sec,double km,double lat,double lon,double fmean,double fprev,[In] double[] ap7,int use_hist,[Out] double[] air);
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_field(double year,double lat,double lon,double r,[Out] double[] xyz);
   readonly double[] length={.2,.1,.1},cm=new double[3],flow=new double[3],field=new double[3];
   internal readonly double[] air=new double[10],load=new double[51],rate=new double[3];
   internal bool panels;
   internal readonly double maxTorque=Lab.Number(Lab.Arg("-vleotorque"),.001,.000001,5);
   internal readonly double capacity=Lab.Number(Lab.Arg("-vleohmax"),.003,.00001,100);
   internal readonly double dipole=Lab.Flag("-vleonomag")?0:Lab.Number(Lab.Arg("-vleodipole"),.2,0,.2);
   internal readonly double fill=Lab.Number(Lab.Arg("-vleofill"),0,-1,1);
   internal readonly int kind=Lab.Flag("-vleonodrag")?0:(int)Lab.Number(Lab.Arg("-vleoaero"),2,0,5);
   internal readonly double cd0=Lab.Number(Lab.Arg("-vleocd"),2.2,0,5);
   internal readonly bool drift=Lab.Flag("-vleodrift");
   internal Vector3d aero,solar,gg,gyro,mag,fieldB,moment,store,command,tau,omega,accelRequest,forceB,vs;
   internal double sunW,wheelW,magW,useW,torquePeak,chargeFraction,unmetW;
   internal bool unloading,active,validField;
   internal Settings cfg;
   internal Gravity12 geo;
   internal OrbitGuide guide;
   internal double stepUT;
   internal Vector3d observedH;
   readonly System.Collections.Generic.Queue<Readout> hk=new System.Collections.Generic.Queue<Readout>();
   struct Readout {internal double delivery;internal Vector3d value;}
   double readoutStep,readoutDelay;
   int hkTick;
   internal void Sync(){sensor.Resync();hkTick=0;}
   Vector3d QuantizedH(Vector3d h){
     for(int j=0;j<3;j++)h[j]=Math.Round(h[j]/readoutStep)*readoutStep;
     return h;
   }
   internal AeroGeometry aeroModel;
   internal FlexBody flexBody;
   internal Thermosphere met;
   internal Neutral21 atmosphere;
   internal Surfaces walls;
   internal Instruments sensor;
   internal Actuation servo;
   internal bool external;
   internal Vector3d axisTorque;
   internal Electric eps;
   internal Magnetic tam;
   internal Space space;
   internal Vector3d permanent,residual,photon;
   internal double rpmLimit;
   internal bool busPower;
   internal void Dispose(){if(space!=null){space.Dispose();space=null;}}
   internal int limits;
   int tick;
   Vector3d desired,mtq;
   Guid id;
   VLEOCubeBody body;
   internal double peak {get {return Peak(store)/capacity;}}
   static double Peak(Vector3d a){return Math.Max(Math.Abs(a.x),Math.Max(Math.Abs(a.y),Math.Abs(a.z)));}
   static double Area(Vector3d a){return .01*Math.Abs(a.x)+.02*(Math.Abs(a.y)+Math.Abs(a.z));}
   static Vector3d Cross(Vector3d x,Vector3d y){return Vector3d.Cross(x,y);}
   internal void SetExternal(bool selected){
     if(external==selected)return;
     if(servo!=null)servo.Flush();
     external=selected;
   }
   // A local pilot submits a command only after the corresponding observation packet.
   internal void Pilot(int row,int mode,Vector3d requested,Vector3d rod){
     if(!external||drift||cfg.rigid||!cfg.realistic)throw new InvalidOperationException("Invalid control mode");
     if(mode==0){requested=desired;rod=mtq;}
     if(mode==2){requested+=desired;rod+=mtq;}
     servo.Send(tick-1,Time.fixedDeltaTime,row,mode,requested,rod);
   }
   void NewVessel(Vessel v){
     id=v.id;tick=0;desired=mtq=Vector3d.zero;
     body=v.rootPart.FindModuleImplementing<VLEOCubeBody>();
     if(body==null)throw new InvalidOperationException("Cube module missing");
     if(body.setup==null)VLEOCubeBody.Calibrate(v.rootPart);
     cfg=body.setup;cm[0]=cfg.com.x;cm[1]=cfg.com.y;cm[2]=cfg.com.z;
     Dispose();
     space=new Space(cfg);guide=new OrbitGuide();
     guide.Restore(body.injectionPrior);body.injectionPrior=guide.upload;
     double degree=cfg.Get("gravity_degree",10,280);
     if(Math.Floor(degree)!=degree)throw new InvalidOperationException("Gravity degree must be integer");
     geo=new Gravity12((int)degree,cfg.On("solid_tides"),cfg.On("ocean_tides"),cfg.On("relativistic_gravity"),cfg.On("gravity_gradient_high"));
     aeroModel=new AeroGeometry(cfg);
     flexBody=new FlexBody(cfg);
     met=new Thermosphere(cfg);
     atmosphere=Lab.Flag("-vleomsis21")?new Neutral21():null;
     walls=new Surfaces(cfg,body);
     eps=new Electric(cfg.Set("battery_ocv_V",11,1,60),cfg.Get("battery_series_ohm",.001,2),
         cfg.Get("battery_polar_ohm",.0001,1),cfg.Get("battery_polar_tau_s",.2,5000),
         cfg.Get("battery_cold_per_K",0,.2),cfg.Get("pv_conversion_efficiency",.1,1),
         cfg.Get("rail_efficiency",.1,1),cfg.Get("battery_discharge_A",.001,20),cfg.Get("battery_charge_A",.001,20),
         cfg.Get("battery_min_V",1,60),cfg.Get("battery_max_V",1,60),cfg.Get("electronics_W",0,100),body.polarVolts);
     sensor=new Instruments(cfg,this);
     tam=new Magnetic(cfg);
     panels=cfg.On("rotating_panels");
     permanent=cfg.rigid?Vector3d.zero:cfg.V("remanence_Am2",-.2,.2);
     rpmLimit=cfg.Get("rpm_at_capacity",1,18000);
     servo=new Actuation(cfg,maxTorque,capacity,rpmLimit,dipole);
     if(body.loadedH){
       store=new Vector3d(body.hx,body.hy,body.hz);
       if(Peak(store)>capacity*1.000001)throw new InvalidOperationException("Saved wheel exceeds selected capacity");
     }else store=new Vector3d(0,capacity*fill,0);
     readoutStep=capacity/rpmLimit*cfg.Get("wheel_readout_rpm",.001,1000);
     readoutDelay=cfg.Get("housekeeping_delay_s",0,10);
     hkTick=0;hk.Clear();observedH=Vector3d.zero;
     unloading=body.unloading;
     body.SmallRadio();
     Lab.Log("2U controller enabled="+(!drift)+" Hmax="+capacity+" Tmax="+maxTorque+" dipole="+dipole+" H0="+store.ToString("F7")+" aero="+kind);
   }
   internal void Step(Vessel v,LabFrame f,double ut,Forces a,Vector3d toSun){
     if(v.id!=id || body==null)NewVessel(v);
     var p=v.rootPart;
     double dt=Time.fixedDeltaTime;
     if(!(dt>0&&dt<.1&&Math.Abs(a.mass-3.2)<.001))throw new InvalidOperationException("Invalid 2U mass or step");
     var sw=a.sw;
     if(tick==0)Lab.Log("2U initial atmosphere");
     if(atmosphere!=null)atmosphere.Get(sw,ut%86400,f.hell/1000,f.geodetic,f.longitude,air);
     else if(vleo_air(sw.doy,ut%86400,f.hell/1000,f.geodetic,f.longitude,sw.average,sw.previous,sw.history,sw.available?1:0,air)!=0)
       throw new InvalidOperationException("NRLMSISE-00 error");
     if(tick==0)Lab.Log("2U initial wind");
     vs=met.Apply(v,f,sw,ut,dt,air);
     if(tick==0)Lab.Log("2U initial surface; wind N/E="+met.wind[0]+"/"+met.wind[1]);
     a.rho=air[0];a.temperature=air[1];a.relSpeed=vs.magnitude;
     flow[0]=vs.x;flow[1]=vs.y;flow[2]=vs.z;
     omega=-f.Body(p.rb.angularVelocity);
     Vector3d spin=omega-f.Body(f.FromI(f.pose.w));
     rate[0]=spin.x;rate[1]=spin.y;rate[2]=spin.z;
     aeroModel.Compute(length,cm,flow,air,walls,kind,cd0,rate,panels,load);
     a.area=load[7];a.cd=load[8];a.drag=load[10];
     forceB=new Vector3d(load[0],load[1],load[2]);a.dragN=f.World(forceB);
     aero=new Vector3d(load[3],load[4],load[5]);
     a.cpDrag=Vector3d.zero;
     if(forceB.sqrMagnitude>1e-40)a.cpDrag=f.World(Cross(forceB,aero)/forceB.sqrMagnitude);
     Vector3d s=f.Body(toSun.normalized);
     double ratio=149597870700.0/toSun.magnitude,flux=1361*ratio*ratio*a.illumination;
     a.solarArea=Area(s);
     var r=f.r;
     Vector3d n=f.Body(r.normalized);
     if(cfg.rigid){
       a.srp=a.useLight?flux/299792458.0*a.cr*a.solarArea:0;
       photon=-s*a.srp;
       solar=Cross(-cfg.com,photon);
       sunW=flux*.28*.8*(.0129056*Math.Abs(s.y)+(s.z>0?.0064528:.0129056)*Math.Abs(s.z));
     }else{
       walls.Inputs(f,s,-n,v.mainBody.Radius/r.magnitude,flux,1361*ratio*ratio,air,flow,load[6],a.useLight,a.useDrag&&kind!=0);
       photon=walls.lightForce+walls.earthForce+walls.thermalForce;
       solar=walls.lightTorque+walls.earthTorque+walls.thermalTorque;
       a.srp=photon.magnitude;
       a.cr=flux*a.solarArea>1e-8?walls.lightForce.magnitude*299792458.0/(flux*a.solarArea):0;
       sunW=walls.solarW;
     }
     a.srpN=f.World(photon);
     a.cpSun=photon.sqrMagnitude>1e-40?f.World(Cross(photon,solar)/photon.sqrMagnitude):Vector3d.zero;
     a.torqueSolar=-f.World(solar);a.torqueDrag=-f.World(aero);
     a.panels=0;
     geo.Step(f.pose,f.Inertial(r),f.Inertial(v.obt_velocity),tick);
     gg=3*398600441500000.0/(r.sqrMagnitude*r.magnitude)*Cross(n,cfg.J(n))+geo.Extra(Att.From(f),cfg.toBody,cfg.principal);
     double year=2020+5*(ut-2177452800.0)/157852800.0;
     validField=vleo_field(year,f.latitude*Math.PI/180,f.longitude*Math.PI/180,r.magnitude,field)==0;
     fieldB=validField?f.Body(f.ex*field[0]+f.ey*field[1]+f.ez*field[2]):Vector3d.zero;
     // Fields are polar vectors when transformed between these two right-handed frames.
     fieldB=tam.External(fieldB,f,ut,dt,validField);
     double ec=0,cap=0;
     foreach(PartResource x in p.Resources)if(x.resourceName=="ElectricCharge"){ec+=x.amount;cap+=x.maxAmount;}
     chargeFraction=cap>0?ec/cap:0;
     space.Apply(v,f,this,a,ut);
     busPower=eps.Prepare(ut,dt,ec,cap,walls.core,sunW,sensor.InstrumentLoad());
     if(tick==0)Lab.Log("2U initial instruments");
     stepUT=ut;guide.Predict(ut);
     sensor.Observe(v,f,s,omega,ut,dt,walls,busPower,tick,(forceB+photon+space.lorentz+space.ionLoad)/a.mass,guide.Local);
     tam.Observe(tick,fieldB,sensor.estimate,walls.core,ut,dt,busPower,validField,sensor.time.queue[4]);
     Vector3d targetW=-f.Body(Cross(r,v.obt_velocity)/r.sqrMagnitude);
     limits=0;command=mag=moment=Vector3d.zero;
     wheelW=magW=0;
     while(hk.Count>0&&hk.Peek().delivery<=ut+1e-5)observedH=hk.Dequeue().value;
     Vector3d hBody=servo.Body(store);
     Vector3d feedback=cfg.realistic?observedH:store,sensedH=servo.Body(feedback);
     if(tick%5==0||external) {
       // Realistic hold uses the uploaded prior / delivered PVT and delayed attitude, rate and field.
       Vector3d zd=-n,xd=f.Body((v.obt_velocity-Vector3d.Dot(r.normalized,v.obt_velocity)*r.normalized).normalized);
       Vector3d controlRate=omega;
       if(cfg.realistic){
         Vector3d radial=guide.r.normalized;
         zd=sensor.estimate.Inverse.R(-radial);
         xd=sensor.estimate.Inverse.R((guide.v-Vector3d.Dot(radial,guide.v)*radial).normalized);
         targetW=sensor.estimate.Inverse.R(Cross(guide.r,guide.v)/guide.r.sqrMagnitude);
         controlRate=sensor.measured;
       }
       Vector3d yd=Cross(zd,xd).normalized;
       Vector3d e=.5*new Vector3d(yd.z-zd.y,zd.x-xd.z,xd.y-yd.x);
       const double wn=.55,zeta=.92;
       accelRequest=e*(wn*wn)+(targetW-controlRate)*(2*zeta*wn);
       if(Peak(feedback)/capacity>=.60)unloading=true;
       if(Peak(feedback)/capacity<=.35)unloading=false;
       mtq=Vector3d.zero;
       Vector3d sensed=tam.reading;
       if(!drift&&unloading&&dipole>0&&sensed.sqrMagnitude>1e-12&&tam.OnPhase(tick)){
         mtq=Cross(sensed,-sensedH/250.0)/sensed.sqrMagnitude;
         if(mtq.magnitude>dipole)mtq*=dipole/mtq.magnitude;
       }
       desired=cfg.J(accelRequest)+Cross(controlRate,sensedH)-Cross(mtq,sensed);
       if(!external)servo.Send(tick,dt,-1,0,desired,mtq);
     }
     active=!drift&&busPower;
     if(!busPower)limits|=4;
     if(tick==0)Lab.Log("2U initial actuators");
     servo.Select(tick,dt,tam.OnPhase(tick));
     servo.Begin(active,store,dt,walls.core,eps.terminal>0?eps.terminal:eps.oc);
     if((servo.mask&14)!=0)limits|=1;
     tam.Apply(active?servo.rodRequest:Vector3d.zero,dt);
     moment=tam.mean;
     limits|=sensor.Drive(dt,active,store,servo.mean,moment,fieldB);
     axisTorque=sensor.drive;
     command=servo.Body(axisTorque);
     mag=active?sensor.rod:Cross(moment,fieldB);
     if(active){
       magW=tam.supply;
       wheelW=servo.Power(sensor.motor,store-axisTorque*(dt*.5));
     }
     useW=wheelW+magW;
     eps.Finish(useW);unmetW=eps.unmet;body.polarVolts=eps.polar;
     if((eps.mask&2)!=0){
       limits|=4;wheelW=magW=useW=0;sensor.motor=Vector3d.zero;active=false;
       tam.Apply(Vector3d.zero,dt,true);
       moment=tam.mean;mag=Cross(moment,fieldB);
       servo.Cut();axisTorque=-sensor.friction;
       // Recompute the passive reaction at the actual momentum endpoints.
       for(int j=0;j<3;j++){
         double passive=Math.Min(maxTorque,Math.Max(-maxTorque,sensor.friction[j]));
         double end=Math.Min(capacity,Math.Max(-capacity,store[j]+passive*dt));
         axisTorque[j]=(store[j]-end)/dt;
       }
       sensor.reaction=-axisTorque-sensor.friction;
       if(Peak(sensor.reaction)>1e-14)limits|=8;
       command=servo.Body(axisTorque);
     }
     // Reconcile the net chemical-energy change after EC already drawn by game modules.
     double delta=ec-eps.target;
     if(Math.Abs(delta)>1e-13&&Math.Abs(p.RequestResource("ElectricCharge",delta)-delta)>1e-8)
       throw new InvalidOperationException("2U cell charge mismatch");
     chargeFraction=eps.target/cap;
     // Euler equation for the carrier includes -omega cross H_w; the integrator handles J*omega.
     gyro=-Cross(omega,hBody);
     Vector3d h0=store;
     store-=axisTorque*dt;
     if(hkTick++%5==0&&busPower)hk.Enqueue(new Readout{delivery=ut+dt+readoutDelay+sensor.time.queue[5],value=QuantizedH(store)});
     sensor.Flex(dt,h0,store);
     // Positive wheel energy remains in the rotor. Braking is dissipative.
     double rotorW=(store.sqrMagnitude-h0.sqrMagnitude)*.5*(rpmLimit*Math.PI/30/capacity)/dt;
     residual=tam.Disturbance(permanent,fieldB,servo.Body(servo.current),eps.current,eps.baseLoad+useW,eps.terminal>0?eps.terminal:eps.oc);
     tau=aero+solar+gg+mag+residual+space.torque+command+gyro;
     tau+=flexBody.Reaction(omega,tau,dt);
     walls.Advance(dt,eps.baseLoad+eps.loss+Math.Max(0,wheelW-rotorW-servo.inductiveW)+tam.rodPower+space.plasmaW+tam.eddyHeat+flexBody.heat,body,tick);
     body.hx=store.x;body.hy=store.y;body.hz=store.z;body.loadedH=true;body.unloading=unloading;
     torquePeak=Math.Max(torquePeak,Peak(command));
     if(!(a.drag>=0&&a.dragN.magnitude<1&&tau.magnitude<20&&peak<=1.000001&&omega.magnitude<100))
       throw new InvalidOperationException("Bad 2U force/torque, wheel momentum or body rate");
     p.AddForce((a.dragN+a.srpN+f.World(space.lorentz+space.ionLoad)+a.mass*f.FromI(geo.acc))/1000);
     p.AddTorque(-f.World(tau)/1000);
     a.applied=1;
     a.dragDV+=a.drag/a.mass*dt;
     tick++;
   }
 }
}
