using System;
using System.IO;
using System.Diagnostics;
using System.Threading;
namespace VLEOOrbitLab {
 // Private local, fixed program only. Physics waits for each 10 Hz reply, so
 // wall clock cost can slow the game but cannot advance a control sample.
 internal sealed class Loop : IDisposable {
   Process process;
   readonly AutoResetEvent done=new AutoResetEvent(false);
   volatile string response;
   internal Loop(string stem){
     string root=Path.GetFullPath(Path.Combine(Lab.Root,".."));
     string exe=Path.Combine(root,"runtime","python.exe");
     string script=Path.Combine(root,"工具","live.py");
     string input=Path.Combine(Lab.Output,stem+".csv");
     if(!File.Exists(exe)||!File.Exists(script)||!File.Exists(input))throw new IOException("Missing local controller installation");
     var info=new ProcessStartInfo(exe,"-B -I -u -X utf8 \""+script+"\" \""+input+"\"");
     info.WorkingDirectory=root;info.UseShellExecute=false;info.CreateNoWindow=true;info.WindowStyle=ProcessWindowStyle.Hidden;
     info.RedirectStandardInput=true;info.RedirectStandardOutput=true;
     info.EnvironmentVariables["OPENBLAS_NUM_THREADS"]="1";
     info.EnvironmentVariables["OMP_NUM_THREADS"]="1";
     info.EnvironmentVariables["MKL_NUM_THREADS"]="1";
     info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=Path.Combine(root,"下载");
     process=new Process();process.StartInfo=info;
     process.OutputDataReceived+=delegate(object sender,DataReceivedEventArgs e){
       if(e.Data==null||e.Data.StartsWith("VLEOCTRL ",StringComparison.Ordinal)){
         response=e.Data;
         try{done.Set();}catch(ObjectDisposedException){}
       }
     };
     try{
       if(!process.Start())throw new IOException("Could not open observer");
       process.BeginOutputReadLine();
     }catch{Dispose();throw;}
   }
   static Vector3d ReadVector(string[] v,int k,double bound=10){
     Vector3d u=new Vector3d(double.Parse(v[k],Lab.CI),double.Parse(v[k+1],Lab.CI),double.Parse(v[k+2],Lab.CI));
     if(!(u.sqrMagnitude<=bound*bound))throw new InvalidDataException("Non-finite or oversized command");
     return u;
   }
   internal void Poll(int frame,Small cube){
     if(process==null||process.HasExited)throw new IOException("Controller process exited");
     response=null;process.StandardInput.WriteLine(frame.ToString(Lab.CI));process.StandardInput.Flush();
     if(!done.WaitOne(frame<25?45000:12000)||string.IsNullOrEmpty(response))throw new IOException("Controller exit or wall-clock timeout at "+frame);
     string[] t=response.Split(new[]{' '},StringSplitOptions.RemoveEmptyEntries);
     if(t.Length!=16 || int.Parse(t[1],Lab.CI)!=frame)throw new InvalidDataException("Invalid controller reply "+response);
     int mode=int.Parse(t[2],Lab.CI);
     if(mode<0||mode>3)throw new InvalidDataException("Unknown controller mode");
     double age=double.Parse(t[9],Lab.CI);
     if(age>=0)cube.guide.Fix(cube.stepUT-age,ReadVector(t,10,7.2e6),ReadVector(t,13,9500),cube.stepUT);
     else if(age!=-1)throw new InvalidDataException("Invalid PVT age");
     cube.Pilot(frame,mode,ReadVector(t,3,mode==3?106:10),ReadVector(t,6));
   }
   public void Dispose(){
     if(process==null)return;
     try{process.StandardInput.Close();if(!process.WaitForExit(3500))process.Kill();}catch(Exception){}
     process.Dispose();process=null;done.Dispose();
   }
 }
}
