using System;
namespace VLEOOrbitLab {
 // Terminal convention: positive battery current supplies the DC link.
 // ElectricCharge is chemical energy, kJ. Keep polarization energy separate.
 // This class has no Unity dependencies. It is also exercised by verify_cell.cs.
 internal sealed class Electric {
   readonly double[] volt;
   readonly double r0,rp,tau,tempK,mppt,rail,imax,icmax,vmin,vmax,floor;
   double seconds,energy,capacity,d,ocEff,rEff,upper,lower,lastUT=double.NaN;
   internal double previous=-1,polar,oc,current,terminal,dcPower,chemical,rcPower,heat,loss,shunt;
   internal double native,baseLoad,available,sun,target,unmet,closure,ohm,storedRC;
   internal int mask;
   internal Electric(double[] curve,double resistance,double branch,double secondsRC,double coefficient,
                      double harvest,double regulator,double discharge,double charge,double low,double high,double baseW,double saved){
     volt=curve;r0=resistance;rp=branch;tau=secondsRC;tempK=coefficient;mppt=harvest;rail=regulator;
     imax=discharge;icmax=charge;vmin=low;vmax=high;floor=baseW;polar=saved;
     if(!(volt.Length>=2&&vmin>0&&vmax>vmin&&imax>0&&icmax>0&&r0>0&&rp>0&&tau>0&&mppt>0&&mppt<=1&&rail>0&&rail<=1))throw new ArgumentException("EPS parameters");
     for(int i=0;i<volt.Length;i++)if(!(volt[i]>=low&&volt[i]<=high&&(i==0||volt[i]>=volt[i-1])))throw new ArgumentException("OCV curve must be increasing within voltage limits");
   }
   internal bool Prepare(double ut,double dt,double ec,double cap,double temperature,double pv,double instruments=0){
     if(!(dt>0&&dt<=.2&&ec>=0&&cap>0&&ec<=cap+1e-8&&pv>=0))throw new ArgumentException("EPS input");
     // Count EC already paid to active native modules ONCE. Rebase after a discontinuity.
     bool continuous=previous>=0&&Math.Abs(ut-lastUT-dt)<1e-4;
     native=continuous?Math.Max(0,(previous-ec)*1000/dt):0;
     seconds=dt;lastUT=ut;capacity=cap;energy=Math.Min(cap,ec+native*dt*.001);
     if(!(instruments>=0&&instruments<=300))throw new ArgumentException("Instrument load");
     baseLoad=Math.Max(floor,native)+instruments;sun=pv;mask=0;
     double f=(volt.Length-1)*energy/cap;
     int idx=Math.Min(volt.Length-2,(int)f);
     oc=volt[idx]+(f-idx)*(volt[idx+1]-volt[idx]);
     ohm=r0*Math.Exp(Math.Max(-1,Math.Min(1,tempK*(293.15-temperature))));
     d=1-Math.Exp(-dt/tau);
     double avg=d*tau/dt; // exact interval-mean polarization with constant current
     ocEff=oc-avg*polar;rEff=ohm+(1-avg)*rp;
     // Constrain both ends of the step and the maximum-power point.
     double endR=ohm+rp*d,endV=oc-(1-d)*polar;
     double discharge=Math.Min((oc-polar-vmin)/ohm,(endV-vmin)/endR);
     double charge=Math.Max((oc-polar-vmax)/ohm,(endV-vmax)/endR);
     upper=Math.Max(0,Math.Min(Math.Min(imax,discharge),Math.Min(.5*ocEff/rEff,energy*1000/(oc*dt))));
     lower=Math.Min(0,Math.Max(Math.Max(-icmax,charge),(energy-cap)*1000/(oc*dt)));
     available=Math.Max(0,(sun*mppt+upper*(ocEff-rEff*upper))*rail);
     return available+1e-10>=baseLoad;
   }
   internal void Finish(double requested){
     if(!(requested>=0))throw new ArgumentException("EPS demand");
     double load=baseLoad+requested;
     // Electronics have priority. Do not send a partially powered wheel command to physics.
     if(baseLoad>available+1e-10){mask|=1;baseLoad=available;}
     if(baseLoad+requested>available+1e-10){mask|=2;requested=0;}
     unmet=Math.Max(0,load-baseLoad-requested);
     double total=baseLoad+requested;
     double p=total/rail-sun*mppt;
     double i=2*p/(ocEff+Math.Sqrt(Math.Max(0,ocEff*ocEff-4*rEff*p)));
     current=Math.Max(lower,Math.Min(upper,i));
     if(i<lower-1e-10)mask|=4;
     terminal=ocEff-rEff*current;
     dcPower=terminal*current;chemical=oc*current;
     double was=polar;
     polar+=d*(current*rp-polar);
     storedRC=.5*(tau/rp)*polar*polar;
     rcPower=.5*(tau/rp)*(polar-was)*(polar+was)/seconds;
     heat=chemical-dcPower-rcPower; // I²R0 and polarization resistor; no entropic or ageing term
     shunt=Math.Max(0,sun*mppt+dcPower-total/rail);
     loss=heat+sun*(1-mppt)+total*(1/rail-1)+shunt;
     target=Math.Min(capacity,Math.Max(0,energy-chemical*seconds*.001));
     closure=sun+chemical-total-loss-rcPower;
     if(!(heat>=-1e-8&&loss>=-1e-8&&Math.Abs(closure)<1e-7&&target>=0&&target<=capacity))throw new InvalidOperationException("EPS balance failed");
     previous=target;
   }
 }
}
