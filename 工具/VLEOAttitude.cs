using System;
using UnityEngine;
namespace VLEOOrbitLab {
 // Saturation-limited three-axis wheel surrogate. Only in the automatically created test vehicle.
 // Body pseudo-vectors are right handed, torque in N m, momentum in N m s.
 internal sealed class Attitude {
    internal bool active;
    internal int limits;
    internal Vector3d command,store,gyroTerm;
    internal readonly double maximum=Lab.Number(Lab.Arg("-vleotorque"),.20,.001,5);
    internal readonly double capacity=Lab.Number(Lab.Arg("-vleohmax"),12,.05,100);
    internal double power;
    internal bool limitedMode=Lab.NBody && !Lab.Cube && !Lab.Flag("-vleobaseline") && !Lab.Flag("-vleosas");
    Guid id;
    internal void Arm(Vessel v){
      if(!limitedMode || v==null||v.vesselName!="VLEO-01"||v.rootPart==null||v.rootPart.partInfo.name=="VLEO2U"||v.packed)return;
      if(!v.IsControllable){Lab.Log("Bounded wheels unavailable: no attitude control");return;}
      if(v.ActionGroups[KSPActionGroup.SAS])v.ActionGroups.SetGroup(KSPActionGroup.SAS,false);
      id=v.id;active=true;
      Lab.Log("Bounded wheels armed, Nm/axis="+maximum+" H/axis="+capacity+" Nms, inertia t m2="+v.MOI.ToString("F6"));
    }
    internal void Stop(string reason){
      if(active)Lab.Log("Bounded wheels disengaged: "+reason);
      active=false;command=gyroTerm=Vector3d.zero;power=0;
    }
    double Axis(double demand,double h,double dt){
      if(Math.Abs(demand)>maximum)limits|=1;
      double u=Math.Max(-maximum,Math.Min(maximum,demand));
      if(Math.Abs(h-u*dt)>capacity){limits|=2;u=(h-Math.Sign(h-u*dt)*capacity)/dt;}
      return u;
    }
    internal void Step(Vessel v,LabFrame f){
      if(!active)return;
      if(v.id!=id||v.vesselName!="VLEO-01" || v.ActionGroups[KSPActionGroup.SAS] || !v.IsControllable || !Lab.Earth(v.mainBody)){
        Stop("pilot or vessel changed");return;
      }
      double dt=Time.fixedDeltaTime;
      Vector3d n=-f.r.normalized;
      Vector3d rate=Vector3d.Cross(f.r,v.obt_velocity)/f.r.sqrMagnitude;
      Vector3d actual=v.rootPart.rb.angularVelocity;
      Vector3d e=f.AxialBody(Vector3d.Cross(f.axis,n));
      Vector3d w=f.AxialBody(actual),dw=f.AxialBody(rate-actual);
      // LVLH nadir steering with rate damping, free roll angle; no direct access to simulated sensors.
      const double wn=.16,zeta=.94;
      Vector3d accel=e*(wn*wn)+dw*(2*zeta*wn);
      Vector3d inertia=(Vector3d)v.MOI*1000;
      if(!(dt>0&&dt<.25&&inertia.x>0&&inertia.y>0&&inertia.z>0&&accel.magnitude<10)){
        Stop("invalid inertia, angular rate or step");return;
      }
      limits=0;
      command=new Vector3d(Axis(inertia.x*accel.x,store.x,dt),Axis(inertia.y*accel.y,store.y,dt),Axis(inertia.z*accel.z,store.z,dt));
      // Approximate bus draw: 2 W per active drive, 8 W at full torque per axis.
      power=6+6*(Math.Abs(command.x)+Math.Abs(command.y)+Math.Abs(command.z))/maximum;
      if(Lab.RO){
        double ec=power*dt/1000;
        if(v.rootPart.RequestResource("ElectricCharge",ec)<ec*.99){Stop("low electric charge");return;}
      }
      gyroTerm=-Vector3d.Cross(w,store);
      store-=command*dt;
      v.rootPart.AddTorque(f.AxialWorld(command+gyroTerm)/1000.0);
    }
 }
}
