using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
namespace VLEOOrbitLab {
 // Modes 0..2 receive carrier torques in B. Mode 3 receives rotor voltages in
 // individual wheel coordinates. The wheel frame need not be orthogonal.
 internal sealed class Actuation {
   readonly Vector3d X,Y,Z,rx,ry,rz;
   readonly bool ideal;
   readonly double lag,step,dead,kt,res,amps,pwm,eff,idle,soft,stop,visc,coul,zone,limit,wPerH,rodMax,delay;
   readonly double[] end=new double[3];
   readonly double[] variance=new double[3];
   internal readonly bool electrical;
   readonly double inductance,slew;
   readonly Coil[] winding={new Coil(),new Coil(),new Coil()};
   double stepSeconds,initialJ;
   internal double inductiveJ,inductiveW,dumpW,terminalW,midAdjustW,brakeW,copperW;
   internal Vector3d voltageRequest;
   internal const string Header12=",motor_rl,motor_request_x_V,motor_request_y_V,motor_request_z_V,"+
     "motor_applied_x_V,motor_applied_y_V,motor_applied_z_V,motor_start_x_A,motor_start_y_A,motor_start_z_A,"+
     "motor_end_x_A,motor_end_y_A,motor_end_z_A,motor_di_x_Aps,motor_di_y_Aps,motor_di_z_Aps,"+
     "motor_inductive_J,motor_inductive_W,motor_dump_W,motor_terminal_W,motor_mid_adjust_W,motor_brake_W,motor_copper_W";
   static void Append(StringBuilder s,double x){s.Append(',').Append(x.ToString("R",Lab.CI));}
   internal void Append12(StringBuilder s){
     Append(s,electrical?1:0);
     Append(s,voltageRequest.x);Append(s,voltageRequest.y);Append(s,voltageRequest.z);
     for(int i=0;i<3;i++)Append(s,winding[i].applied);
     for(int i=0;i<3;i++)Append(s,winding[i].start);
     for(int i=0;i<3;i++)Append(s,winding[i].amp);
     for(int i=0;i<3;i++)Append(s,winding[i].peak);
     Append(s,inductiveJ);Append(s,inductiveW);Append(s,dumpW);Append(s,terminalW);
     Append(s,midAdjustW);Append(s,brakeW);Append(s,copperW);
   }
   struct Request {
     internal int issued,due,frame,mode;
     internal Vector3d force,rod;
   }
   readonly Queue<Request> orders=new Queue<Request>();
   Request applied=new Request{issued=-1,frame=-1};
   internal Vector3d wheelRequest,rodRequest,target,mean,current,rmsCurrent;
   internal double fraction,rail,age;
   internal int mask;
   internal int frame{get{return applied.frame;}}
   internal int mode{get{return applied.mode;}}
   internal Actuation(Settings g,double torque,double h,double rpm,double rod){
     X=Axis(g,"x");Y=Axis(g,"y");Z=Axis(g,"z");
     double det=Vector3d.Dot(X,Vector3d.Cross(Y,Z));
     if(det<.5)throw new InvalidDataException("Wheel triad must be right-handed and well conditioned");
     rx=Vector3d.Cross(Y,Z)/det;ry=Vector3d.Cross(Z,X)/det;rz=Vector3d.Cross(X,Y)/det;
     ideal=g.rigid;limit=torque;wPerH=rpm*Math.PI/(30*h);rodMax=rod;
     delay=ideal?0:g.Get("command_delay_s",0,1);
     lag=g.Get("motor_tau_s",.00001,1);
     step=g.Get("motor_step_uNm",0,1000)*1e-6;
     dead=g.Get("motor_deadband_uNm",0,1000)*1e-6;
     kt=g.Get("motor_Kt_Nm_A",.0001,.2);
     res=g.Get("motor_R_ohm",.001,200);amps=g.Get("motor_max_A",.0001,10);
     pwm=g.Get("motor_bus_fraction",.01,1);eff=g.Get("motor_efficiency",.01,1);
     idle=g.Get("motor_idle_W",0,5);
     soft=g.Get("motor_soft_K",200,450);stop=g.Get("motor_stop_K",200,460);
     if(stop<=soft)throw new InvalidDataException("Wheel temperature limits out of order");
     if(g.On("wheel_friction")){
       visc=g.Get("viscous_Nms",0,.01);coul=g.Get("coulomb_uNm",0,500)*1e-6;
     }
     zone=g.Get("stribeck_rad_s",.001,500);
     // v11 snapshots have no armature keys. Never silently replace a malformed
     // v12 setting by the legacy mode.
     using(var reader=new StringReader(g.input)){
       string line;
       while((line=reader.ReadLine())!=null){
         int sep=line.IndexOf('=');
         if(sep>0&&line.Substring(0,sep).Trim()=="motor_electrical"){
           double enabled=g.Get("motor_electrical",0,1);
           if(enabled!=0&&enabled!=1)throw new InvalidDataException("Invalid motor_electrical switch");
           electrical=!ideal&&enabled==1;break;
         }
       }
     }
     if(electrical){
       inductance=g.Get("motor_L_H",1e-6,1);
       slew=g.Get("motor_di_max_Aps",.001,1e6);
     }
   }
   static Vector3d Axis(Settings g,string k){
     Vector3d a=g.V("wheel_"+k+"_axis_B",-1,1);
     if(Math.Abs(a.magnitude-1)>.02)throw new InvalidDataException("Bad wheel axis "+k);
     return a.normalized;
   }
   internal Vector3d Body(Vector3d a){return X*a.x+Y*a.y+Z*a.z;}
   internal Vector3d Wheels(Vector3d a){
     return new Vector3d(Vector3d.Dot(a,rx),Vector3d.Dot(a,ry),Vector3d.Dot(a,rz));
   }
   internal void Flush(){
     orders.Clear();applied=new Request{issued=-1,frame=-1};
   }
   internal void Send(int tick,double dt,int source,int type,Vector3d torque,Vector3d rod){
     bool direct=type==3&&electrical;
     bool valid=direct?Math.Abs(torque.x)<=100&&Math.Abs(torque.y)<=100&&Math.Abs(torque.z)<=100:
       type>=0&&type<=2&&torque.sqrMagnitude<=100;
     if(!(valid&&rod.sqrMagnitude<=100&&dt>0&&dt<.1))throw new InvalidDataException("Invalid drive request");
     int n=(int)Math.Ceiling(delay/dt-1e-5);
     orders.Enqueue(new Request{issued=tick,due=tick+n,frame=source,mode=type,force=torque,rod=rod});
   }
   internal void Select(int tick,double dt,bool rodPhase){
     while(orders.Count>0&&orders.Peek().due<=tick)applied=orders.Dequeue();
     age=applied.issued<0?-1:(tick-applied.issued)*dt;mask=0;
     wheelRequest=mode==3?Vector3d.zero:applied.force;
     voltageRequest=mode==3?applied.force:Vector3d.zero;
     rodRequest=applied.rod;
     if(rodRequest.magnitude>rodMax){rodRequest*=rodMax/rodRequest.magnitude;mask|=16;}
     if(!rodPhase&&rodRequest.sqrMagnitude>0){rodRequest=Vector3d.zero;mask|=32;}
   }
   static double Bound(double x,double lo,double hi){return Math.Min(hi,Math.Max(lo,x));}
   double AxisMotor(int i,double u,double w,double dt,out double goal){
     // Signed DC equivalent in SI. Ke = Kt. Braking energy stays in the local drive.
     double raw=-u+.9*(visc*w+coul*Math.Tanh(w/zone));
     if(Math.Abs(raw)<dead){if(raw!=0)mask|=1;raw=0;}
     if(step>0)raw=step*Math.Round(raw/step,MidpointRounding.AwayFromZero);
     double maxCurrent=kt*amps*fraction;
     double hi=Math.Min(limit,maxCurrent),lo=-hi;
     if(Math.Abs(raw)>limit)mask|=2;
     if(Math.Abs(raw)>maxCurrent)mask|=4;
     double vmax=kt*Math.Max(0,rail-kt*w)/res,vmin=-kt*Math.Max(0,rail+kt*w)/res;
     if(raw>vmax||raw<vmin)mask|=8;
     hi=Math.Min(hi,vmax);lo=Math.Max(lo,vmin);
     goal=Bound(raw,lo,hi);
     // Exact mean/end solution to a first-order current-loop response over this step.
     double k=Math.Exp(-dt/lag),diff=Bound(end[i],lo,hi)-goal;
     end[i]=goal+diff*k;
     double f=(1-k)*lag/dt;
     variance[i]=Math.Max(0,diff*diff*(.5*f*(1+k)-f*f));
     return goal+diff*f;
   }
   internal void Begin(bool on,Vector3d h,double dt,double temp,double volts){
     if(!(dt>0&&dt<.1&& !double.IsNaN(temp+volts+h.sqrMagnitude)))throw new InvalidDataException("Invalid motor state");
     fraction=Bound((stop-temp)/(stop-soft),0,1);rail=pwm*Math.Max(0,volts);
     stepSeconds=dt;initialJ=inductiveJ;
     if(fraction<1)mask|=64;
     if(!on){Cut();return;}
     var u=Wheels(wheelRequest);
     if(ideal){mean=target=-u;return;}
     double a,b,c;
     if(electrical){
       mean=new Vector3d(Wound(0,u.x,voltageRequest.x,h.x*wPerH,out a),
                         Wound(1,u.y,voltageRequest.y,h.y*wPerH,out b),
                         Wound(2,u.z,voltageRequest.z,h.z*wPerH,out c));
       target=new Vector3d(a,b,c);
       return;
     }
     mean=new Vector3d(AxisMotor(0,u.x,h.x*wPerH,dt,out a),AxisMotor(1,u.y,h.y*wPerH,dt,out b),AxisMotor(2,u.z,h.z*wPerH,dt,out c));
     target=new Vector3d(a,b,c);
   }
   internal void Cut(){
     Array.Clear(end,0,3);Array.Clear(variance,0,3);target=mean=current=rmsCurrent=Vector3d.zero;mask|=128;
     if(!electrical)return;
     // EPS may retract the entire candidate step after Power(). Only the
     // previous committed magnetic energy is real and can be dissipated here.
     for(int j=0;j<3;j++)winding[j].Off();
     inductiveJ=terminalW=midAdjustW=brakeW=copperW=0;
     dumpW=stepSeconds>0?initialJ/stepSeconds:0;inductiveW=-dumpW;
     if(dumpW>0)mask|=1024;
   }
   double AxisPower(int i,double motor,double omega,out double rmsAmp){
     // If the momentum limiter cuts off a drive, do not retain an unusable current state.
     double asked=i==0?mean.x:i==1?mean.y:mean.z;
     if(Math.Abs(motor-asked)>1e-12){end[i]=motor;variance[i]=0;mask|=256;}
     rmsAmp=Math.Sqrt(motor*motor+variance[i])/kt;
     return idle+(res*rmsAmp*rmsAmp+Math.Max(0,motor*omega))/eff;
   }
   internal double Power(Vector3d motor,Vector3d midH){
     current=motor/kt;
     Vector3d avg=midH*wPerH;
     double a,b,c;
     if(electrical){
       if((mask&128)!=0){current=Vector3d.zero;return 0;}
       terminalW=midAdjustW=brakeW=copperW=inductiveJ=0;
       double startJ=0;
       Reconcile(0,mean.x,motor.x,avg.x,ref startJ,out a);
       Reconcile(1,mean.y,motor.y,avg.y,ref startJ,out b);
       Reconcile(2,mean.z,motor.z,avg.z,ref startJ,out c);
       rmsCurrent=new Vector3d(a,b,c);
       inductiveW=(inductiveJ-initialJ)/stepSeconds;
       dumpW=Math.Max(0,(initialJ-startJ)/stepSeconds);
       if(dumpW>1e-14)mask|=1024;
       // Each axis has its own non-regenerative bridge. Do not use one wheel's
       // braking power as free supply for another.
       return 3*idle+Math.Max(0,terminalW+midAdjustW+brakeW)/eff;
     }
     double draw=AxisPower(0,motor.x,avg.x,out a)+AxisPower(1,motor.y,avg.y,out b)+AxisPower(2,motor.z,avg.z,out c);
     rmsCurrent=new Vector3d(a,b,c);return draw;
   }

   // Integrals accumulated analytically. emf is held at the beginning-of-step
   // rotor speed, which is also what the mechanical model uses for friction.
   sealed class Coil {
     internal double amp,start,emf,peak,applied,charge,squared,work;
     internal void Off(){amp=start=emf=peak=applied=charge=squared=work=0;}
     internal void Begin(double voltage,double i){
       start=amp=i;emf=voltage;peak=applied=charge=squared=work=0;
     }
     // Current ramp under the bridge's slew constraint. Actual terminal
     // voltage is emf+R*i+L*slope; both i and V are linear in time.
     internal void Ramp(double seconds,double next,double L,double R){
       double slope=(next-amp)/seconds;
       double q=.5*seconds*(amp+next);
       double sq=seconds*(amp*amp+amp*next+next*next)/3;
       charge+=q;squared+=sq;
       applied+=(emf+L*slope)*seconds+R*q;
       work+=(emf+L*slope)*q+R*sq;
       peak=Math.Max(peak,Math.Abs(slope));amp=next;
     }
     // Exact constant-voltage RL solution. For small x the averages of
     // 1-exp(-t/tau) and its square require cancellation-free expressions.
     internal void RL(double seconds,double voltage,double goal,double tau){
       double x=seconds/tau,delta=goal-amp,k=Math.Exp(-x);
       double m,s;
       if(x<.001){
         m=x*(.5+x*(-1.0/6+x*(1.0/24-x/120)));
         s=x*x*(1.0/3+x*(-.25+x*(7.0/60-x/24)));
       }else{
         double f=(1-k)/x;
         m=1-f;s=1-.5*(3-k)*f;
       }
       double q=seconds*(amp+delta*m);
       charge+=q;squared+=seconds*(amp*amp+2*amp*delta*m+delta*delta*s);
       applied+=seconds*voltage;work+=voltage*q;
       peak=Math.Max(peak,Math.Abs(delta)/tau);
       amp+=delta*(1-k);
     }
   }
   void Segment(Coil z,double seconds,double demand,double cap){
     double tau=inductance/res;
     double v=Bound(demand,-rail,rail);
     if(v!=demand)mask|=8;
     double steady=(v-z.emf)/res;
     double dir=steady>=z.amp?1:-1,bound=dir*cap;
     // Find events in chronological order: rate-limited ramp, RL transient,
     // and, if reached, constant-current hold at the protection limit.
     double reach=Math.Max(0,dir*(bound-z.amp));
     double run=(Math.Abs(steady-z.amp)-tau*slew)/slew;
     if(run>0&&reach>0){
       double a=Math.Min(seconds,Math.Min(run,reach/slew));
       if(a>0){
         mask|=512;
         double next=a>=reach/slew?bound:z.amp+dir*a*slew;
         z.Ramp(a,next,inductance,res);seconds-=a;
       }
     }
     if(seconds<=0)return;
     if(dir*(bound-z.amp)>0){
       double hit=dir*(steady-bound)>0?tau*Math.Log((steady-z.amp)/(steady-bound)):double.PositiveInfinity;
       double b=Math.Min(seconds,Math.Max(0,hit));
       if(b>0){z.RL(b,v,steady,tau);seconds-=b;}
       if(b>=hit)z.amp=bound;
     }
     if(seconds>0)z.Ramp(seconds,z.amp,inductance,res);
   }
   double Wound(int i,double u,double volts,double omega,out double goal){
     bool direct=mode==3;
     Coil z=winding[i];
     double dt=stepSeconds,emf=kt*omega,cap=Math.Min(limit/kt,amps*fraction);
     double lo=Math.Max(-cap,(-rail-emf)/res),hi=Math.Min(cap,(rail-emf)/res);
     double raw;
     if(direct){
       raw=kt*(Bound(volts,-rail,rail)-emf)/res;
       if(Math.Abs(volts)>rail)mask|=8;
     }else{
       raw=-u+.9*(visc*omega+coul*Math.Tanh(omega/zone));
       if(Math.Abs(raw)<dead){if(raw!=0)mask|=1;raw=0;}
       if(step>0)raw=step*Math.Round(raw/step,MidpointRounding.AwayFromZero);
       if(raw>kt*(rail-emf)/res||raw<kt*(-rail-emf)/res)mask|=8;
     }
     if(Math.Abs(raw)>limit)mask|=2;
     if(Math.Abs(raw)>kt*amps*fraction)mask|=4;
     if(Math.Abs(emf)>rail||cap<=0||rail<=0){
       // Coasting open bridge if the drive cannot safely balance back EMF.
       if(Math.Abs(emf)>rail||rail<=0)mask|=8;
       if(z.amp!=0)mask|=1024;
       z.Off();goal=end[i]=0;return 0;
     }
     goal=kt*Bound(raw/kt,lo,hi);
     // At a shrinking rail a pre-existing current can exceed steady-state
     // headroom and still decay naturally. Discard it only to the extent
     // required to satisfy the current cap and instantaneous slew envelope.
     double lower=Math.Max(-cap,(-rail-emf-inductance*slew)/res);
     double upper=Math.Min( cap,( rail-emf+inductance*slew)/res);
     double start=Bound(z.amp,lower,upper);
     if(start!=z.amp)mask|=1024;
     z.Begin(emf,start);
     if(direct){
       Segment(z,dt,volts,cap);
       end[i]=z.amp*kt; // bumpless return to the torque interface
     }else{
       // motor_tau_s shapes the command only. The physical L/R pole occurs
       // once, in Segment(). Integrate the mean setpoint of each subinterval.
       int n=Math.Max(1,(int)Math.Ceiling(dt/.00025-1e-5));
       double h=dt/n,k=Math.Exp(-h/lag),avg=(1-k)*lag/h;
       double command=Bound(end[i]/kt,lo,hi),desired=goal/kt;
       for(int j=0;j<n;j++){
         double reference=desired+(command-desired)*avg;
         Segment(z,h,emf+res*reference,cap);
         command=desired+(command-desired)*k;
       }
       end[i]=kt*command;
     }
     z.applied/=dt;
     return kt*z.charge/dt;
   }
   void Reconcile(int i,double requested,double motor,double speed,ref double startJ,out double rms){
     Coil z=winding[i];
     double dt=stepSeconds,scale=1;
     // The host applies a signed fraction of the requested rotor impulse
     // at a mechanical stop. Scale the current waveform, including its RMS,
     // and dissipate any excluded initial magnetic energy in the local clamp.
     if(Math.Abs(motor-requested)>1e-16||(motor==0&&requested!=0)){
       if(requested==0||motor/requested < -1e-8||motor/requested>1.00000001)
         throw new InvalidOperationException("Invalid post-limit motor torque");
       scale=Bound(motor/requested,0,1);mask|=256;
       z.start*=scale;z.amp*=scale;z.peak*=scale;
       z.applied=z.emf+scale*(z.applied-z.emf);
       end[i]=z.amp*kt;
     }
     startJ+=.5*inductance*z.start*z.start;
     inductiveJ+=.5*inductance*z.amp*z.amp;
     rms=scale*Math.Sqrt(Math.Max(0,z.squared/dt));
     double power=scale*(scale*z.work+(1-scale)*z.emf*z.charge)/dt;
     double correction=motor*(speed-z.emf/kt);
     copperW+=res*rms*rms;terminalW+=power;midAdjustW+=correction;
     brakeW+=Math.Max(0,-power-correction);
   }
 }
}
