using System;
using System.IO;
using System.Diagnostics;
using System.Threading;
namespace VLEOOrbitLab {
 // A local IRI worker receives time and position via pipes.
 // Isolation keeps Fortran file units, outputs, and failures out of Unity's process.
 internal sealed class NumericWorker:IDisposable {
   Process process;
   const string prefix="VLEOIRI";
   readonly AutoResetEvent done=new AutoResetEvent(false);
   string result;
   int serial;
   internal NumericWorker(){
     string dir=Path.GetFullPath(Path.Combine(Lab.Root,"..","工具","IRI2020"));
     var info=new ProcessStartInfo(Path.Combine(dir,"VLEOIRI.exe"),"--short");
     info.WorkingDirectory=dir;info.UseShellExecute=false;info.CreateNoWindow=true;
     info.WindowStyle=ProcessWindowStyle.Hidden;
     info.RedirectStandardInput=true;info.RedirectStandardOutput=true;info.RedirectStandardError=false;
     foreach(string name in new[]{"GFORTRAN_STDIN_UNIT","GFORTRAN_STDOUT_UNIT","GFORTRAN_STDERR_UNIT"})info.EnvironmentVariables.Remove(name);
     process=new Process();process.StartInfo=info;
     process.OutputDataReceived+=delegate(object sender,DataReceivedEventArgs e){
       if(e.Data==null||e.Data.StartsWith(prefix+" ",StringComparison.Ordinal)){
         result=e.Data;
         try{done.Set();}catch(ObjectDisposedException){}
       }
     };
     if(!process.Start())throw new IOException("Could not open "+prefix);
     process.BeginOutputReadLine();
   }
   internal void Read(string input,double[] values){
     if(process==null||process.HasExited)throw new IOException(prefix+" exited");
     result=null;process.StandardInput.WriteLine(input);process.StandardInput.Flush();
     if(!done.WaitOne(1500)||String.IsNullOrEmpty(result))throw new IOException(prefix+" timeout or child exit");
     string[] parts=result.Split(new[]{' ','\t'},StringSplitOptions.RemoveEmptyEntries);
     if(parts.Length!=values.Length+2||int.Parse(parts[1],Lab.CI)!=++serial)throw new IOException(prefix+" frame mismatch "+result);
     for(int j=0;j<values.Length;j++)values[j]=double.Parse(parts[j+2],Lab.CI);
   }
   public void Dispose(){
     if(process==null)return;
     try{process.StandardInput.Close();if(!process.WaitForExit(400))process.Kill();}catch(Exception){}
     process.Dispose();process=null;done.Dispose();
   }
 }
 internal sealed class Space:IDisposable {
   readonly bool enabled,coupled;
   readonly double period,photo,ionCapture;
   readonly Vector3d offset,cm;
   NumericWorker ion;
   readonly static DateTime epoch=new DateTime(1951,1,1);
   const double e=1.602176634e-19,me=9.1093837015e-31,k=1.380649e-23,eps=8.8541878128e-12;
   double next=-1;
   internal readonly double[] iri=new double[6];
   internal double potential,charge,debye,ionDensity,plasmaW,sampleUT;
   internal Vector3d lorentz,ionLoad,torque;
   internal bool valid,failed;
   internal Space(Settings s){
     enabled=s.On("space_environment");coupled=s.On("plasma_forces");
     period=s.Get("space_update_s",.2,120);photo=1e-6*s.Get("photo_current_uA_m2",0,1000);ionCapture=s.Get("ion_capture",0,2);
     offset=s.V("charge_center_m",-.1,.1);cm=s.com;
   }
   internal void Apply(Vessel v,LabFrame f,Small sat,Forces a,double ut){
     plasmaW=0;
     lorentz=ionLoad=torque=Vector3d.zero;
     if(!enabled||failed)return;
     if(next<0||ut>=next-1e-4||ut<next-period-.1){
       try{
         DateTime d=epoch.AddDays(Math.Floor(ut/86400));
         if(d.Year!=2024||f.hell>600000)throw new InvalidDataException("Unsupported year or height");
         if(ion==null)ion=new NumericWorker();
         string input=String.Format(Lab.CI,"{0} {1} {2:F5} {3:F7} {4:F7} {5:F5}",d.Year,d.DayOfYear,ut%86400,f.geodetic,f.longitude,f.hell/1000);
         ion.Read(input,iri);
         if(!(iri[0]>0&&iri[3]>0&&iri[4]>=0&&iri[4]<=100&&iri[5]>=0))throw new InvalidDataException("Invalid IRI values "+input);
         if(!valid)Lab.Log("IRI2020 Ne="+iri[0]+" Te="+iri[3]+" partial TECU="+iri[5]+" coupling="+coupled);
         sampleUT=ut;next=ut+period;valid=true;
       }catch(Exception ex){
         failed=true;valid=false;
         potential=charge=debye=ionDensity=0;Array.Clear(iri,0,iri.Length);
         Lab.Log("Space model unavailable "+ex);
         Dispose();return;
       }
     }
     Vector3d vr=f.Body(f.surfaceVelocity); // locally co-rotating plasma, no assumed electric-field drift
     double speed=vr.magnitude,area=(.01*Math.Abs(vr.x)+.02*(Math.Abs(vr.y)+Math.Abs(vr.z)))/speed;
     // Negative-potential Maxwellian electron current balanced by directed ion and photo currents.
     // Equipotential equivalent sphere, linear Debye shielding. Diagnostic approximation only.
     double ne=iri[0],kt=k*iri[3],radius=Math.Sqrt(.10/(4*Math.PI));
     double ie=ne*e*.10*Math.Sqrt(kt/(2*Math.PI*me));
     double ii=ne*e*speed*area;
     double iph=photo*a.illumination*a.solarArea;
     double ratio=(ii+iph)/ie;
     potential=(kt/e)*(ratio<1?Math.Log(ratio):ratio-1);
     debye=Math.Sqrt(eps*kt/(ne*e*e));
     charge=4*Math.PI*eps*radius*(1+radius/debye)*potential;
     // IRI O+ is percent. Approximate the rest as molecular ions, appropriate only in VLEO.
     double oxygen=Math.Min(1,Math.Max(0,iri[4]/100));
     ionDensity=ne*(oxygen*16+(1-oxygen)*30)*1.6605390666e-27;
     if(coupled){
       lorentz=charge*Vector3d.Cross(vr,sat.fieldB);
       ionLoad=-ionCapture*ionDensity*area*speed*vr;
       torque=Vector3d.Cross(offset,lorentz)+Vector3d.Cross(-cm,ionLoad);
       plasmaW=.5*ionLoad.magnitude*speed;
     }
     if(!(charge>-1e-4&&charge<1e-4&&ionLoad.magnitude<.05&&torque.magnitude<.01))throw new InvalidOperationException("Plasma out of bounds");
   }
   public void Dispose(){
     if(ion!=null)ion.Dispose();ion=null;
   }
 }
}
