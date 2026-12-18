/* Local adapter for selected unmodified functions of Eric Stoneking's 42,
   NASA GSC-16720-1, commit df4fbdf5bf75557a06b9dd3aeb8693b98392e334.
   See upstream/License. No independent 42 orbital integrator is used here.
   Caller owns rigid dynamics, time, energy, SI frames, exposure & sensor pipeline.
   One active 2U per process. KSP's physics thread owns this module. */
#define DECLARE_GLOBALS
#include "42.h"
#define API __declspec(dllexport) __attribute__((externally_visible))
extern void WhlModel(struct WhlType *,struct SCType *);
extern void MTBModel(struct MTBType *,double *);
extern void GyroModel(struct SCType *);
extern void StarTrackerModel(struct SCType *);
extern void MagnetometerModel(struct SCType *);

static struct SCType s;
static struct BodyType body;
static struct NodeType node;
static struct OrbitType orbit;
static struct GyroType gy[3];
static struct AcGyroType acg[3];
static struct StarTrackerType star;
static struct AcStarTrackerType acs;
static struct MagnetometerType tam[3];
static struct AcMagnetometerType actam[3];
static struct RandomProcessType *mag_rng;
static struct WhlType w[3];
static struct WhlHarmType line[3][3];
static double flex[3],rate[3],freq,damp,modalJ,lever,dwell;
typedef struct {
  double width,tail[3],tail2[3],mean[3],rms[3];
  int ready;
} OpticalWindow;
static OpticalWindow camWin,starWin;
static int centred;
typedef struct {
  int enabled;
  double axis[3],freq,damp,J,primary[3],secondary[3];
  double q,dq,sensors[10];
} FlexibleAssembly;
static FlexibleAssembly assembly;
static double bias,whiteNoise,biasTau,tempCoef,gain,maxRate;
static int jitter;
static double bound(double x,double y){return fmin(y,fmax(-y,x));}
static double len(const double *v){return sqrt(v[0]*v[0]+v[1]*v[1]+v[2]*v[2]);}

API int vleo42_setup(int seed,const double *p,int size){
  if(!p||size!=36||seed<1)return 1;
  for(int i=0;i<size;i++)if(!isfinite(p[i]))return 2;
  if(p[0]<=0||p[1]<=0||p[2]<=0||p[7]<=0||p[8]<=0||p[17]<=0||p[20]<=0||p[23]<=0||p[25]<=0||p[28]<=0)return 3;
  if(p[3]&&p[4]<=0)return 4;
  if(RNG)DestroyRandomProcess(RNG);
  RNG=CreateRandomProcess(seed);
  if(mag_rng)DestroyRandomProcess(mag_rng);
  mag_rng=CreateRandomProcess(1+(seed^0x3561c87)%2147483645);
  Pi=acos(-1.0);TwoPi=2*Pi;D2R=Pi/180;R2D=1/D2R;
  memset(&s,0,sizeof s);memset(&body,0,sizeof body);memset(&node,0,sizeof node);
  memset(&star,0,sizeof star);memset(gy,0,sizeof gy);memset(w,0,sizeof w);
  memset(flex,0,sizeof flex);memset(rate,0,sizeof rate);centred=0;
  memset(&assembly,0,sizeof assembly);memset(line,0,sizeof line);
  memset(acg,0,sizeof acg);memset(&acs,0,sizeof acs);
  s.B=&body;body.Node=&node;node.qb[3]=1;body.qn[3]=1;
  s.Ngyro=3;s.Gyro=gy;s.AC.Gyro=acg;
  memset(tam,0,sizeof tam);memset(actam,0,sizeof actam);
  s.Nmag=3;s.MAG=tam;s.AC.MAG=actam;
  s.Nst=1;s.ST=&star;s.AC.ST=&acs;
  s.WhlDragActive=(p[3]!=0);jitter=(p[10]!=0);
  s.Whl=w;s.Nw=3;
  freq=TwoPi*p[16];damp=p[17];modalJ=p[18];lever=p[19];dwell=p[20]*.001;
  whiteNoise=1e-6*p[21];bias=1e-6*p[22];biasTau=p[23];tempCoef=1e-6*p[24];
  gain=1+1e-6*p[26];maxRate=p[27]*D2R;
  Orb=&orbit;orbit.World=EARTH;star.qb[3]=1;star.MaxCounter=1;star.BoreAxis=2;
  star.CosSunExclAng=cos(p[29]*D2R);star.EarthExclAng=p[30]*D2R;star.MoonExclAng=p[31]*D2R;
  if(fabs(len(p+32)-1)>1.e-5||p[18]<1.e-8)return 5;
  for(int i=0;i<3;i++){
    body.CN[i][i]=1;star.CB[2][i]=p[32+i];
    gy[i].MaxCounter=1;gy[i].Axis[i]=1;gy[i].MaxRate=maxRate;gy[i].Scale=gain;
    gy[i].Quant=p[25]*1e-6;gy[i].Bias=bias*GaussianRandom(RNG);
    struct WhlType *h=&w[i];
    h->Tmax=p[0];h->Hmax=p[1];h->J=p[1]/(p[2]*Pi/30);
    h->A[i]=1;h->Uaxis[(i+1)%3]=1;h->Vaxis[(i+2)%3]=1;
    h->CoulCoef=1.e-6*p[4];h->StribeckCoef=1.e-6*p[5];h->ViscCoef=p[6];
    h->StribeckZone=p[7];h->LugreSpringCoef=p[8];h->LugreDampCoef=p[9];h->LugreDampZone=p[7];
    h->LatFreq=TwoPi*p[13];h->RockFreq=TwoPi*p[14];h->LatDamp=h->RockDamp=p[15];h->gamma=p[35];
    h->NumHarm=1;h->Harm=line[i];line[i][0].n=1;line[i][0].Ks=p[11];line[i][0].Kd=p[12];
    h->Ang=i*TwoPi/3;
  }
  return 0;
}
/* Configure after vleo42_setup, vleo42_axes and vleo42_windows. Preserve the v11
   single-order ABI when this entry point is not called. Order coefficients
   in 42 multiply (n*Omega)^2, so divide low-speed amplitude ratios by n^2. */
API int vleo42_structure(const double *p,int count){
  if(!p||count!=17||!centred||assembly.enabled)return 1;
  for(int k=0;k<count;k++)if(!isfinite(p[k]))return 2;
  double norm=len(p+9);
  if(norm<1e-6||!(p[6]>=1&&p[6]<=950&&p[7]>0&&p[7]<1&&p[8]>=1e-8))return 3;
  for(int k=0;k<4;k++)if(p[k]<0||p[k]>2)return 4;
  for(int i=0;i<3;i++){
    w[i].NumHarm=3;
    for(int n=2;n<=3;n++){
      struct WhlHarmType *harm=&line[i][n-1];
      harm->n=n;harm->phase=p[n+2]/n;
      harm->Ks=line[i][0].Ks*p[2*(n-2)]/(n*n);
      harm->Kd=line[i][0].Kd*p[2*(n-2)+1]/(n*n);
    }
    assembly.axis[i]=p[i+9]/norm;
    assembly.primary[i]=i==0?1:p[11+i];
    assembly.secondary[i]=p[14+i];
  }
  assembly.freq=TwoPi*p[6];assembly.damp=p[7];assembly.J=p[8];assembly.enabled=1;
  return 0;
}
API int vleo42_structure_state(double *out,int count){
  if(!out||count!=10||!assembly.enabled)return 1;
  memcpy(out,assembly.sensors,sizeof assembly.sensors);
  return 0;
}
API int vleo42_star_bore(const double *axis){
  if(!axis||!(fabs(len(axis)-1)<1.e-6))return 1;
  memcpy(star.CB[2],axis,3*sizeof(double));
  return 0;
}
/* One row per positive wheel axis in body B. Preserve the nominal phase
   convention by projecting the next cardinal direction onto the rotor plane. */
API int vleo42_axes(const double *xyz){
  if(!xyz)return 1;
  for(int i=0;i<3;i++){
    struct WhlType *wh=&w[i];
    const double *a=xyz+3*i;
    double norm=len(a);
    if(!(norm>.98&&norm<1.02))return 2;
    for(int j=0;j<3;j++)wh->A[j]=a[j]/norm;
    int next=(i+1)%3;
    if(fabs(wh->A[next])>.97)next=(i+2)%3;
    for(int j=0;j<3;j++)wh->Uaxis[j]=(next==j)-wh->A[j]*wh->A[next];
    norm=len(wh->Uaxis);
    for(int j=0;j<3;j++)wh->Uaxis[j]/=norm;
    for(int j=0;j<3;j++)wh->Vaxis[j]=wh->A[(j+1)%3]*wh->Uaxis[(j+2)%3]-wh->A[(j+2)%3]*wh->Uaxis[(j+1)%3];
  }
  return 0;
}
/* GyroModel uses the 42 node rate, Gauss-Markov bias and integrated-angle counts.
   Rates are in B. A small temperature contribution is added at the sensor input. */
API int vleo42_imu(double dt,double temperature,const double *omega,double *out){
  if(!(dt>0&&dt<.1&&RNG&&omega&&out))return 1;
  for(int i=0;i<3;i++){
    struct GyroType *g=&gy[i];g->SampleTime=dt;g->CorrCoef=exp(-dt/biasTau);
    g->BiasStabCoef=bias*sqrt(1-g->CorrCoef*g->CorrCoef);
    g->ARWCoef=whiteNoise/sqrt(dt);
    node.AngVelB[i]=omega[i]+(temperature-293.15)*tempCoef*(i==1?-1:1);
    /* Stay within 32-bit counts on Windows even for long slews. */
    if(fabs(g->Angle/g->Quant)>100000000)g->Angle-=trunc(g->Angle/g->Quant)*g->Quant;
  }
  GyroModel(&s);
  for(int i=0;i<3;i++){
    out[i]=gy[i].MeasRate;out[i+3]=gy[i].Bias;
    if(!isfinite(out[i]))return 2;
  }
  return 0;
}
/* Noise has its own RNG. 42 rounds with a positive half count before an integer
   truncation. Quantize magnitudes and restore polarity to avoid a bias at B<0. */
API int vleo42_tam(const double *b,const double *scale,double rms,double limit,double quant,double *out){
  if(!b || !scale || !out || !mag_rng || !(rms>=0&&limit>quant&&quant>=1.e-13&&limit/quant<1.e9))return -1;
  double sign[3];int flags=0;
  for(int i=0;i<3;i++){
     if(!isfinite(b[i])||!(scale[i]>0&&scale[i]<2))return -2;
     double value=b[i]+GaussianRandom(mag_rng)*rms;
     sign[i]=(value>=0)?1:-1;
     s.bvb[i]=fabs(value);
     tam[i].Scale=scale[i];tam[i].Axis[i]=1;tam[i].MaxCounter=1;
     tam[i].Noise=0;tam[i].Saturation=limit;tam[i].Quant=quant;
     if(fabs(value)*scale[i]>=limit)flags|=1<<i;
  }
  struct RandomProcessType *save=RNG;
  RNG=mag_rng;
  MagnetometerModel(&s);
  RNG=save;
  for(int i=0;i<3;i++)out[i]=sign[i]*actam[i].Field;
  return flags;
}
/* The 42 simulator is given a frame instantaneously coincident with B.
   No synthetic attitude is fed to KSP: only the geometric validity is returned.
   Seeded noise and the observation delay are applied by the managed adapter. */
API int vleo42_star(const double *in,double *angles){
  if(!in||!angles||in[9]<=in[10]||in[11]<=in[12])return -1;
  World[EARTH].rad=in[10];World[LUNA].rad=in[12];
  double u=0,e=0,m=0;
  for(int i=0;i<3;i++){
    s.svb[i]=in[i];s.CLN[2][i]=in[3+i];s.PosN[i]=-in[9]*in[3+i];
    World[LUNA].eph.PosN[i]=s.PosN[i]+in[11]*in[6+i];
    u+=star.CB[2][i]*in[i];e+=star.CB[2][i]*in[3+i];m+=star.CB[2][i]*in[6+i];
  }
  StarTrackerModel(&s);
  angles[0]=acos(bound(u,1))*R2D;angles[1]=(acos(bound(e,1))-asin(in[10]/in[9]))*R2D;
  angles[2]=(acos(bound(m,1))-asin(in[12]/in[11]))*R2D;
  return star.Valid?1:0;
}
/* dot H is opposite the torque on the bus. Motor is capped before friction.
   42's WhlModel applies LuGre friction and its own torque & momentum checks.
   Final partial step enforces exact saturation without injecting momentum. */
static int drive(double dt,int active,const double *H,const double *demand,const double *mB,const double *B,double *out,int direct){
  if(!(dt>0&&dt<.1&&H&&demand&&B&&mB&&out))return -1;
  int flags=0;
  DTSIM=dt;
  for(int i=0;i<3;i++){
    struct WhlType *a=&w[i];
    a->H=H[i];a->w=H[i]/a->J;
    double ff=s.WhlDragActive?.9*(a->ViscCoef*a->w+a->CoulCoef*tanh(a->w/a->StribeckZone)):0;
    double motor=active?(direct?demand[i]:-demand[i]+ff):0;
    if(fabs(motor)>a->Tmax)flags|=1;
    a->Tcmd=bound(motor,a->Tmax);
    if(s.WhlDragActive==0)a->FricTrq=0;
    WhlModel(a,&s);
    if(fabs(a->Tcmd+a->FricTrq)>a->Tmax)flags|=1;
    if((a->H>=a->Hmax&&a->Tcmd+a->FricTrq>0)||(a->H<=-a->Hmax&&a->Tcmd+a->FricTrq<0))flags|=2;
    double h1=H[i]+a->Trq*dt;
    if(fabs(h1)>a->Hmax){flags|=2;a->Trq=(bound(h1,a->Hmax)-H[i])/dt;}
    out[i]=-a->Trq;
    out[3+i]=a->FricTrq;
    double actual=active?bound(a->Trq-a->FricTrq,a->Tmax):0;
    if(direct==2){
      /* A speed or reaction limit can reduce the applied current but cannot
         create reverse motor current. Record the remaining contact reaction. */
      actual=fmax(fmin(a->Tcmd,0.),fmin(fmax(a->Tcmd,0.),actual));
      out[15+i]=a->Trq-actual-a->FricTrq;
      if(fabs(out[15+i])>1e-14)flags|=8;
    }
    out[6+i]=actual;
    out[9+i]=a->w;
    out[12+i]=0;
  }
  if(active)for(int i=0;i<3;i++){
    struct MTBType rod={0};
    rod.A[i]=1;rod.Mcmd=mB[i];rod.Mmax=.2;
    MTBModel(&rod,(double*)B);
    for(int j=0;j<3;j++)out[12+j]+=rod.Trq[j];
  }
  return flags;
}
API int vleo42_drive(double dt,int active,const double *H,const double *demand,const double *mB,const double *B,double *out){
  return drive(dt,active,H,demand,mB,B,out,0);
}
/* Explicit rotor motor torque from the bounded current servo. Friction acts once. */
API int vleo42_motor(double dt,int active,const double *H,const double *motor,const double *mB,const double *B,double *out){
  return drive(dt,active,H,motor,mB,B,out,1);
}
API int vleo42_limited_motor(double dt,int active,const double *H,const double *motor,const double *mB,const double *B,double *out,int count){
  if(count!=18)return -2;
  return drive(dt,active,H,motor,mB,B,out,2);
}
/* Exposure centred at the current pose. Integrate the trailing half of the
   preceding interval plus the leading half of this one, retaining substeps.
   Star/optical readout delay must be greater than half the exposure time. */
API int vleo42_windows(double star_ms){
  if(!(star_ms>0&&star_ms<=20&&dwell>0&&dwell<=.02000001))return 1;
  memset(&camWin,0,sizeof camWin);memset(&starWin,0,sizeof starWin);
  camWin.width=dwell;starWin.width=star_ms*.001;centred=1;
  return 0;
}
static void integrate_window(OpticalWindow *a,int i,double x0,double x1,double l,double h,double dt){
  double w=.5*a->width;
  if(l==0){
    a->mean[i]=a->ready?a->tail[i]:x0*w;
    a->rms[i]=a->ready?a->tail2[i]:x0*x0*w;
    a->tail[i]=a->tail2[i]=0;
  }
  double head=fmin(h,w-l);
  if(head>0){
    double v=x0+(x1-x0)*(head/h);
    a->mean[i]+=.5*head*(x0+v);
    a->rms[i]+=head*(x0*x0+x0*v+v*v)/3;
  }
  double tail=fmin(h,l+h-dt+w);
  if(tail>0){
    double u=x1+(x0-x1)*(tail/h);
    a->tail[i]+=.5*tail*(u+x1);
    a->tail2[i]+=tail*(u*u+u*x1+x1*x1)/3;
  }
}
static void finish_window(OpticalWindow *a){
  for(int i=0;i<3;i++){
    a->mean[i]/=a->width;
    a->rms[i]=sqrt(fmax(0,a->rms[i]/a->width-a->mean[i]*a->mean[i]));
  }
  a->ready=1;
}
API int vleo42_star_window(double *out){
  if(!centred||!out)return 1;
  memcpy(out,starWin.mean,3*sizeof(double));memcpy(out+3,starWin.rms,3*sizeof(double));
  return 0;
}
/* Four-point Gauss-Legendre on a clipped piece of the cubic Hermite
   interpolant. Exact for the interpolant and its square (degrees 3 and 6).
   dx, dy are angular rates multiplied by the complete substep duration. */
static void cubic_moments(double x,double dx,double y,double dy,double l,double r,double h,double *m1,double *m2){
  static const double point[]={-.8611363115940526,-.3399810435848563,.3399810435848563,.8611363115940526};
  static const double weight[]={.3478548451374539,.6521451548625461,.6521451548625461,.3478548451374539};
  double a=2*(x-y)+dx+dy,b=3*(y-x)-2*dx-dy;
  for(int j=0;j<4;j++){
    double z=.5*((r+l)+(r-l)*point[j]),v=x+z*(dx+z*(b+z*a));
    double wt=.5*(r-l)*h*weight[j];
    *m1+=wt*v;*m2+=wt*v*v;
  }
}
static void modal_window(OpticalWindow *win,int i,double x,double dx,double y,double dy,int k,int n,double h){
  double w=.5*win->width;
  if(k==0){
    win->mean[i]=win->ready?win->tail[i]:w*x;
    win->rms[i]=win->ready?win->tail2[i]:w*x*x;
    win->tail[i]=win->tail2[i]=0;
  }
  double head=w/h-k,tail=w/h-(n-1-k);
  if(head>0)cubic_moments(x,h*dx,y,h*dy,0,fmin(1,head),h,&win->mean[i],&win->rms[i]);
  if(tail>0)cubic_moments(x,h*dx,y,h*dy,fmax(0,1-tail),1,h,&win->tail[i],&win->tail2[i]);
}
typedef struct {double ec,es,b,om2,compliance;} Transition;
static Transition oscillator(double h,double omega,double zeta,double J){
  double wd=omega*sqrt(1-zeta*zeta),b=zeta*omega,decay=exp(-b*h);
  Transition t={decay*cos(wd*h),decay*sin(wd*h)/wd,b,omega*omega,1/(J*omega*omega)};
  return t;
}
static void modal_step(Transition t,double torque,double *q,double *qd){
  double eq=torque*t.compliance,x=*q-eq,v=*qd;
  *q=eq+t.ec*x+t.es*(v+t.b*x);
  *qd=t.ec*v-t.es*(t.b*v+t.om2*x);
}
/* The second mode is a signed support rotation along a specified direction.
   Modal forcing is the corresponding projection of the same wheel load.
   Combine modes before exposure integration, preserving cross-covariance. */
static int structure_flex(double dt,const double *h0,const double *h1,double *out){
  FlexibleAssembly *a=&assembly;
  if(!centred||camWin.width>dt+1e-7||starWin.width>dt+1e-7)return 3;
  if(!jitter){
    memset(out,0,12*sizeof(double));memset(a->sensors,0,sizeof a->sensors);return 0;
  }
  double highest=fmax(freq,a->freq)/TwoPi;
  for(int i=0;i<3;i++){
    double peak=fmax(fabs(h0[i]),fabs(h1[i]));
    if(!isfinite(h0[i]+h1[i])||peak>w[i].Hmax*1.00001)return 4;
    highest=fmax(highest,3*peak/(TwoPi*w[i].J));
  }
  /* Both signs of spin meet 42's ten-samples-per-harmonic criterion. */
  int n=(int)ceil(dt*fmax(8000,16*highest));
  double h=dt/n;
  Transition u=oscillator(h,freq,damp,modalJ),v=oscillator(h,a->freq,a->damp,a->J);
  DTSIM=h;
  double sum=0;
  for(int k=0;k<n;k++){
    double torque[3]={0};
    for(int i=0;i<3;i++){
      struct WhlType *p=&w[i];
      double delta=(h1[i]-h0[i])/(n*p->J);
      p->w=h0[i]/p->J+(k+.5)*delta;
      /* Exact angular phase of a linear speed ramp at midpoint and end. */
      double phase=p->Ang;
      p->Ang=phase+h*(.5*p->w-.125*delta);
      WheelJitter(p,&s);
      for(int j=0;j<3;j++){
        int y=(j+1)%3,z=(j+2)%3;
        torque[j]+=p->JitTrq[j]+lever*(p->A[y]*p->JitFrc[z]-p->A[z]*p->JitFrc[y]);
      }
      p->Ang=fmod(phase+h*p->w,TwoPi);
    }
    double projected=0;
    for(int i=0;i<3;i++){projected+=torque[i]*a->axis[i];sum+=torque[i]*torque[i];}
    double q=a->q,dq=a->dq;
    modal_step(v,projected,&a->q,&a->dq);
    for(int i=0;i<3;i++){
      double x=flex[i],dx=rate[i];
      modal_step(u,torque[i],&flex[i],&rate[i]);
      for(int j=0;j<3;j++){
        double r=a->primary[j],b=a->secondary[j]*a->axis[i];
        double y=r*flex[i]+b*a->q,dy=r*rate[i]+b*a->dq;
        if(j<2)modal_window(j?&starWin:&camWin,i,r*x+b*q,r*dx+b*dq,y,dy,k,n,h);
        if(j==0){out[i]=y;out[i+3]=dy;}
        else a->sensors[(j-1)*3+i]=y;
      }
    }
  }
  finish_window(&camWin);finish_window(&starWin);
  memcpy(out+6,camWin.mean,3*sizeof(double));memcpy(out+9,camWin.rms,3*sizeof(double));
  a->sensors[6]=a->q;a->sensors[7]=a->dq;a->sensors[8]=sqrt(sum/n);a->sensors[9]=n;
  for(int i=0;i<12;i++)if(!isfinite(out[i]))return 2;
  for(int i=0;i<10;i++)if(!isfinite(a->sensors[i]))return 2;
  return 0;
}
/* Wheels act on an isotropic damped optical support, not a spurious external
   spacecraft force. Substep the actual 42 WheelJitter response at >=4 kHz.
   Exact transition for oscillators subject to piecewise constant generalized torque.
   Exposure mean and variance use the trailing exposure within this physics interval. */
API int vleo42_flex(double dt,const double *H0,const double *H1,double *out){
  if(!(dt>0&&dt<.1&&H0&&H1&&out))return 1;
  if(assembly.enabled)return structure_flex(dt,H0,H1,out);
  int n=(int)ceil(dt*4000.0);
  double h=dt/n,wd=freq*sqrt(1-damp*damp),b=damp*freq;
  double ec=exp(-b*h)*cos(wd*h),es=exp(-b*h)*sin(wd*h)/wd;
  double mean[3]={0},ss[3]={0},duration=0;
  DTSIM=h;
  if(!jitter){memset(out,0,12*sizeof(*out));return 0;}
  if(centred&&(camWin.width>dt+1e-7||starWin.width>dt+1e-7))return 3;
  for(int k=0;k<n;k++){
    double torq[3]={0};
    for(int i=0;i<3;i++){
      struct WhlType *a=&w[i];
      a->w=(H0[i]+(H1[i]-H0[i])*(k+.5)/n)/a->J;
      a->Ang+=h*.5*a->w;
      WheelJitter(a,&s);
      for(int j=0;j<3;j++)torq[j]+=a->JitTrq[j]+lever*(a->A[(j+1)%3]*a->JitFrc[(j+2)%3]-a->A[(j+2)%3]*a->JitFrc[(j+1)%3]);
      a->Ang=fmod(a->Ang+h*.5*a->w,TwoPi);
    }
    double wt=fmax(0,fmin(h,dwell-(n-1-k)*h));
    duration+=wt;
    for(int i=0;i<3;i++){
      double eq=torq[i]/(modalJ*freq*freq),x=flex[i]-eq,v=rate[i];
      double x1=eq+ec*x+es*(v+b*x),v1=ec*v-es*(b*v+freq*freq*x);
      double mid=.5*(x1+flex[i]),diff=x1-flex[i];
      mean[i]+=mid*wt;ss[i]+=(mid*mid+diff*diff/12)*wt;
      if(centred){
        integrate_window(&camWin,i,flex[i],x1,k*h,h,dt);
        integrate_window(&starWin,i,flex[i],x1,k*h,h,dt);
      }
      flex[i]=x1;rate[i]=v1;
    }
  }
  if(centred){finish_window(&camWin);finish_window(&starWin);}
  for(int i=0;i<3;i++){
    out[i]=flex[i];out[i+3]=rate[i];out[i+6]=centred?camWin.mean[i]:mean[i]/duration;
    out[i+9]=centred?camWin.rms[i]:sqrt(fmax(0,ss[i]/duration-out[i+6]*out[i+6]));
    if(!isfinite(out[i]+out[i+9]))return 2;
  }
  return 0;
}
