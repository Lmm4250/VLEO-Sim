using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
namespace VLEOOrbitLab {
 // Relative rotations map each nominal instrument support into B. The two
 // modal responses are internal coordinates. Never apply them as rigid loads.
 internal sealed class Structure {
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_structure([In]double[] p,int n);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_structure_state([Out]double[] y,int n);
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_star_bore([In]double[] axis);
   readonly double[] state=new double[10],bore=new double[3],support=new double[7];
   readonly bool thermal;
   readonly double tau,slope,twist,cte,camL,gnssL;
   readonly Vector3d gain,starAxis;
   static readonly Vector3d Z=new Vector3d(0,0,1);
   bool ready;
   Att gyroPose=Att.Id;
   Vector3d gyroTilt,gyroRate,gnssTilt,gnssShift,gnssDrift,cameraShift;
   internal Vector3d camera,star,starInstant;
   internal Structure(Settings g){
     thermal=g.On("thermal")&&g.On("thermoelastic");
     tau=g.Get("mount_gradient_tau_s",.001,10000);
     slope=g.Get("thermal_tilt_urad_K",-100,100)*1e-6;
     twist=g.Get("support_twist_urad_K",-100,100)*1e-6;
     gain=g.V("mount_thermal_gain",-5,5);
     cte=g.Get("support_cte_ppm_K",-100,200)*1e-6;
     camL=g.Get("camera_support_m",0,.25);
     gnssL=g.Get("gnss_support_m",0,.25);
     starAxis=Att.Turn(g.V("star_mount_urad",-200000,200000)*1e-6).R(g.V("star_axis_B",-1,1).normalized);
     var h2=g.Set("wheel_order2_ratio",2,0,2);
     var h3=g.Set("wheel_order3_ratio",2,0,2);
     var phase=g.Set("wheel_harmonic_phase_deg",2,-360,360);
     var primary=g.Set("mount_sensor_gain",2,-5,5);
     var secondary=g.V("panel_mode_sensor_gain",-5,5);
     var axis=g.V("panel_mode_axis_B",-1,1);
     if(axis.magnitude<1e-6)throw new InvalidDataException("Invalid secondary mode direction");
     double[] p={h2[0],h2[1],h3[0],h3[1],phase[0]*Math.PI/180,phase[1]*Math.PI/180,
       g.Get("panel_mode_Hz",1,950),g.Get("panel_mode_damping",.001,.99),
       g.Get("panel_mode_J_kg_m2",1e-8,1),axis.x,axis.y,axis.z,
       primary[0],primary[1],secondary.x,secondary.y,secondary.z};
     if(vleo42_structure(p,p.Length)!=0)throw new InvalidOperationException("42 flexible structure setup");
   }
   // A normal support follows the temperature of the faces nearest its tip.
   double Tip(Vector3d n){
     return (Math.Abs(n.x)*support[n.x>0?0:3]+Math.Abs(n.y)*support[n.y>0?1:4]+
             Math.Abs(n.z)*support[n.z>0?2:5])/(Math.Abs(n.x)+Math.Abs(n.y)+Math.Abs(n.z));
   }
   Vector3d Tilt(Vector3d g,Vector3d normal){
     return slope*Vector3d.Cross(g,normal)+twist*(Tip(normal)-support[6])*normal;
   }
   Vector3d Shift(Vector3d n,Vector3d rotation,double span){
     // Linear axial strain plus lateral tip displacement for constant curvature.
     double mean=.5*(Tip(n)+support[6]);
     return span*(cte*(mean-293.15)*n+.5*Vector3d.Cross(rotation,n));
   }
   internal void Thermal(double[] faces,double core,double dt){
     if(!(dt>0&&dt<.1))throw new ArgumentOutOfRangeException("dt");
     if(thermal){
       double f=ready?1-Math.Exp(-dt/tau):1;
       for(int j=0;j<7;j++){
         double source=j<6?faces[j]:core;
         if(!(source>0&&source<1500))throw new InvalidDataException("Invalid mount temperature");
         support[j]+=f*(source-support[j]);
       }
       // Scaled gradient over 0.1 m. X spans 0.2 m, Y and Z span 0.1 m.
       Vector3d g=new Vector3d(.5*(support[0]-support[3]),support[1]-support[4],support[2]-support[5]);
       camera=Tilt(g,Z);star=gain.x*Tilt(g,starAxis);
       gyroTilt=gain.y*camera;gnssTilt=gain.z*Tilt(g,-Z);
       cameraShift=Shift(Z,camera,camL);
       Vector3d old=gnssShift;
       gnssShift=Shift(-Z,gnssTilt,gnssL);
       gnssDrift=ready?(gnssShift-old)/dt:Vector3d.zero;
     }
     // The 50 Hz gyro integrates over the completed interval. A difference
     // of support attitudes avoids sampling an unfiltered kHz rate at 50 Hz.
     starInstant=new Vector3d(state[0],state[1],state[2]);
     Att oldPose=gyroPose;
     gyroPose=Att.Turn(gyroTilt+new Vector3d(state[3],state[4],state[5]));
     gyroRate=ready?(oldPose.Inverse*gyroPose).AxisAngle()/dt:Vector3d.zero;
     ready=true;
   }
   internal Vector3d Gyro(Vector3d omega){return gyroPose.Inverse.R(omega)+gyroRate;}
   internal Vector3d SetBore(Vector3d fixedBore){
     Vector3d n=Att.Turn(star+starInstant).R(fixedBore).normalized;
     bore[0]=n.x;bore[1]=n.y;bore[2]=n.z;
     if(vleo42_star_bore(bore)!=0)throw new InvalidOperationException("42 live star bore");
     return n;
   }
   internal void Read(){
     if(vleo42_structure_state(state,state.Length)!=0)throw new InvalidOperationException("42 structural response");
   }
   internal static void Scalar(StringBuilder s,double x){s.Append(',').Append(x.ToString("R",Lab.CI));}
   internal static void Triple(StringBuilder s,Vector3d v){Scalar(s,v.x);Scalar(s,v.y);Scalar(s,v.z);}
   internal void Append(StringBuilder s){
     Triple(s,star);Triple(s,starInstant);Triple(s,gyroTilt);Triple(s,gyroRate);
     Triple(s,gnssTilt);Triple(s,gnssShift);Triple(s,gnssDrift);Triple(s,cameraShift);
     for(int j=6;j<10;j++)Scalar(s,state[j]);
   }
 }
}
