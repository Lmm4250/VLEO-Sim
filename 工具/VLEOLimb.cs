using System;
namespace VLEOOrbitLab {
 // Tangent to the WGS84 section through the spacecraft, Earth centre and
 // target direction. Works in any orthonormal coordinates. Input and return in m.
 internal static class EarthLimb {
   internal const double equator=6378137.0,polar=6356752.314245179;
   const double k=equator*equator/(polar*polar)-1;
   internal static double Radius(Vector3d pos,Vector3d sight,Vector3d pole){
     double d=pos.magnitude;
     if(d<=equator)throw new ArgumentException("Limb requires an exterior position");
     Vector3d n=-pos/d;
     Vector3d t=sight-Vector3d.Dot(sight,n)*n;
     // Axial sight lines are far from either visibility threshold in LEO.
     if(t.sqrMagnitude<1e-20)return equator;
     t=t.normalized;
     double x=Vector3d.Dot(n,pole),y=Vector3d.Dot(t,pole);
     double u=1+k*x*x, v=k*x*y, w=1+k*y*y;
     double q=d*d/(equator*equator);
     // Positive tangent to the ellipse, parameterized by n + slope*t.
     double a=(q*u-1)*w-q*v*v;
     double slope=(v+Math.Sqrt(v*v+a*u))/a;
     return d*slope/Math.Sqrt(1+slope*slope);
   }
 }
}
