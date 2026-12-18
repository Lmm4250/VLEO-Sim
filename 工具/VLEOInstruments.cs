using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Collections.Generic;
namespace VLEOOrbitLab {
 // Active right-hand rotations. Scalar first; measured star q maps body B to local inertial I.
 internal struct Att {
   internal double w,x,y,z;
   internal Att(double a,double b,double c,double d){w=a;x=b;y=c;z=d;}
   internal static Att Id {get{return new Att(1,0,0,0);}}
   internal Att Inverse {get{return new Att(w,-x,-y,-z);}}
   internal Att Unit {
     get{
       double r=Math.Sqrt(w*w+x*x+y*y+z*z);
       if(!(r>1e-12))throw new InvalidOperationException("Bad attitude");
       return new Att(w/r,x/r,y/r,z/r);
     }
   }
   public static Att operator *(Att a,Att b){
     return new Att(a.w*b.w-a.x*b.x-a.y*b.y-a.z*b.z,
        a.w*b.x+a.x*b.w+a.y*b.z-a.z*b.y,a.w*b.y+a.y*b.w+a.z*b.x-a.x*b.z,
        a.w*b.z+a.z*b.w+a.x*b.y-a.y*b.x);
   }
   internal Vector3d R(Vector3d v){
     Vector3d u=new Vector3d(x,y,z),c=2*Vector3d.Cross(u,v);
     return v+w*c+Vector3d.Cross(u,c);
   }
   internal static Att Turn(Vector3d v){
     double a=v.magnitude,b=a>1e-10?Math.Sin(.5*a)/a:.5;
     return new Att(Math.Cos(.5*a),b*v.x,b*v.y,b*v.z);
   }
   internal static Att From(LabFrame f){
     Vector3d a=f.Inertial(f.side),b=f.Inertial(-f.back),c=f.Inertial(f.axis);
     return FromColumns(a,b,c);
   }
   internal static Att FromColumns(Vector3d a,Vector3d b,Vector3d c){
     double t=a.x+b.y+c.z,l;
     Att q;
     if(t>0){
       l=2*Math.Sqrt(1+t);q=new Att(l/4,(b.z-c.y)/l,(c.x-a.z)/l,(a.y-b.x)/l);
     }else if(a.x>b.y&&a.x>c.z){
       l=2*Math.Sqrt(1+a.x-b.y-c.z);q=new Att((b.z-c.y)/l,l/4,(b.x+a.y)/l,(c.x+a.z)/l);
     }else if(b.y>c.z){
       l=2*Math.Sqrt(1+b.y-a.x-c.z);q=new Att((c.x-a.z)/l,(b.x+a.y)/l,l/4,(c.y+b.z)/l);
     }else{
       l=2*Math.Sqrt(1+c.z-a.x-b.y);q=new Att((a.y-b.x)/l,(c.x+a.z)/l,(c.y+b.z)/l,l/4);
     }
     return q.Unit;
   }
   internal Vector3d AxisAngle(){
     double s=Math.Sqrt(x*x+y*y+z*z);
     return new Vector3d(x,y,z)*(w<0?-1:1)*(s<1e-14?2:2*Math.Atan2(s,Math.Abs(w))/s);
   }
 }
 internal sealed class Instruments {
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_setup(int seed,[In] double[] p,int n);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_axes([In] double[] axes);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_imu(double dt,double temp,[In] double[] w,[Out] double[] o);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_star([In] double[] input,[Out] double[] angles);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_limited_motor(double dt,int active,[In] double[] h,[In] double[] u,[In] double[] m,[In] double[] field,[Out] double[] output,int count);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_windows(double star_ms);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_star_window([Out]double[] output);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_flex(double dt,[In] double[] h0,[In] double[] h1,[Out] double[] output);
   readonly double[] wIn=new double[3],imu=new double[6],sky=new double[13],drv=new double[18],fig=new double[12],starFig=new double[6];
   readonly double[] hIn=new double[3],demand=new double[3],mIn=new double[3],bIn=new double[3];
   readonly double starWait,starStep,gyroWait,starMax,limSun,limEarth,limMoon;
   internal readonly Structure structure;
   internal readonly Timing12 time;
   internal readonly Gyro12 gyro12;
   readonly StarTracker tracker;
   readonly bool gps=Lab.Flag("-vleogps");
   internal int starCount,starMatched;
   internal StarFrame lastFrame;
   internal double starResidual=-1;
   readonly Att gyroMount,starMount;
   readonly Starlight skyMotion;
   readonly Vector3d bore;
   internal Vector3d stellarBeta,aberration;
   readonly double[] cross;
   readonly Noise stars;
   readonly CelestialBody moon;
   internal readonly double[] angles=new double[3];
   internal Vector3d reading,bias,measured,drive,friction,motor,spin,rod,flex,flexRate,exposure,rms,estError;
   internal Vector3d reaction,starExposure,starRms,flexAtSample;
   internal Att starReference=Att.Id;
   Vector3d starOmega;
   readonly PayloadCycles cycles;
   internal double cameraW,starW,gpsW;
   internal Att estimate=Att.Id,star=Att.Id,control=Att.Id;
   internal int valid,reason;
   internal double age=-1;
   internal bool sampled;
   double nextStar=-1,lastReceived=-1,lastUt=-1,applyAt=-1;
   Att innovation=Att.Id;
   struct Sample {internal double at;internal Vector3d value;}
   readonly Queue<Sample> delayed=new Queue<Sample>();
   internal Instruments(Settings g,Small sat){
     cycles=new PayloadCycles(g,Lab.Flag("-vleogps"));
     gyroMount=Att.Turn(g.V("gyro_mount_urad",-200000,200000)*1e-6);
     cross=g.Set("gyro_cross_ppm",6,-100000,100000);
     starMount=Att.Turn(g.V("star_mount_urad",-200000,200000)*1e-6);
     bore=starMount.R(g.V("star_axis_B",-1,1).normalized);
     if(!(bore.sqrMagnitude>.999999))throw new InvalidDataException("star_axis_B must be nonzero");
     if(g.Get("star_aberration",0,1)==1)skyMotion=new Starlight(Path.Combine(Lab.Root,"..","数据","天体星历","sun_moon.csv"));
     starWait=g.Get("star_delay_s",0,5);
     starStep=g.Get("star_period_s",.04,60);
     if(starStep<=starWait)throw new InvalidDataException("star_period_s must exceed latency");
     gyroWait=g.Get("gyro_delay_s",0,.5);
     limSun=g.Get("star_sun_deg",0,90);limEarth=g.Get("star_earth_limb_deg",0,80);limMoon=g.Get("star_moon_limb_deg",0,80);
     starMax=g.Get("star_max_deg_s",0,100)*Math.PI/180;
     stars=new Noise(g.seed,4);
     double[] p={sat.maxTorque,sat.capacity,g.Get("rpm_at_capacity",1,18000),g.On("wheel_friction")?1:0,
        g.Get("coulomb_uNm",1e-6,500),g.Get("stiction_extra_uNm",0,500),g.Get("viscous_Nms",0,.01),
        g.Get("stribeck_rad_s",.001,500),g.Get("bristle_Nm_rad",1e-12,.5),g.Get("bristle_damping_Nms",0,.01),
        g.On("imbalance")?1:0,g.Get("static_kg_m",0,.001),g.Get("dynamic_kg_m2",0,.0001),
        g.Get("wheel_radial_Hz",1,950),g.Get("wheel_rock_Hz",1,950),g.Get("wheel_damping",.001,.99),
        g.Get("mount_Hz",1,950),g.Get("mount_damping",.001,.99),g.Get("mount_J_kg_m2",1e-8,1),g.Get("mount_arm_m",0,.2),
        g.Get("camera_exposure_ms",.01,20),g.Get("gyro_white_urad_sqrt_s",0,10000),g.Get("gyro_bias_urad_s",0,10000),
        g.Get("gyro_bias_tau_s",.01,1e6),g.Get("gyro_temp_urad_s_K",0,500),g.Get("gyro_quant_urad",.0001,10000),
        g.Get("gyro_scale_ppm",-1e4,1e4),g.Get("gyro_fullscale_deg_s",.01,1000),starStep,limSun,limEarth,limMoon,
        bore.x,bore.y,bore.z,.8};
     int ok=vleo42_setup(g.seed,p,p.Length);
     if(ok!=0)throw new InvalidOperationException("NASA 42 setup "+ok);
     double exposureMs=g.Get("star_exposure_ms",.01,20);
     if(starWait<.0005*exposureMs||vleo42_windows(exposureMs)!=0)throw new InvalidDataException("Star exposure and latency inconsistent");
     double[] axes=new double[9];
     for(int i=0;i<3;i++)Put(axes,i*3,g.V("wheel_"+"xyz"[i]+"_axis_B",-1,1).normalized);
     if(vleo42_axes(axes)!=0)throw new InvalidOperationException("Wheel axes for jitter");
     structure=new Structure(g);time=new Timing12(g);gyro12=new Gyro12(g);
     tracker=new StarTracker(Path.GetFullPath(Path.Combine(Lab.Root,"..")),g.input,g.seed,Desk.FileFor("camera.ini"));
     foreach(CelestialBody b in FlightGlobals.Bodies)
       if(b!=null&&b.referenceBody==FlightGlobals.GetHomeBody()&&Math.Abs(b.Radius-1737400)<10000)moon=b;
     if(moon==null)throw new InvalidOperationException("RSS Moon unavailable");
     Lab.Log("NASA 42 df4fbdf5b | gyro, star exclusions, wheels, rods; seed="+g.seed+" feedback="+g.realistic+" Moon="+moon.bodyName);
   }
   static void Put(double[] d,int j,Vector3d v){d[j]=v.x;d[j+1]=v.y;d[j+2]=v.z;}
   static Vector3d Take(double[] d,int j){return new Vector3d(d[j],d[j+1],d[j+2]);}
   static double[] V(Vector3d v){return new double[]{v.x,v.y,v.z};}
   internal void Resync(){nextStar=-1;cycles.Reset();time.Reset();applyAt=-1;}
   internal double InstrumentLoad(){
     cycles.Next(out cameraW,out starW,out gpsW);
     return cameraW+starW+gpsW;
   }
   internal void Observe(Vessel v,LabFrame f,Vector3d sun,Vector3d omega,double ut,double dt,Surfaces t,bool powered,int tick,Vector3d specificForce,Att acquired){
     structure.Thermal(t.t,t.core,dt);
     t.bend=structure.camera;
     Vector3d liveBore=structure.SetBore(bore);
     Vector3d rate=structure.Gyro(omega);
     flexAtSample=flex;
     var m=gyro12.Sample(dt,omega,rate,structure.Gyro(Vector3d.zero),specificForce,gyroMount);
     Put(wIn,0,m+1e-6*new Vector3d(cross[0]*m.y+cross[1]*m.z,cross[2]*m.x+cross[3]*m.z,cross[4]*m.x+cross[5]*m.y));
     if(vleo42_imu(dt,t.core,wIn,imu)!=0)throw new InvalidOperationException("42 gyro");
     reading=Take(imu,0);bias=Take(imu,3);
     Att reference=Att.From(f);
     if(skyMotion!=null){
       stellarBeta=skyMotion.Beta(ut,f.Inertial(v.obt_velocity));
       aberration=Starlight.Bias(liveBore,reference.Inverse.R(stellarBeta));
     }
     bool init=lastUt<0||Math.Abs(ut-lastUt-dt)>1e-4;
     if(init){
       // Coarse acquisition reset on discontinuity only. All subsequent updates use gyro and delayed stars.
       estimate=acquired*Att.Turn(stars.V()*3e-4);delayed.Clear();measured=Vector3d.zero;
       applyAt=-1;nextStar=-1;lastReceived=-1;
     }
     sampled=nextStar<0||ut+1e-4>=nextStar;
     time.Tick(dt,t.core,sampled&&powered,tick%5==0&&powered,powered,gps);
     if(powered)delayed.Enqueue(new Sample{at=ut+gyroWait+time.queue[0],value=reading});
     while(delayed.Count>0&&delayed.Peek().at<=ut+1e-5)measured=delayed.Dequeue().value;
     if(!init)estimate=(estimate*Att.Turn(measured*dt)).Unit;
     lastUt=ut;
     if(applyAt>=0&&ut+1e-5>=applyAt){
       if(powered){estimate=(innovation*estimate).Unit;lastReceived=ut;}
       applyAt=-1;
     }
     if(sampled){
       nextStar=ut+starStep;
       Vector3d mv=moon.position-v.CoMD;
       Put(sky,0,sun);Put(sky,3,-f.Body(f.r.normalized));Put(sky,6,f.Body(mv.normalized));
       sky[9]=f.r.magnitude;sky[10]=EarthLimb.Radius(f.r,f.World(liveBore),f.ez);sky[11]=mv.magnitude;sky[12]=moon.Radius;
       int gate=vleo42_star(sky,angles);
       if(gate<0)throw new InvalidOperationException("42 tracker model geometry");
       reason=(angles[0]<limSun?1:0)|(angles[1]<limEarth?2:0)|(angles[2]<limMoon?4:0)|
          (rate.magnitude>starMax?8:0)|(!powered?16:0);
       if(gate==0&&reason==0)reason=32;
       valid=(gate==1&&reason==0)?1:0;
       star=Att.Id;
       starReference=reference;starOmega=omega;
       lastFrame=null;starCount=starMatched=0;starResidual=-1;
       if(valid!=0){
         // The optical midpoint is this epoch. Complete its short exposure after
         // the current actuator step; it cannot feed back before its delivery.
         if(starWait+time.queue[1]>starStep)throw new InvalidOperationException("Star transport exceeds period");
         applyAt=ut+starWait+time.queue[1];
       }
     }
     age=lastReceived<0?-1:ut-lastReceived;
     control=(estimate.Inverse*reference).Unit;
     estError=(reference.Inverse*estimate).AxisAngle();
   }
   internal int Drive(double dt,bool on,Vector3d h,Vector3d u,Vector3d m,Vector3d field){
     Put(hIn,0,h);Put(demand,0,u);Put(mIn,0,m);Put(bIn,0,field);
     int status=vleo42_limited_motor(dt,on?1:0,hIn,demand,mIn,bIn,drv,drv.Length);
     if(status<0)throw new InvalidOperationException("42 wheel model");
     drive=Take(drv,0);friction=Take(drv,3);motor=Take(drv,6);spin=Take(drv,9);rod=Take(drv,12);
     reaction=Take(drv,15);
     return status;
   }
   internal void Flex(double dt,Vector3d h0,Vector3d h1){
     Put(hIn,0,h0);Put(demand,0,h1);
     if(vleo42_flex(dt,hIn,demand,fig)!=0)throw new InvalidOperationException("42 vibration model");
     flex=Take(fig,0);flexRate=Take(fig,3);exposure=Take(fig,6);rms=Take(fig,9);
     if(vleo42_star_window(starFig)!=0)throw new InvalidOperationException("42 star exposure");
     starExposure=Take(starFig,0);starRms=Take(starFig,3);
     structure.Read();
     if(sampled&&valid!=0){
       double[] q={starReference.w,starReference.x,starReference.y,starReference.z};
       StarFrame z=tracker.Observe(lastUt,q,V(starOmega),V(structure.star+starExposure),V(starRms),V(stellarBeta),null);
       lastFrame=z;starCount=z.Count;starMatched=z.Matched;starResidual=z.ResidualPx;
       if(!z.Valid){valid=0;reason|=64;applyAt=-1;star=Att.Id;}
       else{
         star=new Att(z.Q[0],z.Q[1],z.Q[2],z.Q[3]).Unit;
         innovation=(star*estimate.Inverse).Unit;
       }
     }
   }
 }
}
