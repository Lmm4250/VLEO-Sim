using System;
using System.IO;
using System.Text;
namespace VLEOOrbitLab {
 // Sensor acquisition and packet transport. All timestamps in SI. The time tag
 // differs from simulation time. Delivery is later, independently of the tag.
 internal sealed class Timing12 {
   readonly Noise freq,traffic;
   readonly double nominal,tc,sigma,tau,walk,lineRate,meanBusy,busyTau;
   readonly double[] bytes;
   readonly double[] tagError=new double[6];
   readonly double jitter;
   readonly Noise labels;
   readonly double[] biases;
   readonly int gpsN,cameraN;
   double gm,rw,work,load,priorRate;
   readonly double start;
   int n;
   internal readonly double[] queue=new double[6];
   internal double phase,rate,temperature;
   static int Period(double sec){
     if(sec<.02||Math.Abs(sec*50-Math.Round(sec*50))>1e-6)throw new InvalidDataException("Sampling period needs 20 ms ticks");
     return (int)Math.Round(sec*50);
   }
   internal Timing12(Settings g){
     freq=new Noise(g.seed,72);traffic=new Noise(g.seed,73);labels=new Noise(g.seed,74);
     nominal=g.Get("clock_drift_ppm",-200,200)*1e-6;tc=g.Get("clock_temp_ppm_K",-100,100)*1e-6;
     sigma=g.Get("clock_gm_ppm",0,50)*1e-6;tau=g.Get("clock_gm_tau_s",.02,86400);
     walk=g.Get("clock_walk_ppb_sqrt_s",0,100)*1e-9;
     start=g.Get("clock_offset_ms",-500,500)*1e-3;
     jitter=g.Get("clock_jitter_ms",0,10)*1e-3;biases=g.Set("channel_bias_us",6,-5e5,5e5);
     lineRate=g.Get("bus_Mbps",.01,1e4)*1e6;
     bytes=g.Set("bus_packet_B",6,0,2e7);
     meanBusy=g.Get("bus_background_load",0,.8);busyTau=g.Get("bus_load_tau_s",.02,86400);
     cameraN=Period(g.Get("camera_period_s",.02,3600));gpsN=Period(g.Get("gnss_period_s",.02,3600));
     double seconds=8*(bytes[0]*50+bytes[1]/g.Get("star_period_s",.04,60)+bytes[2]*50/cameraN+bytes[3]*50/gpsN+10*bytes[4]+10*bytes[5])/lineRate;
     if(seconds+meanBusy>=.95)throw new InvalidDataException("Instrument readout exceeds bus capacity");
     Reset();
   }
   internal void Reset(){n=0;phase=start;priorRate=0;work=load=0;gm=freq.N()*sigma;rw=0;}
   void Push(int k,double dt){
     // Reserve contiguous readout slots at the acquisition tick. Extra processing
     // delays are outside this bus. Thermal housekeeping represents the step end.
     double t=8*bytes[k]/lineRate;
     if(k==5)work=Math.Max(work,dt);
     work+=t;queue[k]=Math.Max(0,work-(k==5?dt:0));
     if(work>1.5)throw new InvalidOperationException("Instrument FIFO beyond supported length");
   }
   internal void Tick(double dt,double temp,bool star,bool mag,bool powered,bool gps){
     if(n>0){
       phase+=priorRate*dt;
       double a=Math.Exp(-dt/tau);
       gm=a*gm+sigma*Math.Sqrt(1-a*a)*freq.N();
       rw+=walk*Math.Sqrt(dt)*freq.N();
     }
     temperature=temp;rate=nominal+tc*(temp-293.15)+gm+rw;priorRate=rate;
     double b=Math.Exp(-dt/busyTau);
     load=b*load+Math.Sqrt(1-b*b)*traffic.N();
     double occupied=Math.Min(.92,Math.Max(0,meanBusy*(1+.4*load)));
     work=Math.Max(0,work-dt)+occupied*dt;
     for(int j=0;j<6;j++){queue[j]=0;tagError[j]=jitter*labels.N()+biases[j]*1e-6;}
     if(powered)Push(0,dt);
     if(mag)Push(4,dt);
     if(star)Push(1,dt);
     if(gps&&powered&&n%gpsN==0)Push(3,dt);
     if(powered&&n%cameraN==0)Push(2,dt);
     if(powered&&n%5==0)Push(5,dt);
     n++;
   }
   internal void Append(StringBuilder s){
     Structure.Scalar(s,phase);Structure.Scalar(s,rate);Structure.Scalar(s,gm+rw);Structure.Scalar(s,work);
     for(int j=0;j<6;j++){Structure.Scalar(s,queue[j]);Structure.Scalar(s,tagError[j]);}
   }
 }
 internal sealed class Gyro12 {
   readonly Vector3d arm,kG,quad,vre;
   readonly double bandwidth;
   Vector3d old,filtered;
   bool ready;
   internal Vector3d acceleration,error;
   internal Gyro12(Settings g){
     arm=g.V("gyro_center_B_m",-.1,.1)-g.com;
     kG=g.V("gyro_g_urad_s_g",-5000,5000)*(1e-6/9.80665);
     quad=g.V("gyro_rate_quadratic_ppm",-5000,5000)*(1e-6/g.Get("gyro_fullscale_deg_s",.01,1000)*180/Math.PI);
     vre=g.V("gyro_rectification_s",-.1,.1);
     bandwidth=g.Get("gyro_filter_Hz",.05,25);
   }
   internal Vector3d Sample(double dt,Vector3d omega,Vector3d inFrame,Vector3d vibrationRate,Vector3d nonGravity,Att mounting){
     Vector3d alpha=ready?(omega-old)/dt:Vector3d.zero;old=omega;
     acceleration=mounting.Inverse.R(nonGravity+Vector3d.Cross(alpha,arm)+Vector3d.Cross(omega,Vector3d.Cross(omega,arm)));
     var r=mounting.Inverse.R(inFrame);var v=mounting.Inverse.R(vibrationRate);
     error=new Vector3d(kG.x*acceleration.x+quad.x*r.x*Math.Abs(r.x)+vre.x*v.x*v.x,
       kG.y*acceleration.y+quad.y*r.y*Math.Abs(r.y)+vre.y*v.y*v.y,
       kG.z*acceleration.z+quad.z*r.z*Math.Abs(r.z)+vre.z*v.z*v.z);
     // Body-rate and vibration averages enter the same low-pass before intrinsic gyro white noise/quantization.
     filtered+=(r+error-filtered)*(ready?1-Math.Exp(-2*Math.PI*bandwidth*dt):1);
     ready=true;return filtered;
   }
 }
}

