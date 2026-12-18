/* Normalized Cartesian solid harmonics for a small Earth satellite. No Condon-Shortley phase.
   The model excludes the monopole. n=0,1 are ignored. Regular even exactly at a pole.
   Source coefficients are triangular in n,m, interleaved real C and S, fully normalized.
   Independent verification uses complex spherical harmonics with the phase restored. */
#include <math.h>
#include <stdint.h>
#ifdef _WIN32
#define API __declspec(dllexport)
#else
#define API
#endif
#define MAX_N 280
#define COUNT(n) (((n)+1)*((n)+2))
typedef struct {double a,b,c,s;} Term;
static Term model[MAX_N+1][MAX_N+1],base[11][11];
static double sector[MAX_N+1];
static int ready;
API int vleo_geoinit(const double *a, int length) {
  if(!a||length!=COUNT(10)+COUNT(MAX_N))return 1;
  if(fabs(a[6]+.00048416945732)>1e-15||fabs(a[COUNT(10)+6]+.000484165143790815)>1e-15)return 2;
  int i=0;
  for(int set=0;set<2;set++){
    int top=set?MAX_N:10;
    for(int n=0;n<=top;n++)for(int m=0;m<=n;m++){
      Term *q=set?&model[m][n]:&base[m][n];
      q->c=a[i++];q->s=a[i++];
      if(!isfinite(q->c)||!isfinite(q->s)||fabs(q->c)>.01||fabs(q->s)>.01)return 3;
      if(n==m){q->a=q->b=0;continue;}
      q->a=sqrt((4.*n*n-1)/(n*n-m*m));
      q->b=n==m+1?0:sqrt(((n-1.)*(n-1)-m*m)*(2*n+1.)/((n*n-m*m)*(2*n-3.)));
    }
  }
  for(int m=1;m<=MAX_N;m++)sector[m]=m==1?sqrt(3.):sqrt((2.*m+1)/(2.*m));
  ready=1;return 0;
}
/* source 0: RSS native. 1: EGM static. 2: additive tide-only coefficients. */
API int vleo_geo(int source,int level,double x,double y,double z,const double *extra,int count,double *out) {
  if(!ready||!out||level<2||level>MAX_N||source<0||source>2||(source==0&&level>10)||
     (source==2&&(!extra||count<COUNT(level))))return 4;
  const double radius=6378136.3,mu=source?398600441500000.:398600435436096.;
  double r=sqrt(x*x+y*y+z*z);
  if(!(r>6200000. && r<80000000.))return 5;
  double h=radius/r,rad[MAX_N+1];rad[0]=1;
  for(int n=1;n<=level;n++)rad[n]=rad[n-1]*h;
  x/=r;y/=r;z/=r;
  /* Sector terms D_m(x+i y)^m and Cartesian derivatives. Differentiate treating
     normalized coordinates as independent, then project onto the sphere. */
  double re=1,im=0,K=0,U=0,gx=0,gy=0,gz=0;
  for(int m=0;m<=level;m++){
    double dx=0,dy=0;
    if(m){
      double t=sector[m],a=re,b=im;
      dx=m*t*a;dy=m*t*b;
      re=t*(x*a-y*b);im=t*(y*a+x*b);
    }
    double f=1,p=0,df=0,dp=0;
    double u=0,v=0,su=0,sv=0,du=0,dv=0;
    for(int n=m;n<=level;n++){
      const Term *q=source?&model[m][n]:&base[m][n];
      if(n!=m){
        double t=q->a*z*f-q->b*p,dt=q->a*(f+z*df)-q->b*dp;
        p=f;f=t;dp=df;df=dt;
      }
      if(n<2)continue;
      double c=q->c,s=q->s;
      if(source==2){int j=n*(n+1)+2*m;c=extra[j];s=extra[j+1];}
      double a=rad[n]*f,b=rad[n]*df,ac=a*c,as=a*s;
      u+=ac;v+=as;su+=(n+1)*ac;sv+=(n+1)*as;du+=b*c;dv+=b*s;
    }
    K+=su*re+sv*im;U+=u*re+v*im;
    gx+=dx*u+dy*v;gy+=dx*v-dy*u;gz+=du*re+dv*im;
  }
  double proj=K+gx*x+gy*y+gz*z,scale=mu/(r*r);
  out[0]=(gx-x*proj)*scale;out[1]=(gy-y*proj)*scale;out[2]=(gz-z*proj)*scale;out[3]=U*mu/r;
  return !(isfinite(out[0])&&isfinite(out[1])&&isfinite(out[2])&&isfinite(out[3]))?6:0;
}

