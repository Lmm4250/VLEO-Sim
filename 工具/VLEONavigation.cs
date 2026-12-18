using System;
using System.Globalization;
using System.Collections.Generic;
using System.IO;
using System.Text;
using UnityEngine;
namespace VLEOOrbitLab {
  internal static class Navigation {
    public const double Epoch=2315044800;
    public const double Quiet=2314872000;
    // Verified live in Principia Lindelof, RSS 20.2.0.0. Monitor epoch and rotation on every demo.
    const double Initial=99.950408751145, Period=86164.09622750532;
    // Use the input vectors for this guard. Orbit objects can be updated by
    // KSP during the handoff. Only the initial comparison is a pass/fail gate.
    struct InitialState {
      internal Vector3d r,v;
      internal double t;
      static Vector3d G(Vector3d x){return (-398600435436096.0/(x.sqrMagnitude*x.magnitude))*x;}
      internal Vector3d Predicted(double now){
        Vector3d a=r,b=v;
        double elapsed=now-t;
        if(Math.Abs(elapsed)>8000)return Vector3d.zero;
        int n=1+(int)(Math.Abs(elapsed)/30);
        double h=elapsed/n;
        for(int i=0;i<n;i++){
          Vector3d k=G(a),p=b+k*(h/2),l=G(a+b*(h/2)),q=b+l*(h/2);
          Vector3d m=G(a+p*(h/2)),s=b+m*h,o=G(a+q*h);
          a+=(b+2*p+2*q+s)*(h/6);
          b+=(k+2*l+2*m+o)*(h/6);
        }
        return Rotate(a,-elapsed*2*Math.PI/Period);
      }
    }
    static readonly Dictionary<string,InitialState> referenceOrbits=new Dictionary<string,InitialState>();
    public static bool registered;
    // The switch from the stock RSS rotating frame to Principia must not rotate the
    // packed constellation relative to Earth. Use the adapter's eventual prime
    // meridian even during the first stock frame of the new test game.
    public static void AlignEarth(CelestialBody earth,double ut){
      if(!Lab.NBody||!Lab.Flag("-vleogps")||!Lab.Earth(earth)||Lab.folder=="")return;
      if(ut!=Epoch&&ut!=Quiet)throw new ArgumentException("GPS reference time");
      Lab.Log("Earth before handoff "+earth.initialRotation.ToString("R",Lab.CI)+" period="+earth.rotationPeriod.ToString("R",Lab.CI));
      earth.rotationPeriod=Period;
      earth.initialRotation=Initial;
      Lab.Log("Pre-aligned Earth to Principia longitude "+Greenwich(ut).ToString("R",Lab.CI));
    }
    static double Greenwich(double ut){return (Initial+ut*360.0/Period)%360;}
    internal static Vector3 EarthLocal(Vector3d pos,double ut){
      Vector3d r=Rotate(pos,-Greenwich(ut)*Math.PI/180.0);
      return new Vector3((float)r.x,(float)r.z,(float)r.y);
    }
    static Vector3d Rotate(Vector3d x,double angle){
      double c=Math.Cos(angle),s=Math.Sin(angle);
      return new Vector3d(c*x.x-s*x.y,s*x.x+c*x.y,x.z);
    }
    static void Set(ConfigNode n,string k,object val){n.SetValue(k,Convert.ToString(val,Lab.CI),true);}
    static ConfigNode[] Hardware(int index){
      ConfigNode[] parts=new ConfigNode[] {
        StartDemo.PartNode("probeStackSmall",0,0,Vector3.zero,Quaternion.identity,"top, 1",""),
        StartDemo.PartNode("batteryBank",1,0,new Vector3(0,.2108553f,0),Quaternion.identity,"bottom, 0",""),
        StartDemo.PartNode("FigaroTransmitter",2,1,new Vector3(0,.3417106f,0),Quaternion.identity,"","srf"),
        StartDemo.PartNode("solarPanels5",3,0,new Vector3(0,-.101f,0),Quaternion.AngleAxis(-90,Vector3.right),"","srf")
      };
      uint start=(uint)(1100000+100*index);
      for(int i=0;i<parts.Length;i++){
        Set(parts[i],"uid",start+i);Set(parts[i],"cid",start+i+50);Set(parts[i],"mid",571100+index);Set(parts[i],"launchID",2+index);
      }
      ConfigNode tx=parts[2].AddNode("MODULE");
      Set(tx,"name","ModuleGPSTransmitter");Set(tx,"isEnabled","True");Set(tx,"gpsActive","True");Set(tx,"gpsRange",25000000);
      return parts;
    }
    public static void Populate(Game g,CelestialBody earth,double ut) {
      if(!Lab.Flag("-vleogps"))return;
      if(!Lab.NBody||(ut!=Epoch&&ut!=Quiet))throw new InvalidOperationException("GPS data available only at UTC noon on 2024-05-09 and 2024-05-11");
      string path=Path.Combine(Lab.Root,"GameData","VLEOOrbitLab","PluginData",ut==Quiet?"GPS-20240509.csv":"GPS-20240511.csv");
      int count=0;
      registered=false;referenceOrbits.Clear();
      double theta=Greenwich(ut)*Math.PI/180.0,rate=2*Math.PI/Period;
      foreach(string line in File.ReadAllLines(path)){
        if(line.Length==0||line.StartsWith("prn"))continue;
        string[] r=line.Split(',');
        if(r.Length!=8 || r[0].Length!=3||r[0][0]!='G'||double.Parse(r[1],Lab.CI)!=ut)throw new InvalidDataException("Unexpected GPS state");
        Vector3d p=new Vector3d(double.Parse(r[2],Lab.CI),double.Parse(r[3],Lab.CI),double.Parse(r[4],Lab.CI));
        Vector3d ve=new Vector3d(double.Parse(r[5],Lab.CI),double.Parse(r[6],Lab.CI),double.Parse(r[7],Lab.CI));
        Vector3d v=ve+new Vector3d(-rate*p.y,rate*p.x,0);
        Orbit o=new Orbit();
        if(Lab.Cube&&!Lab.Flag("-vleopulse")){
          EarthPose pose=EarthPose.At(ut);
          Vector3d pv=pose.I(p),vv=pose.I(ve)+Vector3d.Cross(pose.w,pv);
          double offset=Initial*Math.PI/180;
          o.UpdateFromStateVectors(Rotate(pv,offset),Rotate(vv,offset),earth,ut);
        }else o.UpdateFromStateVectors(Rotate(p,theta),Rotate(v,theta),earth,ut);
        referenceOrbits["GPS-"+r[0]]=new InitialState{r=p,v=v,t=ut};
        if(o.semiMajorAxis<25e6||o.semiMajorAxis>28e6||o.eccentricity>.05||o.inclination<45||o.inclination>65)throw new InvalidDataException("GPS orbit "+r[0]);
        ++count;
        ConfigNode n=ProtoVessel.CreateVesselNode("GPS-"+r[0],VesselType.Probe,o,0,Hardware(count),new ConfigNode[0]);
        Set(n,"sit","ORBITING");Set(n,"landed","False");Set(n,"splashed","False");
        Set(n,"lct",ut);Set(n,"met",0);Set(n,"lastUT",ut);Set(n,"alt",p.magnitude-earth.Radius);
        Set(n,"hgt",-1);Set(n,"ctrl","True");Set(n,"prst","False");
        Set(n,"rot","0,0,0,1");Set(n,"nrm","0,1,0");Set(n,"ref",1100000+100*count);Set(n,"root",0);
        g.flightState.protoVessels.Add(new ProtoVessel(n,g));
      }
      if(count!=31)throw new InvalidDataException("GPS count "+count);
      g.launchID=(uint)(count+3);
      Lab.Log("Added "+count+" GFZ GPS states for "+(ut==Quiet?"2024-05-09":"2024-05-11")+"T12:00:00Z (game approximation), Greenwich="+Greenwich(ut).ToString("R",Lab.CI));
    }
    public static string GpsReading(Vessel v){
      foreach(PartModule m in v.rootPart.Modules)if(m.moduleName=="KerbalGPS"){
        string state="";
        foreach(string name in new[]{"guNumSats","gsPosition","gsAltitude","gsAccuracy"}){
          if(m.Fields[name]!=null)state+=" "+name+"="+Convert.ToString(m.Fields[name].GetValue(m),Lab.CI);
        }
        return state;
      }
      return "receiver unavailable";
    }
    public static void Dump(Vessel v,string stage) {
      if(!Lab.Flag("-vleogps"))return;
      try {
        double ut=Planetarium.GetUniversalTime();
        CelestialBody b=v.mainBody;
        LabFrame f=new LabFrame();f.Update(v,ut);
        string path=Path.Combine(Lab.Output,"GPS_"+stage+"_"+DateTime.Now.ToString("yyyyMMdd_HHmmss_fff")+".csv");
        int n=0,above=0,checkedCount=0;
        double maxTwoBody=0;
        using(var output=new StreamWriter(path,false,new UTF8Encoding(false))){
          output.WriteLine("prn,ut_s,xe_m,ye_m,ze_m,elevation_deg,distance_m");
          foreach(Vessel sat in FlightGlobals.Vessels){
            if(sat==null||sat.mainBody!=b||!sat.vesselName.StartsWith("GPS-G"))continue;
            Vector3d pos=sat.GetWorldPos3D()-b.position;
            Vector3d p=f.Fixed(pos);
            InitialState refOrbit;
            if(referenceOrbits.TryGetValue(sat.vesselName,out refOrbit)){
              var projected=refOrbit.Predicted(ut);
              maxTwoBody=Math.Max(maxTwoBody,(p-projected).magnitude);checkedCount++;
            }
            double elev=Math.Asin(LabFrame.Unit(Vector3d.Dot(f.r.normalized,(pos-f.r).normalized)))*180/Math.PI;
            if(elev>=5)above++;
            output.WriteLine(string.Format(Lab.CI,"{0},{1:R},{2:R},{3:R},{4:R},{5:R},{6:R}",sat.vesselName.Substring(4),ut,p.x,p.y,p.z,elev,(pos-f.r).magnitude));
            n++;
          }
        }
        if(stage=="start")registered=checkedCount==31&&maxTwoBody<5;
        Lab.Log("GPS "+stage+" count="+n+" mask5="+above+" angleDeg="+b.rotationAngle.ToString("R",Lab.CI)+" expected="+Greenwich(ut).ToString("R",Lab.CI)+GpsReading(v)+" twoBodyCheck_m="+maxTwoBody.ToString("R",Lab.CI));
      } catch(Exception e){Lab.Log("GPS dump failed "+e);}
    }
  }
}
