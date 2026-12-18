using System;
using System.Runtime.InteropServices;
using System.Text;
namespace VLEOOrbitLab {
 // Environment, instrument and commanded dipole are intentionally three different vectors.
 internal sealed class Magnetic {
   [DllImport("VLEO42_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo42_tam([In]double[] b,[In]double[] scale,double noise,double sat,double quant,[Out]double[] answer);
   readonly double[] b=new double[3],answer=new double[3],scale=new double[3];
   readonly bool realistic,model;
   readonly double noise,limit,quant,delay,maxAge,tau,blank,gate,distance,coefficient;
   readonly Vector3d bias,unit,tc;
   readonly Att offset;
   Vector3d end,pending,previous;
   double deliver=-1,sampledAt=-1,heldAt=-1,last=-1;
   internal Vector3d interference,measurement,reading,command,mean;
   internal bool fresh,sample;
   Vector3d start;
   internal double age=-1,rodPower,supply;
   internal int mask;
   readonly bool platformOn,stormOn;
   readonly double wheelArea,eddyTau;
   readonly Vector3d batteryArea,loadArea,conductance,staticMoment;
   readonly DipoleSource motorSource,epsSource,frameSource;
   Vector3d platform,storm,wheelMoment,epsMoment,eddyMean,eddyEnd,lastExternal,totalMoment;
   double previousUT=double.NaN,dst,eddyEnergy,eddyInput;
   bool stormValid,previousValid;
   internal double eddyHeat;
   struct DipoleSource {
     readonly Vector3d unit;
     readonly double scale;
     internal DipoleSource(Vector3d arm){
       double r=arm.magnitude;
       if(!(r>=.02))throw new ArgumentException("Equivalent magnetic source within 2 cm of magnetometer");
       unit=arm/r;scale=1e-7/(r*r*r);
     }
     internal Vector3d AtSensor(Vector3d m){return scale*(3*Vector3d.Dot(m,unit)*unit-m);}
   }
   internal Magnetic(Settings g){
     realistic=g.realistic&&g.On("magnetometer");model=!g.rigid;
     bias=g.V("tam_bias_nT",-1e5,1e5)*1e-9;
     tc=g.V("tam_temperature_nT_K",-1e3,1e3)*1e-9;
     offset=Att.Turn(g.V("tam_mount_urad",-200000,200000)*1e-6);
     var factors=g.Set("tam_scale_ppm",3,-1e5,1e5);
     for(int i=0;i<3;i++)scale[i]=1+factors[i]*1e-6;
     noise=g.Get("tam_noise_nT",0,5000)*1e-9;
     limit=g.Get("tam_range_uT",1,2000)*1e-6;
     quant=g.Get("tam_quant_nT",.01,1e4)*1e-9;
     delay=g.Get("tam_delay_s",0,.099);maxAge=g.Get("tam_timeout_s",.01,5);
     if(quant>=limit||delay>=maxAge)throw new InvalidOperationException("Invalid magnetometer settings");
     var arm=g.V("rod_to_tam_m",-.3,.3);distance=arm.magnitude;
     if(distance<.02)throw new InvalidOperationException("Magnetometer is too close to point dipole");
     unit=arm/distance;coefficient=1e-7/(distance*distance*distance);
     tau=g.Get("rod_tau_ms",.05,200)*.001;
     blank=g.Get("rod_quiet_s",.1,.9);
     gate=g.Get("tam_blank_Am2",0,.2);
     platformOn=g.On("magnetic_interference");stormOn=g.On("storm_external");
     staticMoment=g.V("remanence_Am2",-.2,.2);
     wheelArea=g.Get("wheel_loop_m2",-.02,.02);
     batteryArea=g.V("battery_loop_B_m2",-.02,.02);loadArea=g.V("load_loop_B_m2",-.02,.02);
     motorSource=new DipoleSource(g.V("motor_to_tam_B_m",-.3,.3));
     epsSource=new DipoleSource(g.V("eps_to_tam_B_m",-.3,.3));
     frameSource=new DipoleSource(g.V("frame_to_tam_B_m",-.3,.3));
     conductance=g.V("eddy_response_B_Am2s_T",0,100);
     eddyTau=.001*g.Get("eddy_time_ms",.05,500);
   }
   // WDC for Geomagnetism, Kyoto. Non-commercial provisional Dst, nT.
   // https://wdc.kugi.kyoto-u.ac.jp/dst_provisional/202405/index.html
   // 2025-01-28 revision. Hourly means assigned to 10:30 ... 15:30 UT.
   static readonly double[] may09={15,17,18,21,21,18},may11={-318,-268,-258,-279,-281,-265};
   static bool IndexAt(double ut,out double value){
     double x=(ut-2314872000.0)/3600+1.5;
     double[] row=may09;
     if(x>24){x-=48;row=may11;}
     if(!(x>=0&&x<=5)){value=0;return false;}
     int i=Math.Min(4,(int)x);
     value=row[i]+(x-i)*(row[i+1]-row[i]);
     return true;
   }
   // Same 2020--2025 IGRF-14 interpolation as vleo_field. North end of the
   // centred dipole axis in Earth-fixed coordinates = -(g11,h11,g10)/norm.
   static Vector3d North(LabFrame f,double ut){
     double t=(ut-2177452800.0)/157852800.0;
     return f.Body((1451.37-41.07*t)*f.ex+(-4653.35+107.85*t)*f.ey+
                   (29403.41-53.41*t)*f.ez).normalized;
   }
   // Each shorted loop obeys tau dm/dt + m = -C dB/dt. C = area^2/R.
   // Use the causal derivative of the external field expressed in B. Local
   // electronics and rods do not drive this reduced eddy-current model.
   static double Ratio(double x,double c){return c>0?x*x/c:0;}
   double SumSquares(Vector3d x){
     return Ratio(x.x,conductance.x)+Ratio(x.y,conductance.y)+Ratio(x.z,conductance.z);
   }
   void Eddy(Vector3d derivative,double dt){
     Vector3d target=new Vector3d(-conductance.x*derivative.x,-conductance.y*derivative.y,-conductance.z*derivative.z);
     double x=dt/eddyTau,k=Math.Exp(-x),f=(1-k)/x;
     Vector3d diff=eddyEnd-target;
     eddyMean=target+f*diff;
     eddyEnd=target+k*diff;
     eddyHeat=SumSquares(eddyMean)+Math.Max(0,.5*f*(1+k)-f*f)*SumSquares(diff);
     eddyEnergy=.5*eddyTau*SumSquares(eddyEnd);
     eddyInput=-Vector3d.Dot(eddyMean,derivative);
   }
   internal Vector3d External(Vector3d main,LabFrame frame,double ut,double dt,bool valid){
     if(!(dt>0&&dt<.1))throw new ArgumentOutOfRangeException("dt");
     dst=0;
     stormValid=stormOn&&valid&&IndexAt(ut,out dst);
     storm=stormValid?North(frame,ut)*(dst*1e-9):Vector3d.zero;
     Vector3d external=main+storm;
     bool continuity=valid&&previousValid&&Math.Abs(ut-previousUT-dt)<1e-4;
     if(!continuity){
       wheelMoment=epsMoment=eddyMean=eddyEnd=Vector3d.zero;
       eddyHeat=eddyEnergy=eddyInput=0;
     }else if(platformOn)Eddy((external-lastExternal)/dt,dt);
     // Sensors sample before this step's control. The previous interval's
     // effective motor and harness currents are the last available values.
     platform=platformOn?(frameSource.AtSensor(staticMoment+eddyEnd)+motorSource.AtSensor(wheelMoment)+
                          epsSource.AtSensor(epsMoment)):Vector3d.zero;
     previousValid=valid;previousUT=ut;lastExternal=external;
     return external;
   }
   internal Vector3d Disturbance(Vector3d permanent,Vector3d external,Vector3d ampsB,double batteryA,double loadW,double volts){
     if(platformOn){
       if(!(loadW>=0&&(volts>0||loadW==0)))throw new ArgumentException("Missing electric load or voltage");
       wheelMoment=wheelArea*ampsB;
       epsMoment=batteryArea*batteryA+loadArea*(loadW>0?loadW/volts:0);
     }
     // Do not cross any source with its own stray field or re-apply the rods.
     totalMoment=permanent+wheelMoment+epsMoment+eddyMean;
     return Vector3d.Cross(totalMoment,external);
   }
   internal void Append(StringBuilder s){
     Structure.Scalar(s,stormValid?1:0);Structure.Scalar(s,dst);Structure.Triple(s,storm);
     Structure.Triple(s,platform);Structure.Triple(s,wheelMoment);Structure.Triple(s,epsMoment);
     Structure.Triple(s,eddyMean);Structure.Triple(s,totalMoment);
     Structure.Scalar(s,eddyHeat);Structure.Scalar(s,eddyEnergy);Structure.Scalar(s,eddyInput);
   }
   internal bool OnPhase(int tick){return (tick%50)*.02>=blank-1e-8;}
   internal void Observe(int tick,Vector3d field,Att estimated,double T,double ut,double dt,bool powered,bool valid,double busDelay=0){
     if(last<0||Math.Abs(ut-last-dt)>1e-4||!powered){
       deliver=heldAt=-1;
       if(last<0||Math.Abs(ut-last-dt)>1e-4)end=Vector3d.zero;
     }
     last=ut;
     interference=model?coefficient*(3*Vector3d.Dot(end,unit)*unit-end):Vector3d.zero;
     sample=tick%5==0;
     if(sample){
       Vector3d raw=offset.Inverse.R(field+interference+platform)+bias+tc*(T-293.15);
       b[0]=raw.x;b[1]=raw.y;b[2]=raw.z;
       int sat=vleo42_tam(b,scale,noise,limit,quant,answer);
       if(sat<0)throw new InvalidOperationException("42 magnetometer");
       measurement=new Vector3d(answer[0],answer[1],answer[2]);
       mask=sat|(end.magnitude>gate?8:0)|(!powered?16:0)|(!valid?32:0);
       if(mask==0){
         // Store acquired field in the estimated inertial frame, rotate back at use.
         pending=estimated.R(measurement);sampledAt=ut;if(busDelay+delay>.099999)throw new InvalidOperationException("Magnetometer transport exceeds a sample");
         deliver=ut+delay+busDelay;
       }
     }
     if(deliver>=0&&ut+1e-5>=deliver){
       previous=pending;heldAt=sampledAt;deliver=-1;
     }
     age=heldAt>=0?ut-heldAt:-1;
     fresh=powered&&valid&&age>=0&&age<=maxAge;
     reading=realistic?(fresh?estimated.Inverse.R(previous):Vector3d.zero):field;
   }
   // Exact integration of first-order dipole transients. Only the interval mean
   // generates torque. Joule power uses the mean square, including switch-off tails.
   internal void Apply(Vector3d target,double dt,bool repeat=false){
     if(repeat)end=start;else start=end;
     command=target;
     if(!model){end=mean=target;supply=rodPower=1.2*mean.sqrMagnitude/.04;return;}
     Vector3d step=end-target;
     double x=dt/tau,k=Math.Exp(-x),f=(1-k)/x;
     mean=target+f*step;
     end=target+k*step;
     if(end.sqrMagnitude<1e-38)end=Vector3d.zero;
     double sq=target.sqrMagnitude+2*f*Vector3d.Dot(target,step)+.5*f*(1+k)*step.sqrMagnitude;
     rodPower=1.2*Math.Max(0,sq)/.04;
     supply=1.2*Math.Max(0,Vector3d.Dot(mean,target))/.04;
   }
 }
}

