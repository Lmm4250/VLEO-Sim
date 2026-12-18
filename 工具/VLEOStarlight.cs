using System;
using System.IO;
using System.Globalization;
namespace VLEOOrbitLab {
  // Apparent direction to a distant source at reception. I shares the
  // catalogue's fixed Greenwich alignment, not a precise ICRF transformation.
  internal sealed class Starlight {
    const double begin=2314872000.0, speed=299792458.0;
    readonly Vector3d[] earth;
    internal Starlight(string path){
      string[] s=System.IO.File.ReadAllLines(path);
      if(s.Length!=308)throw new InvalidDataException("Sun ephemeris length");
      earth=new Vector3d[s.Length-1];
      double angle=-99.950408751145*Math.PI/180.0,c=Math.Cos(angle),t=Math.Sin(angle);
      for(int k=0;k<earth.Length;k++){
        string[] row=s[k+1].Split(',');
        if(double.Parse(row[0],CultureInfo.InvariantCulture)!=k*600)throw new InvalidDataException("Sun ephemeris grid");
        double x=-double.Parse(row[4],CultureInfo.InvariantCulture);
        double y=-double.Parse(row[5],CultureInfo.InvariantCulture);
        double z=-double.Parse(row[6],CultureInfo.InvariantCulture);
        earth[k]=new Vector3d(c*x-t*y,t*x+c*y,z);
        if(!(earth[k].magnitude>28000 && earth[k].magnitude<31000))throw new InvalidDataException("Sun velocity unit");
      }
    }
    internal Vector3d Beta(double ut,Vector3d geocentric){
      double t=(ut-begin)/600;
      if(!(t>=0 && t<=earth.Length-1))throw new InvalidDataException("No stellar velocity data for this UT");
      int k=Math.Min(earth.Length-2,(int)t);
      return (earth[k]+(t-k)*(earth[k+1]-earth[k])+geocentric)/speed;
    }
    internal static Vector3d Apparent(Vector3d n,Vector3d beta){
      double a=Math.Sqrt(1-beta.sqrMagnitude),d=Vector3d.Dot(n,beta);
      return (a*n+(1+d/(1+a))*beta)/(1+d);
    }
    // First estimate the true direction mapping to the centre of the
    // detector. Roll and differential distortion are not inferred here.
    internal static Vector3d Bias(Vector3d bore,Vector3d betaBody){
      Vector3d trueRay=Apparent(bore,-betaBody);
      Vector3d u=Vector3d.Cross(bore,trueRay);double l=u.magnitude;
      return l<1e-14?u:u*(Math.Asin(l)/l);
    }
  }
}
