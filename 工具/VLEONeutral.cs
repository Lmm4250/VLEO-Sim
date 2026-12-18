using System;
using System.IO;
using System.Text;
using System.Runtime.InteropServices;
namespace VLEOOrbitLab {
 // This software incorporates the MSIS® empirical atmospheric model software designed
 // and provided by NRL. Use is governed by the Open Source Academic Research License
 // Agreement contained in the file nrlmsis2.1_license.txt.
 // The library is built from the unchanged release. Fortran optional arguments are
 // passed as null pointers. Fortran LOGICAL here is a four byte integer.
 internal sealed class Neutral21 {
   [DllImport("nrlmsis21.dll",EntryPoint="__msis_init_MOD_msisinit",CallingConvention=CallingConvention.Cdecl)]
   static extern void Initialize([In]byte[] dir,IntPtr file,IntPtr unit,IntPtr gfn,[In]float[] switches,IntPtr geometric,IntPtr selection,[In]int[] mass,IntPtr legacy,UIntPtr dirSize,UIntPtr fileSize);
   [DllImport("nrlmsis21.dll",EntryPoint="__msis_calc_MOD_msiscalc",CallingConvention=CallingConvention.Cdecl)]
   static extern void Calculate(ref double day,ref double sec,ref double z,ref double lat,ref double lon,ref double f81,ref double f107,[In] double[] ap,out double tn,[Out]double[] dn,out double exosphere);
   static readonly int[] map={4,3,1,2,6,5,7};
   static readonly double[] molar={4,15.9994,28.0134,31.9988,39.948,1,14.0067};
   readonly double[] dn=new double[10];
   internal double exo;
   internal Neutral21(){
     string path=Environment.GetEnvironmentVariable("HWMPATH");
     if(String.IsNullOrEmpty(path)||!File.Exists(Path.Combine(path,"msis21.parm"))||
         Environment.GetEnvironmentVariable("GFORTRAN_STDIN_UNIT")!="-1")
       throw new InvalidOperationException("NRLMSIS 2.1 requires the local launch script");
     string arg=path+Path.DirectorySeparatorChar;
     if(Encoding.ASCII.GetString(Encoding.ASCII.GetBytes(arg))!=arg){
       arg="GameData/VLEOOrbitLab/PluginData/";
       if(!File.Exists(Path.Combine(arg,"msis21.parm")))throw new InvalidOperationException("MSIS path not found");
     }
     if(arg.Length>=128)throw new ArgumentException("MSIS path too long");
     var sw=new float[25];for(int i=0;i<25;i++)sw[i]=1;
     sw[8]=-1; // historical three-hour ap
     byte[] a=Encoding.ASCII.GetBytes(arg);
     Initialize(a,IntPtr.Zero,IntPtr.Zero,IntPtr.Zero,sw,IntPtr.Zero,IntPtr.Zero,new int[]{1,1,1,1,1,1,1,1,0,0},IntPtr.Zero,(UIntPtr)a.Length,UIntPtr.Zero);
     Lab.Log("NRLMSIS 2.1 via unmodified model library, storm-time ap / thermal seven species");
   }
   internal void Get(Weather w,double sec,double h,double lat,double lon,double[] air){
     if(!w.available)throw new InvalidDataException("Missing space weather for NRLMSIS 2.1");
     double day=w.doy+sec/86400.0,fmean=w.average,fprev=w.previous,tn;
     Calculate(ref day,ref sec,ref h,ref lat,ref lon,ref fmean,ref fprev,w.history,out tn,dn,out exo);
     if(!(dn[0]>0&&tn>0&&exo>0))throw new InvalidDataException("NRLMSIS 2.1 output");
     air[0]=dn[0];air[1]=tn;air[9]=0;
     double check=0;
     for(int i=0;i<7;i++){
       double d=dn[map[i]];
       if(!(d>=0))throw new InvalidDataException("Invalid neutral density");
       air[i+2]=d*molar[i]/(6.02214076e26*dn[0]);
       check+=air[i+2];air[9]+=d;
     }
     if(!(Math.Abs(check-1)<1e-9))throw new InvalidDataException("Neutral mass fractions");
   }
 }
}

