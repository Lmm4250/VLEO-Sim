using System;
using System.Globalization;
using System.IO;
using System.Runtime.InteropServices;
using System.Text;
namespace VLEOOrbitLab {
 // The game's inertial basis is never tilted by the new surface frame.
 // D maps RSS fixed components to ITRF. C maps inertial I to ITRF.
 internal struct EarthPose {
   internal const double T0=2314872000.0,T1=2315044800.0,Period=86164.09622750532;
   internal Vector3d dx,dy,dz,cx,cy,cz,w,sun,moon;
   internal double xp,yp,ut1,dxMas,dyMas;
   internal int day;
   internal double seconds;
   internal bool active;
   internal static bool Covers(double t){return (t>=T0&&t<=T0+8500)||(t>=T1&&t<=T1+8500);}
   internal static string Data(string file){return Path.GetFullPath(Path.Combine(Lab.Root,"..","数据","地球定向",file));}
   internal static double[] Doubles(string file,int n){
     byte[] b=File.ReadAllBytes(Data(file));
     if(b.Length!=8*n||!BitConverter.IsLittleEndian)throw new InvalidDataException(file+" length or endianness");
     double[] d=new double[n];Buffer.BlockCopy(b,0,d,0,b.Length);return d;
   }
   internal static void Interpolate(double[] table,int stride,int j,double t,int column,int count,double[] result){
     double a=-t*(t-1)*(t-2)/6,b=(t+1)*(t-1)*(t-2)/2,c=-(t+1)*t*(t-2)/2,d=(t+1)*t*(t-1)/6;
     int i=j*stride+column;
     for(int k=0;k<count;k++,i++)result[k]=a*table[i-stride]+b*table[i]+c*table[i+stride]+d*table[i+2*stride];
   }
   static double[] grid;
   [ThreadStatic] static double[] sample;
   static Vector3d Three(int i){return new Vector3d(sample[i],sample[i+1],sample[i+2]);}
   static Vector3d InertialRow(Vector3d v,double c,double s){return new Vector3d(c*v.x-s*v.y,s*v.x+c*v.y,v.z);}
   internal static EarthPose At(double t){
     if(!Covers(t))throw new InvalidDataException("Earth orientation unavailable for requested time");
     if(grid==null){
       string[] lines=File.ReadAllLines(Data("earth.csv"));if(lines.Length!=610)throw new InvalidDataException("EOP length");
       double[] g=new double[610*24];
       for(int k=0;k<lines.Length;k++){
         var parts=lines[k].Split(',');if(parts.Length!=24)throw new InvalidDataException("EOP width");
         for(int l=0;l<24;l++)g[k*24+l]=double.Parse(parts[l],CultureInfo.InvariantCulture);
         if(g[k*24]!=(k<305?T0:T1)+((k%305)-4)*30)throw new InvalidDataException("EOP grid");
       }
       grid=g;
     }
     EarthPose p=new EarthPose();
     p.active=true;p.day=t<T1?0:1;p.seconds=t-(p.day==0?T0:T1);
     double z=p.seconds/30.0;int j=(int)z;
     if(sample==null)sample=new double[24];
     Interpolate(grid,24,p.day*305+4+j,z-j,0,24,sample);
     p.dx=Three(1);p.dy=Three(4);p.dz=Three(7);p.w=Three(10);
     p.xp=sample[13];p.yp=sample[14];p.ut1=sample[15];p.dxMas=sample[16];p.dyMas=sample[17];
     p.sun=Three(18);p.moon=Three(21);
     double a=2*Math.PI*((t%Period)/Period),c=Math.Cos(a),s=Math.Sin(a);
     p.cx=InertialRow(p.dx,c,s);p.cy=InertialRow(p.dy,c,s);p.cz=InertialRow(p.dz,c,s);
     if(!(Math.Abs(Vector3d.Dot(Vector3d.Cross(p.cx,p.cy),p.cz)-1)<2e-11&&Math.Abs(p.w.magnitude-.00007292115)<1e-10))
       throw new InvalidDataException("Invalid Earth rotation");
     return p;
   }
   internal Vector3d E(Vector3d a){return new Vector3d(Vector3d.Dot(cx,a),Vector3d.Dot(cy,a),Vector3d.Dot(cz,a));}
   internal Vector3d I(Vector3d a){return a.x*cx+a.y*cy+a.z*cz;}
   internal Vector3d ToRSS(Vector3d a){return a.x*dx+a.y*dy+a.z*dz;}
 }
 internal sealed class Gravity12 {
   const double Mu=398600441500000.0,GameMu=398600435436096.0;
   const int N=280,T=50,L=2652,K=30;
   internal readonly int n;
   readonly bool solid,ocean,relativistic,gradient;
   readonly double[] tides,ts=new double[K],to=new double[L],tmp=new double[4];
   internal Vector3d harmonic,bodyTide,seaTide,pn,acc,extraTorque;
   internal Vector3d h0,h1,h2;
   internal EarthPose pose;
   [DllImport("VLEOEarth_x64.dll",CallingConvention=CallingConvention.Cdecl)] static extern int vleo_geoinit([In]double[] a,int length);
   [DllImport("VLEOEarth_x64.dll",CallingConvention=CallingConvention.Cdecl)] static extern int vleo_geo(int source,int level,double x,double y,double z,[In]double[]extra,int count,[Out]double[] output);
   internal Gravity12(int degree,bool useSolid,bool useOcean,bool relativity,bool useGradient){
     n=degree;solid=useSolid;ocean=useOcean;relativistic=relativity;gradient=useGradient;
     double[] coef=EarthPose.Doubles("harmonics.bin",132+(N+1)*(N+2));
     if(n<10||n>N||vleo_geoinit(coef,coef.Length)!=0)throw new InvalidDataException("Geopotential degree or coefficients");
     tides=EarthPose.Doubles("tides.bin",2*32*(L+K));
   }
   Vector3d A(int source,int level,Vector3d p,double[] extra){
     if(vleo_geo(source,level,p.x,p.y,p.z,extra,extra==null?0:extra.Length,tmp)!=0)throw new ArithmeticException("Earth gravity evaluation");
     return new Vector3d(tmp[0],tmp[1],tmp[2]);
   }
   Vector3d Partial(Vector3d r,Vector3d e){return (A(1,n,r+e,null)-A(1,n,r-e,null))/40.0;}
   internal void Step(EarthPose f,Vector3d r,Vector3d v,int tick){
     if(!f.active)throw new InvalidOperationException("No IERS at 2U epoch");
     pose=f;
     Vector3d p=f.E(r),raw=f.ToRSS(p);
     double d=r.magnitude,q=d*d*d;
     // Subtract the same 62 noncentral terms present in the Principia Earth config.
     // Add only the monopole difference. The Sun and Moon are already integrated.
     Vector3d prior=A(0,10,raw,null);
     Vector3d old=new Vector3d(Vector3d.Dot(f.dx,prior),Vector3d.Dot(f.dy,prior),Vector3d.Dot(f.dz,prior));
     harmonic=f.I(A(1,n,p,null)-old)-((Mu-GameMu)/q)*r;
     double x=f.seconds/300;int i=(int)x;
     if(solid){
       EarthPose.Interpolate(tides,L+K,f.day*32+1+i,x-i,0,K,ts);
       bodyTide=f.I(A(2,4,p,ts));
     }
     if(ocean){
       EarthPose.Interpolate(tides,L+K,f.day*32+1+i,x-i,K,L,to);
       seaTide=f.I(A(2,T,p,to));
     }
     if(relativistic)pn=Mu/(q*299792458.0*299792458.0)*((4*Mu/d-v.sqrMagnitude)*r+4*Vector3d.Dot(r,v)*v);
     acc=harmonic+bodyTide+seaTide+pn;
     if(!(acc.magnitude<.003))throw new ArithmeticException("Out of range gravity residual");
     if(gradient&&tick%10==0){
       h0=Partial(p,new Vector3d(20,0,0));h1=Partial(p,new Vector3d(0,20,0));h2=Partial(p,new Vector3d(0,0,20));
       // A potential field has a symmetric Hessian. Cancel only roundoff and stencil antisymmetry.
       h0.y=h1.x=(h0.y+h1.x)*.5;h0.z=h2.x=(h0.z+h2.x)*.5;h1.z=h2.y=(h1.z+h2.y)*.5;
     }
   }
   static Vector3d Tidal(Vector3d e,Vector3d body,double gm){
     double r=body.magnitude;Vector3d a=body/r;
     return (gm/(r*r*r))*(3*Vector3d.Dot(a,e)*a-e);
   }
   // Direction is one inertia principal axis in I. For a symmetric tensor, the isotropic second mass moment cancels.
   internal Vector3d Along(Vector3d e){
     if(!gradient)return Vector3d.zero;
     Vector3d dir=pose.E(e);
     Vector3d g=pose.I(dir.x*h0+dir.y*h1+dir.z*h2);
     return g+Tidal(e,pose.sun,1.3271244004193938e20)+Tidal(e,pose.moon,4.9028000661637961e12);
   }
   internal Vector3d Extra(Att toI,Att principalToBody,Vector3d inertia){
     var J=toI*principalToBody;
     Vector3d a=J.R(new Vector3d(1,0,0)),b=J.R(new Vector3d(0,1,0)),c=J.R(new Vector3d(0,0,1));
     extraTorque=-toI.Inverse.R(inertia.x*Vector3d.Cross(a,Along(a))+inertia.y*Vector3d.Cross(b,Along(b))+inertia.z*Vector3d.Cross(c,Along(c)));
     return extraTorque;
   }
 }
}

