using System;
using System.IO;
using System.Text;
namespace VLEOOrbitLab {
 // One small torsion coordinate relative to the bus. J already includes the
 // locked participant. This module has no point of force application or wheel input.
 internal sealed class FlexBody {
  readonly Settings cfg;
  readonly bool enabled;
  readonly Vector3d axis,inverseAxis;
  readonly double mu,k,c,mass;
  internal double q,rate,energy,heat;
  internal Vector3d h,meanH,torque;
  internal FlexBody(Settings g){
   cfg=g;
   double flag=g.Get("body_flex",0,1);
   if(flag!=0&&flag!=1)throw new InvalidDataException("body_flex must be 0 or 1");
   enabled=flag==1&&!g.rigid;
   if(!enabled)return;
   Vector3d a=g.V("body_flex_axis_B",-1,1);
   if(!(a.sqrMagnitude>1e-12))throw new InvalidDataException("body_flex_axis_B is zero");
   axis=a/a.magnitude;
   mu=g.Get("body_flex_J_kg_m2",1e-12,1);
   double wn=2*Math.PI*g.Get("body_flex_Hz",.01,2000);
   k=wn*wn;
   c=2*wn*g.Get("body_flex_damping",0,2);
   inverseAxis=InverseJ(axis);
   // Schur complement of [ J  mu*a ; mu*a'  mu ]. J must be positive definite.
   mass=1-mu*Vector3d.Dot(axis,inverseAxis);
   if(!(mass>1e-6))throw new InvalidDataException("Flex inertia makes coupled mass matrix singular or indefinite");
  }
  Vector3d InverseJ(Vector3d x){
   Vector3d p=cfg.toBody.Inverse.R(x),d=cfg.principal;
   return cfg.toBody.R(new Vector3d(p.x/d.x,p.y/d.y,p.z/d.z));
  }
  internal void Reset(double displacement=0,double velocity=0){
   q=enabled?displacement:0;rate=enabled?velocity:0;
   h=axis*(mu*rate);energy=.5*mu*(rate*rate+k*q*q);
   torque=meanH=Vector3d.zero;heat=0;
  }
  // exp([[0,1],[-k/mass,-2*b]]*t) = A I + B (M+b I).
  // Real forms cover both signs of the discriminant and its limiting case.
  static void Exponential(double b,double omega2,double time,out double A,out double B){
   double delta=omega2-b*b;
   if(Math.Abs(delta)*time*time<1e-8){
    double u=delta*time*time,e=Math.Exp(-b*time);
    A=e*(1-u*(.5-u/24));B=e*time*(1-u*(1.0/6-u/120));
   }else if(delta>0){
    double wd=Math.Sqrt(delta),e=Math.Exp(-b*time);
    A=e*Math.Cos(wd*time);B=e*Math.Sin(wd*time)/wd;
   }else{
    double wd=Math.Sqrt(-delta);
    double p=b>0?-omega2/(b+wd):-b+wd;
    double m=b>0?-b-wd:omega2/p;
    double high=Math.Exp(p*time),low=Math.Exp(m*time);
    A=.5*(high+low);B=.5*(high-low)/wd;
   }
  }
  static readonly double[] nodes={.1834346424956498,.525532409916329,.7966664774136267,.9602898564975362};
  static readonly double[] weights={.362683783378362,.3137066458778873,.2223810344533745,.1012285362903763};
  // Integrate v^2 on the analytic trajectory. Positive weights avoid a loss
  // of significance when motion is small or gyroscopic terms nearly cancel c.
  double MeanSquareRate(double dt,double b,double omega2,double derivative){
   int n=(int)Math.Ceiling(dt*(Math.Sqrt(omega2)+Math.Abs(b))*2/Math.PI);
   if(n<1||n>4096)throw new InvalidOperationException("Flex mode time scale outside quadrature range");
   double half=.5*dt/n,sum=0;
   for(int i=0;i<n;i++)for(int j=0;j<4;j++)for(int sign=-1;sign<=1;sign+=2){
    double A,B;
    Exponential(b,omega2,half*(2*i+1+sign*nodes[j]),out A,out B);
    double v=A*rate-B*derivative;
    sum+=weights[j]*v*v;
   }
   return sum/(2*n);
  }
  internal Vector3d Reaction(Vector3d omega,Vector3d tauWithoutFlex,double dt){
   if(!enabled)return Vector3d.zero;
   if(!(dt>0&&dt<=1))throw new ArgumentOutOfRangeException("dt");
   // Freeze carrier rate and applied torque over the game step. tauWithoutFlex
   // includes all other applied torque terms but EXCLUDES -omega x J*omega.
   Vector3d drive=tauWithoutFlex-Vector3d.Cross(omega,cfg.J(omega));
   double equilibrium=-Vector3d.Dot(inverseAxis,drive)/k;
   double damping=c-mu*Vector3d.Dot(inverseAxis,Vector3d.Cross(omega,axis));
   double b=.5*damping/mass,omega2=k/mass,x=q-equilibrium;
   double A,B;
   Exponential(b,omega2,dt,out A,out B);
   double derivative=omega2*x+b*rate;
   double endQ=equilibrium+A*x+B*(rate+b*x),endRate=A*rate-B*derivative;
   double dissipation=c==0?0:mu*c*MeanSquareRate(dt,b,omega2,derivative);
   if(!(Math.Abs(endQ)<double.MaxValue&&Math.Abs(endRate)<double.MaxValue&&dissipation>=0&&dissipation<double.MaxValue))
    throw new InvalidOperationException("Non-finite body torsion");
   meanH=axis*(mu*(endQ-q)/dt);
   torque=axis*(-mu*(endRate-rate)/dt)-Vector3d.Cross(omega,meanH);
   q=endQ;rate=endRate;h=axis*(mu*rate);
   energy=.5*mu*(rate*rate+k*q*q);heat=dissipation;
   return torque;
  }
  static void Field(StringBuilder s,double v){
   if(s.Length>0)s.Append(',');
   s.Append(v.ToString("R",Lab.CI));
  }
  static void Vector(StringBuilder s,Vector3d v){Field(s,v.x);Field(s,v.y);Field(s,v.z);}
  internal void Append(StringBuilder s){
   Field(s,q);Field(s,rate);Vector(s,h);Vector(s,meanH);Vector(s,torque);Field(s,energy);Field(s,heat);
  }
 }
}
