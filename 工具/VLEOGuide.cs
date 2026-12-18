using System;
using System.IO;

namespace VLEOOrbitLab {
 // A support function for the sandbox hold mode, not a project estimator.
 // The prior uses only the uploaded injection elements. No access to Vessel or LabFrame.
 internal sealed class OrbitGuide {
   const double mu=398600435436096.0,earth=6378137,rad=Math.PI/180;
   internal Vector3d r,v;
   internal double time,age=-1;
   internal int source;
   double fixUT=-1;
   static double P(string key,double fallback,double a,double b){return Lab.Number(Lab.Arg("-vleo"+key),fallback,a,b);}
   internal string upload="";
   internal OrbitGuide(){Reset();}
   internal void Restore(string packet){
     if(String.IsNullOrEmpty(packet))return;
     var data=Array.ConvertAll(packet.Split(','),x=>double.Parse(x,Lab.CI));
     if(data.Length!=7||!EarthPose.Covers(data[0]))throw new InvalidDataException("Invalid saved orbit prior");
     upload=packet;Reset();
   }
   internal void Reset(){
     if(upload!=""){
       var data=Array.ConvertAll(upload.Split(','),x=>double.Parse(x,Lab.CI));
       time=data[0];r=new Vector3d(data[1],data[2],data[3]);v=new Vector3d(data[4],data[5],data[6]);
       if(!(r.magnitude>6.4e6&&r.magnitude<6.9e6&&v.magnitude>7e3&&v.magnitude<8.5e3))throw new InvalidDataException("Saved injection outside supported range");
       source=0;fixUT=age=-1;return;
     }
     time=P("ut",2315044800,60,2350000000);
     double h=P("demo",225,150,300),far=P("apo",h,h,300);
     double a=6371000+(h+far)*500,e=(far-h)*500/a;
     double inc=rad*P("inc",90,0,180),node=rad*(P("lan",48.777261,0,360)-99.950408751145);
     double mean=rad*P("phase",33.5,0,360),u=mean;
     for(int k=0;k<6;k++)u=mean+e*Math.Sin(u);
     Vector3d X=new Vector3d(Math.Cos(node),Math.Sin(node),0);
     Vector3d Y=new Vector3d(-Math.Sin(node)*Math.Cos(inc),Math.Cos(node)*Math.Cos(inc),Math.Sin(inc));
     double b=Math.Sqrt(1-e*e),cs=Math.Cos(u),sn=Math.Sin(u);
     r=a*((cs-e)*X+b*sn*Y);
     v=(Math.Sqrt(mu/a)/(1-e*cs))*(-sn*X+b*cs*Y);
     source=0;fixUT=age=-1;
     upload=String.Join(",",Array.ConvertAll(new double[]{time,r.x,r.y,r.z,v.x,v.y,v.z},x=>x.ToString("R",Lab.CI)));
   }
   static Vector3d Acc(Vector3d p){
     double q=p.sqrMagnitude,m=-mu/(q*Math.Sqrt(q)),s=1.5*.00108262668*earth*earth/q;
     return m*((1+s*(1-5*p.z*p.z/q))*p+new Vector3d(0,0,2*s*p.z));
   }
   internal void Predict(double ut){
     if(ut+1e-5<time)Reset();
     if(ut<time-1e-5||ut-time>8501)throw new InvalidDataException("Orbit guide epoch");
     while(ut-time>1e-6){
       double h=Math.Min(1,ut-time);
       v+=.5*h*Acc(r);r+=h*v;v+=.5*h*Acc(r);
       time+=h;
     }
     age=fixUT<0?-1:ut-fixUT;
     source=fixUT<0?0:age<12?1:2;
   }
   internal void Fix(double stamp,Vector3d e,Vector3d speed,double now){
     if(!(stamp<=now+1e-5 && stamp>now-11 && e.magnitude>6.35e6 && e.magnitude<7.2e6 &&
           speed.magnitude>6000 && speed.magnitude<9500 && EarthPose.Covers(stamp)))
        throw new InvalidDataException("Invalid navigation observation");
     if(stamp<=fixUT)return;
     EarthPose p=EarthPose.At(stamp);r=p.I(e);v=p.I(speed)+Vector3d.Cross(p.w,r);
     time=fixUT=stamp;Predict(now);
   }
   internal Att Local {
     get{
       Vector3d z=-r.normalized,y=-Vector3d.Cross(r,v).normalized;
       return Att.FromColumns(Vector3d.Cross(y,z),y,z);
     }
   }
 }
}
