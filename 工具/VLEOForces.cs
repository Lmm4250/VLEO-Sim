using System;
using System.IO;
using System.Runtime.InteropServices;
using System.Collections.Generic;
using UnityEngine;

namespace VLEOOrbitLab {
 internal sealed class Weather {
   // The GFZ file is used only to drive the synthetic environment, not for onboard estimation.
   private static Dictionary<int,double[]> table;
   private static readonly DateTime Epoch=new DateTime(1951,1,1);
   int slot=int.MinValue;
   internal int doy,status,interps;
   internal double average,previous,ap;
   internal bool available;
   internal double[] history=new double[7];
   [DllImport("VLEOAtmosphere_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern double vleo_density(int doy,double sec,double km,double lat,double lon,
             double lst,double fmean,double fprev,double ap,[In] double[] hist,int usehist,int eff,out double temp);
   internal void Load(){
     if(table!=null)return;
     string path=Path.Combine(Lab.Root,"GameData","VLEOOrbitLab","PluginData","spaceweather.csv");
     var tmp=new Dictionary<int,double[]>();
     foreach(string line in File.ReadAllLines(path)){
       if(line.StartsWith("day_") || line.Length<5)continue;
       string[] row=line.Split(',');
       double[] vals=new double[13];
       for(int i=0;i<vals.Length;i++)vals[i]=double.Parse(row[1+i],Lab.CI);
       tmp.Add(int.Parse(row[0],Lab.CI),vals);
     }
     table=tmp;
     Lab.Log("GFZ space weather days="+table.Count);
   }
   private double GetAp(int s){int day=(int)Math.Floor(s/8.0);return table[day][3+s-day*8];}
   internal void Select(double ut){
     int day=(int)Math.Floor(ut/86400.0);
     int s=(int)Math.Floor(ut/10800);
     if(s!=slot){
       slot=s;doy=Epoch.AddDays(day).DayOfYear;
       available=table!=null && table.ContainsKey(day)&&table.ContainsKey(day-1)&&table.ContainsKey(day-2)&&table.ContainsKey(day-3);
       if(available){
         double[] data=table[day];
         previous=data[0]; average=data[1]; ap=data[2]; interps=(int)data[11];status=(int)data[12];
         history[0]=ap;
         for(int i=0;i<4;i++)history[i+1]=GetAp(s-i);
         history[5]=0;history[6]=0;
         for(int i=0;i<8;i++){history[5]+=GetAp(s-4-i)/8;history[6]+=GetAp(s-12-i)/8;}
       }else{
         average=150;previous=150;ap=4;interps=-1;status=-1;
         for(int i=0;i<history.Length;i++)history[i]=4;
         Lab.Log("No historical indices for day="+day+"; FALLBACK F107=150 Ap=4");
       }
     }
   }
   internal double Density(double ut,double km,double lat,double lon,out double T){
     Select(ut);
     double sec=ut%86400.0, lst=(sec/3600+lon/15+48)%24;
     return vleo_density(doy,sec,km,lat,lon,lst,average,previous,ap,history,available?1:0,1,out T);
   }
 }
 internal struct LabFrame {
   Vector3d rawX,rawY,rawZ;
   internal EarthPose pose;
   internal Vector3d surfaceVelocity;
   public Vector3d ex,ey,ez,r,axis,side,back;public double ct,st,geodetic,hell,longitude,latitude,h;
   internal Vector3d Fixed(Vector3d vec) {
     return new Vector3d(Vector3d.Dot(ex,vec),Vector3d.Dot(ey,vec),Vector3d.Dot(ez,vec));
   }
   internal Vector3d Inertial(Vector3d vec) {
     Vector3d v=new Vector3d(Vector3d.Dot(rawX,vec),Vector3d.Dot(rawY,vec),Vector3d.Dot(rawZ,vec)); return new Vector3d(ct*v.x-st*v.y,st*v.x+ct*v.y,v.z);
   }
   internal Vector3d FromI(Vector3d v){
     return (ct*v.x+st*v.y)*rawX+(-st*v.x+ct*v.y)*rawY+v.z*rawZ;
   }
   internal Vector3d AxialBody(Vector3d w){
     return new Vector3d(-Vector3d.Dot(w,side),-Vector3d.Dot(w,axis),-Vector3d.Dot(w,back));
   }
   internal Vector3d AxialWorld(Vector3d w){return -w.x*side-w.y*axis-w.z*back;}
   internal Vector3d Body(Vector3d x){
     return new Vector3d(Vector3d.Dot(x,side),-Vector3d.Dot(x,back),Vector3d.Dot(x,axis));
   }
   internal Vector3d World(Vector3d b){return b.x*side-b.y*back+b.z*axis;}
   internal static double Unit(double v){return Math.Min(1.0,Math.Max(-1.0,v));}
   internal void Update(Vessel vessel,double ut) {
     var b=vessel.mainBody;
     Vector3d centre=b.position;
     ex=(b.GetWorldSurfacePosition(0,0,0)-centre).normalized;
     ey=(b.GetWorldSurfacePosition(0,90,0)-centre).normalized;
     ez=(b.GetWorldSurfacePosition(90,0,0)-centre).normalized;
     // Right-handed: east longitude is positive; z is north. No claim of ICRF alignment.
     double theta=2*Math.PI*((ut%b.rotationPeriod)/b.rotationPeriod);
     ct=Math.Cos(theta);st=Math.Sin(theta);
     r=vessel.CoMD-centre; h=r.magnitude-b.Radius;
     rawX=ex;rawY=ey;rawZ=ez;
     surfaceVelocity=vessel.srf_velocity;
     pose=new EarthPose();
     if((Lab.Cube||vessel.rootPart.partInfo.name=="VLEO2U")&&!Lab.Flag("-vleopulse")&&EarthPose.Covers(ut)&&Lab.NBody){
       pose=EarthPose.At(ut);
       ex=FromI(pose.cx);ey=FromI(pose.cy);ez=FromI(pose.cz);
       surfaceVelocity=vessel.obt_velocity-FromI(Vector3d.Cross(pose.w,Inertial(r)));
     }
     Vector3d f=Fixed(r);
     longitude=Math.Atan2(f.y,f.x)*180/Math.PI;
     latitude=Math.Asin(Unit(f.z/r.magnitude))*180/Math.PI;
     // Bowring conversion of the centre-relative vector to ellipsoid coordinates for MSIS.
     const double a=6378137.0,flattening=1.0/298.257223563;
     const double minor=a*(1-flattening), e2=flattening*(2-flattening);
     double p=Math.Sqrt(f.x*f.x+f.y*f.y);
     double q=Math.Atan2(a*f.z,minor*p);
     double sq=Math.Sin(q),cq=Math.Cos(q);
     double phi=Math.Atan2(f.z+minor*e2/(1-e2)*sq*sq*sq,p-a*e2*cq*cq*cq);
     double sn=Math.Sin(phi),cs=Math.Cos(phi);
     hell=p*cs+f.z*sn-a*Math.Sqrt(1-e2*sn*sn);
     geodetic=phi*180/Math.PI;
     axis=vessel.ReferenceTransform.up;side=vessel.ReferenceTransform.right;back=-vessel.ReferenceTransform.forward;
   }
 }
 internal sealed class Forces {
   internal Weather sw=new Weather();
   internal bool requested,failed;
   internal double rho,temperature,drag,srp,illumination,area,solarArea,relSpeed,mass,dragDV;
   internal Vector3d dragN,srpN;
   internal Vector3d torqueDrag,torqueSolar,cpDrag,cpSun;
   internal readonly bool detailed=!Lab.Flag("-vleobaseline");
   internal readonly double wingArea=Lab.Number(Lab.Arg("-vleowing"),Lab.RO?.94:.54,0,5);
   internal int applied,panels;
   internal double cd=Lab.Number(Lab.Arg("-vleocd"),2.2,0,5);
   internal double cr=Lab.Number(Lab.Arg("-vleocr"),1.3,0,2);
   internal double areaOverride=Lab.Number(Lab.Arg("-vleoarea"),0,0,100);
   internal bool useDrag=!Lab.Flag("-vleonodrag"), useLight=!Lab.Flag("-vleonosrp");
   // The extra force is deliberately restricted to the named demo probe, in normal physics time.
   internal void Init(){
     requested=Lab.NBody&&!Lab.Decay;
     if(requested)sw.Load();
   }
   static double VisibleDisk(double d,double rs,double re) {
     if(d>=rs+re)return 1;
     if(re>=d+rs)return 0;
     if(rs>=d+re)return 1-(re*re)/(rs*rs);
     double p=Math.Acos(LabFrame.Unit((d*d+rs*rs-re*re)/(2*d*rs)));
     double q=Math.Acos(LabFrame.Unit((d*d+re*re-rs*rs)/(2*d*re)));
     double overlap=p*rs*rs+q*re*re-.5*Math.Sqrt(Math.Max(0,(-d+rs+re)*(d+rs-re)*(d-rs+re)*(d+rs+re)));
     return Math.Max(0,Math.Min(1,1-overlap/(Math.PI*rs*rs)));
   }
   static double Bus(Vector3d axis,Vector3d dir){
     double c=Math.Abs(LabFrame.Unit(Vector3d.Dot(axis,dir)));
     // Equivalent cylinder and two thin flat wings. Parameters are demo assumptions, not measured.
     return Math.PI*0.625*0.625*c+1.25*1.022*Math.Sqrt(Math.Max(0,1-c*c));
   }
   // Coaxial bus & imager. Avoid counting the end plate twice. The disjoint side
   // strips and the projected end cap contribute to the centre of pressure.
   static double Stack(Vector3d axis,Vector3d origin,Vector3d dir,out Vector3d moment){
     double c=LabFrame.Unit(Vector3d.Dot(axis,dir)),s=Math.Sqrt(Math.Max(0,1-c*c));
     double bus=1.25*1.022*s, imager=1.14*1.647*s,cap=Math.PI*0.625*0.625*Math.Abs(c);
     double a=bus+imager+cap;
     moment=origin*a+axis*(-.189*bus+1.145*imager+(c>0?1.97:-.70)*cap);
     return a;
   }
   internal void Step(Vessel v,LabFrame f,double ut,Small cube){
     dragN=Vector3d.zero;srpN=Vector3d.zero;drag=srp=rho=temperature=0;applied=0;
     mass=1000.0*v.GetTotalMass(); relSpeed=v.srf_velocity.magnitude;
     Vector3d toSun=Planetarium.fetch.Sun.position-v.CoMD;
     Vector3d sunlight=toSun.normalized,relative=v.srf_velocity.normalized;
     double sunRadius=Math.Asin(LabFrame.Unit(Planetarium.fetch.Sun.Radius/toSun.magnitude));
     double limb=f.pose.active?EarthLimb.Radius(f.r,sunlight,f.ez):v.mainBody.Radius;
     double earthRadius=Math.Asin(LabFrame.Unit(limb/f.r.magnitude));
     illumination=VisibleDisk(Math.Acos(LabFrame.Unit(Vector3d.Dot(-f.r.normalized,sunlight))),sunRadius,earthRadius);
     if(v.rootPart.partInfo.name=="VLEO2U"){
       if(cube!=null&&requested&&!failed&&v.vesselName=="VLEO-01"&&v.parts.Count==1&&
          f.pose.active&&Lab.Earth(v.mainBody)&&!v.packed&&v.loaded&&TimeWarp.CurrentRateIndex==0&&!FlightDriver.Pause&&
          f.h>=v.mainBody.atmosphereDepth && f.hell>=120000 && f.hell<=1000000 && relSpeed>1 && mass>1){
         sw.Select(ut);
         cube.Step(v,f,ut,this,toSun);
       }
       return;
     }
     area=Bus(f.axis,relative);solarArea=Bus(f.axis,sunlight);panels=0;
     cpDrag=cpSun=torqueDrag=torqueSolar=Vector3d.zero;
     bool grouped=detailed && v.vesselName=="VLEO-01" && v.rootPart!=null && v.parts.Count==8;
     Vector3d origin=grouped?(Vector3d)v.rootPart.transform.position-v.CoMD:Vector3d.zero;
     if(grouped && origin.magnitude<4){
       area=Stack(f.axis,origin,relative,out cpDrag);
       solarArea=Stack(f.axis,origin,sunlight,out cpSun);
     }else grouped=false;
     foreach(Part p in v.parts) {
       if(p.partInfo==null||p.partInfo.name!="solarPanels4")continue;
       var panel=p.FindModuleImplementing<ModuleDeployableSolarPanel>();
       if(panel==null||panel.deployState!=ModuleDeployablePart.DeployState.EXTENDED||panel.trackingDotTransform==null)continue;
       Vector3d normal=panel.trackingDotTransform.forward;
       double a=(grouped?wingArea:1.5)*Math.Abs(Vector3d.Dot(normal,relative));
       double q=(grouped?wingArea:1.5)*Math.Abs(Vector3d.Dot(normal,sunlight));
       if(grouped){
         Vector3d anchor=(Vector3d)p.transform.position-v.CoMD;
         Vector3d centre=anchor+f.side*(Vector3d.Dot(anchor-origin,f.side)>=0?1.0:-1.0)*(Lab.RO?1.25:1.0);
         if(centre.magnitude<4){cpDrag+=centre*a;cpSun+=centre*q;}
       }
       area+=a;solarArea+=q;panels++;
     }
     cpDrag/=Math.Max(area,1e-8);cpSun/=Math.Max(solarArea,1e-8);
     if(areaOverride>0){area=areaOverride;cpDrag=Vector3d.zero;}
     if(!requested||failed||v.vesselName!="VLEO-01"||!Lab.Earth(v.mainBody)||v.packed||!v.loaded||
        TimeWarp.CurrentRateIndex!=0||FlightDriver.Pause||v.rootPart==null||v.rootPart.rb==null||
        f.h<v.mainBody.atmosphereDepth || f.hell<120000 || f.hell>1000000 || relSpeed<1 || mass<1)return;
     rho=sw.Density(ut,f.hell/1000,f.geodetic,f.longitude,out temperature);
     if(!(rho>0&&rho<1e-5&&temperature>0&&temperature<10000)){
       failed=true;Lab.Log("No force: invalid model state rho="+rho+" T="+temperature);return;
     }
     drag=useDrag?0.5*cd*area*rho*relSpeed*relSpeed:0;
     double ratio=149597870700.0/toSun.magnitude;
     srp=useLight?1361.0/299792458.0*cr*solarArea*ratio*ratio*illumination:0;
     dragN=-relative*drag; srpN=-sunlight*srp;
     Vector3d force=dragN+srpN;
     if(!(force.magnitude>=0&&force.magnitude<10000)){failed=true;Lab.Log("No force: invalid magnitude");return;}
     // KSP force is in kN. Distribute the translation by rigidbody mass, then
     // add the net external couple through KSP's torque API in kN m.
     double total=0;
     foreach(Part p in v.parts)if(p.rb!=null && p.rb.mass>0 && p.RigidBodyPart==p)total+=p.rb.mass;
     if(!(total>0))return;
     foreach(Part p in v.parts)if(p.rb!=null && p.rb.mass>0 && p.RigidBodyPart==p)p.AddForce(force*(p.rb.mass/total/1000.0));
     torqueDrag=Vector3d.Cross(cpDrag,dragN);
     torqueSolar=Vector3d.Cross(cpSun,srpN);
     if(grouped)v.rootPart.AddTorque((torqueDrag+torqueSolar)/1000.0);
     applied=1;
     dragDV+=drag/mass*Time.fixedDeltaTime;
   }
 }
}
