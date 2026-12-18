using System;
using System.IO;
using System.Text;
using System.Collections.Generic;
namespace VLEOOrbitLab {
  internal sealed class Settings {
    internal readonly bool rigid=Lab.Flag("-vleorigid");
    internal readonly int seed=(int)Lab.Number(Lab.Arg("-vleoseed"),20240509,1,2000000000);
    internal bool realistic {get{return !rigid&&!Lab.Flag("-vleoideal");}}
    readonly Dictionary<string,double[]> values=new Dictionary<string,double[]>();
    internal readonly string input;
    internal static string flightProfile;
    internal readonly Vector3d com,principal;
    internal readonly Att toBody;
    internal Settings(){
      string source=flightProfile??Path.GetFullPath(Path.Combine(Lab.Root,"..","配置","physics.ini"));
      input=File.ReadAllText(source,Encoding.UTF8);
      using(StringReader reader=new StringReader(input)){
        string raw;
        while((raw=reader.ReadLine())!=null){
          string line=raw.Trim();
          if(line==""||line.StartsWith("#"))continue;
          int pos=line.IndexOf('=');
          if(pos<1)throw new FormatException(line);
          string[] cells=line.Substring(pos+1).Split(',');
          double[] v=new double[cells.Length];
          for(int k=0;k<v.Length;k++)v[k]=double.Parse(cells[k],Lab.CI);
          values.Add(line.Substring(0,pos).Trim(),v);
        }
      }
      Get("environment_version",13,13);
      com=V("center_mass_B_m",-.1,.1);
      if(Math.Abs(com.x)>=.1||Math.Abs(com.y)>=.05||Math.Abs(com.z)>=.05)throw new InvalidDataException("Center of mass outside 2U envelope");
      principal=V("principal_kg_m2",.0001,.05);
      var j=principal;
      if(2*Math.Max(j.x,Math.Max(j.y,j.z))>=j.x+j.y+j.z)throw new InvalidDataException("Principal moments violate triangle inequalities");
      toBody=Att.Turn(V("principal_to_B_urad",-500000,500000)*1e-6);
    }
    internal Vector3d J(Vector3d x) {
      var p=toBody.Inverse.R(x);
      return toBody.R(new Vector3d(p.x*principal.x,p.y*principal.y,p.z*principal.z));
    }
    internal double[] Set(string key,int n,double lo,double hi){
      double[] x;
      if(!values.TryGetValue(key,out x)||x.Length!=n)throw new InvalidDataException("Missing or bad "+key);
      foreach(double a in x)if(!(a>=lo&&a<=hi))throw new InvalidDataException("Out of range "+key);
      return x;
    }
    internal double Get(string name,double lo,double hi){return Set(name,1,lo,hi)[0];}
    internal bool On(string name){return !rigid&&Get(name,0,1)==1;}
    internal Vector3d V(string name,double lo,double hi){
      var v=Set(name,3,lo,hi);return new Vector3d(v[0],v[1],v[2]);
    }
    internal void Save(string stem){
      File.WriteAllText(Path.Combine(Lab.Output,stem+".ini"),"# VLEOOrbitLab 13 | seed="+seed+" | reference="+rigid+" | sensorFeedback="+realistic+"\n"+input,new UTF8Encoding(false));
    }
  }
  internal sealed class Noise {
    readonly System.Random rng;
    bool spare;double z;
    internal Noise(int seed,int stream){rng=new System.Random(unchecked(seed*16807+stream*198491317));}
    internal double N(){
      if(spare){spare=false;return z;}
      double r=Math.Sqrt(-2*Math.Log(1-rng.NextDouble())),a=2*Math.PI*rng.NextDouble();
      spare=true;z=r*Math.Cos(a);return r*Math.Sin(a);
    }
    internal Vector3d V(){return new Vector3d(N(),N(),N());}
  }
}
