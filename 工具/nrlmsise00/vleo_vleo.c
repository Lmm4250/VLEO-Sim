/* Cube laboratory. SI throughout. The reference axes are right handed: T, -N, -R.
   Standalone C implementation of a uniform-wall reference model and its extensions.
   IGRF-14 Schmidt semi-normalized synthesis is kept separate from the atmosphere. */
#include <math.h>
#include <stddef.h>
#include "nrlmsise-00.h"
#include "igrf14.h"
#define API __declspec(dllexport)
#define PI 3.141592653589793238462643383279502884
#define K 1.380649e-23
#define AMU 1.66053906660e-27
static const double atom[7]={4,16,28,32,40,1,14};
static double dot(const double *a,const double *b){return a[0]*b[0]+a[1]*b[1]+a[2]*b[2];}
static void addcross(double *u,const double *a,const double *b){
    u[0]+=a[1]*b[2]-a[2]*b[1];u[1]+=a[2]*b[0]-a[0]*b[2];u[2]+=a[0]*b[1]-a[1]*b[0];
}
// Geocentric input radians, metres. Cartesian output ECEF Tesla. Only 2020-2025 interpolated.
API int vleo_field(double year,double lat,double lon,double r,double *xyz){
    if(!xyz || !(year>=2020 && year<=2025 && r>6300000 && r<5e7 && fabs(lat)<PI/2+1e-6))return -1;
    double theta=fmin(PI-1.e-8,fmax(1.e-8,PI/2-lat)),c=cos(theta),s=sin(theta),t=(year-2020)*.2;
    double p[14][14]={{0}},dp[14][14]={{0}},co[14],si[14];
    double br=0,bt=0,bp=0,a=6371200/r,radial=a*a;
    p[0][0]=1;
    for(int i=0;i<=13;i++){co[i]=cos(i*lon);si[i]=sin(i*lon);}
    for(int n=1;n<=13;n++){
        double norm=1;radial*=a;
        for(int m=0;m<=n;m++){
            if(m>0)norm*=sqrt((m==1?2.:1.)/((n-m+1.)*(n+m)));
            if(m==n){
                p[n][m]=(2*n-1)*s*p[n-1][m-1];
                dp[n][m]=(2*n-1)*(c*p[n-1][m-1]+s*dp[n-1][m-1]);
            }else{
                p[n][m]=((2*n-1)*c*p[n-1][m]-(n>1?(n+m-1)*p[n-2][m]:0))/(n-m);
                dp[n][m]=((2*n-1)*(c*dp[n-1][m]-s*p[n-1][m])-(n>1?(n+m-1)*dp[n-2][m]:0))/(n-m);
            }
            double g=(1-t)*g2020[n][m]+t*g2025[n][m],h=(1-t)*h2020[n][m]+t*h2025[n][m];
            double k=norm*radial,gh=g*co[m]+h*si[m];
            br+=(n+1)*k*gh*p[n][m];bt-=k*gh*dp[n][m];
            bp+=k*m*(g*si[m]-h*co[m])*p[n][m]/s;
        }
    }
    xyz[0]=1e-9*((br*s+bt*c)*co[1]-bp*si[1]);
    xyz[1]=1e-9*((br*s+bt*c)*si[1]+bp*co[1]);
    xyz[2]=1e-9*(br*c-bt*s);
    return isfinite(xyz[0]+xyz[1]+xyz[2])?0:-2;
}
// Conventional neutral mass density, excludes anomalous oxygen. air[2..8] are mass fractions.
API int vleo_air(int doy,double sec,double km,double lat,double lon,double fmean,double fprev,
               double *ap,int use_hist,double *air){
    struct nrlmsise_input in={0};struct nrlmsise_flags flags={0};struct nrlmsise_output out={0};struct ap_array h={0};
    if(!ap||!air||doy<1||doy>366||sec<0||sec>=86400||km<80||km>1000||fabs(lat)>90.0001||fabs(lon)>180.0001||fmean<=0||fprev<=0)return -1;
    for(int i=0;i<24;i++)flags.switches[i]=1;
    in.doy=doy;in.sec=sec;in.alt=km;in.g_lat=lat;in.g_long=lon;in.lst=fmod(sec/3600+lon/15+48,24);
    in.f107A=fmean;in.f107=fprev;in.ap=ap[0];
    if(use_hist){flags.switches[9]=-1;for(int i=0;i<7;i++){if(ap[i]<0)return -2;h.a[i]=ap[i];}in.ap_a=&h;}
    gtd7(&in,&flags,&out);
    air[0]=out.d[5];air[1]=out.t[1];air[9]=0;
    double sum=0;
    for(int i=0;i<7;i++){double dens=out.d[i<5?i:i+1];air[9]+=dens;air[2+i]=dens*atom[i];sum+=air[2+i];}
    if(!(sum>0&&air[0]>0&&air[1]>0))return -3;
    for(int i=0;i<7;i++)air[2+i]/=sum;
    return 0;
}
// L[3] side lengths; cm[3] geometric centre to CM; flow[3] relative velocity of the satellite.
// Shifted Maxwellian incident oxygen atom flux. Includes thermally populated grazing faces.
API int vleo_oxygen(const double *flow,const double *air,double *o){
    if(!flow||!air||!o||air[0]<0||air[1]<1||air[3]<0||air[3]>1)return -1;
    const double m=16*AMU,vth=sqrt(2*K*air[1]/m),n=air[3]*air[0]/m;
    for(int i=0;i<6;i++){
       double vn=(i<3?1.0:-1.0)*flow[i%3],z=vn/vth;
       o[i]=.5*n*fmax(0,vn*erfc(-z)+vth*exp(-z*z)/sqrt(PI));
    }
    o[6]=n;
    o[7]=.5*m*dot(flow,flow)/1.602176634e-19;
    return 0;
}
// o[0:3] force, o[3:6] moment, qbar, area, equivalent Cd, Kn, drag.
API int vleo_surface(const double *l,const double *cm,const double *flow,const double *air,
              const double *wall,const double *normal,const double *tangent,int kind,double cd,double *o){
    if(!l||!cm||!flow||!air||!o||!wall||!normal||!tangent||air[0]<0||air[1]<1||kind<0||kind>5)return -1;
    for(int i=0;i<6;i++)if(!(wall[i]>=1&&normal[i]>=0&&normal[i]<=1&&tangent[i]>=0&&tangent[i]<=1))return -1;
    double v=sqrt(dot(flow,flow)),rho=air[0],temp=air[1],d=3.7e-10;
    for(int j=0;j<11;j++)o[j]=0;
    o[6]=.5*rho*v*v;o[9]=1/(sqrt(2)*PI*d*d*fmax(air[9],1.e-30)*fmax(l[0],fmax(l[1],l[2])));
    if(v<1e-6)return 0;
    double e[3],a[3],speed[7];
    for(int j=0;j<3;j++){e[j]=flow[j]/v;a[j]=l[(j+1)%3]*l[(j+2)%3];o[7]+=a[j]*fabs(e[j]);}
    if(!(o[7]>0))return -2;
    if(kind==1||kind==3){
       double arm[3];
       for(int j=0;j<3;j++){o[j]=-o[6]*cd*(kind==3?a[0]:o[7])*e[j];arm[j]=-cm[j];}
       addcross(o+3,arm,o);
    }else if(kind==4 && rho>0){
       // Hyperthermal beam limit; diffuse re-emission at each face's own temperature.
       for(int j=0;j<3;j++){
          int k=e[j]>=0?j:j+3;
          double side=e[j]>=0?1:-1,g=fabs(e[j]),exitV=0;
          for(int i=0;i<7;i++)exitV+=air[2+i]*sqrt(PI*K*wall[k]/(2*atom[i]*AMU));
          double cp=2*g*((2-normal[k])*g+normal[k]*exitV/v),ct=2*tangent[k]*g;
          double arm[3],df[3];
          for(int m=0;m<3;m++){
             double n=m==j?side:0;
             arm[m]=.5*l[j]*n-cm[m];
             df[m]=o[6]*a[j]*(ct*(g*n-e[m])-cp*n);o[m]+=df[m];
          }
          addcross(o+3,arm,df);
       }
    }else if((kind==2||kind==5) && rho>0){
       int count=kind==5?1:7;
       if(kind==5){
          double inv=0;
          for(int i=0;i<7;i++)inv+=air[2+i]/atom[i];
          if(!(inv>0))return -4;
          speed[0]=v*sqrt(AMU/inv/(2*K*temp));
       }else for(int i=0;i<7;i++)speed[i]=v*sqrt(atom[i]*AMU/(2*K*temp));
       for(int k=0;k<6;k++){
          double tw=wall[k],sn=normal[k],st=tangent[k];
          int j=k%3;double side=k<3?1:-1,g=side*e[j],cp=0,ct=0;
          for(int i=0;i<count;i++){
             double u=speed[i],z=u*g,h=erfc(-z),gg=exp(-z*z)/sqrt(PI),b=gg+z*h;
             double pp=(2-sn)*(z*gg+(z*z+.5)*h)+.5*sn*sqrt(PI*tw/temp)*b;
             double weight=kind==5?1:air[2+i];
             cp+=weight*pp/(u*u);ct+=weight*st*b/u;
          }
          double arm[3],df[3];
          for(int m=0;m<3;m++){
             double n=m==j?side:0;
             arm[m]=.5*l[j]*n-cm[m];
             df[m]=o[6]*a[j]*(ct*(g*n-e[m])-cp*n);o[m]+=df[m];
          }
          addcross(o+3,arm,df);
       }
    }
    o[10]=-dot(o,e);o[8]=o[6]>0?o[10]/(o[6]*o[7]):0;
    return isfinite(o[10]+o[3]+o[4]+o[5])?0:-3;
}
/* Six convex faces, optional 2 x 2 Gauss integration of local relative velocity.
   omega is body relative to the co-rotating atmosphere, expressed in B.
   out = [0:11] original aggregate, [11:47] six rows (F_B, tau_B),
   [47] panel outputs valid, [48:51] moment change relative to a uniform flow.
   The comparison functions above and below retain the original ABI. */
API int vleo_panels(const double *l,const double *cm,const double *flow,const double *air,
              const double *wall,const double *normal,const double *tangent,int kind,double cd,
              const double *omega,int local,double *out){
    if(!out || !omega || (local!=0&&local!=1))return -5;
    int err=vleo_surface(l,cm,flow,air,wall,normal,tangent,kind,cd,out);
    if(err)return err;
    for(int j=11;j<51;j++)out[j]=0;
    double V=sqrt(dot(flow,flow)),rho=air[0],temp=air[1];
    if((kind!=2 && kind!=4 && kind!=5) || V<1.e-6)return 0;
    out[47]=1;
    if(rho==0)return 0;
    double speed[7],mean=0,sum[6]={0,0,0,0,0,0};
    for(int j=0;j<7;j++){
        speed[j]=sqrt(atom[j]*AMU/(2*K*temp));mean+=air[j+2]/atom[j];
    }
    if(kind==5)speed[0]=sqrt(AMU/mean/(2*K*temp));
    int count=(kind==5)?1:7,quad=local?4:1;
    const double gauss=.5/sqrt(3.0);
    for(int k=0;k<6;k++){
        int j=k%3,a=(j+1)%3,b=(j+2)%3;
        double side=k<3?1:-1,area=l[a]*l[b]/quad,sn=normal[k],st=tangent[k],tw=wall[k];
        double *face=out+11+6*k;
        for(int h=0;h<quad;h++){
            double arm[3]={-cm[0],-cm[1],-cm[2]},x[3]={flow[0],flow[1],flow[2]};
            arm[j]+=.5*l[j]*side;
            if(local){
                arm[a]+=gauss*l[a]*(h&1?1:-1);
                arm[b]+=gauss*l[b]*(h&2?1:-1);
                addcross(x,omega,arm);
            }
            double v=sqrt(dot(x,x));
            if(!(v>1.0))return -6;
            double g=side*x[j]/v,cp=0,ct=0;
            if(kind==4){
                if(g<=0)continue;
                double exitV=0;
                for(int i=0;i<7;i++)exitV+=air[2+i]*sqrt(PI*K*tw/(2*atom[i]*AMU));
                cp=2*g*((2-sn)*g+sn*exitV/v);ct=2*st*g;
            }else for(int i=0;i<count;i++){
                double u=speed[i]*v,z=u*g,phi=erfc(-z),gg=exp(-z*z)/sqrt(PI),q=gg+z*phi;
                double pp=(2-sn)*(z*gg+(z*z+.5)*phi)+.5*sn*sqrt(PI*tw/temp)*q;
                double weight=kind==5?1:air[2+i];
                cp+=weight*pp/(u*u);ct+=weight*st*q/u;
            }
            double df[3],pressure=.5*rho*v*v;
            for(int m=0;m<3;m++){
                double n=m==j?side:0;
                df[m]=pressure*area*(ct*(g*n-x[m]/v)-cp*n);
                face[m]+=df[m];
            }
            addcross(face+3,arm,df);
        }
        for(int m=0;m<6;m++)sum[m]+=face[m];
    }
    for(int j=0;j<3;j++)out[48+j]=sum[j+3]-out[j+3];
    if(local){
        for(int j=0;j<6;j++)out[j]=sum[j];
        out[10]=-dot(out,flow)/V;
        out[8]=out[6]>0?out[10]/(out[6]*out[7]):0;
    }
    for(int j=0;j<51;j++)if(!isfinite(out[j]))return -7;
    return 0;
}
// Uniform-wall ABI retained for deterministic comparison to the reference vectors.
API int vleo_loads(const double *l,const double *cm,const double *flow,const double *air,
              double tw,double sn,double st,int kind,double cd,double *o){
    double w[6],n[6],t[6];
    for(int i=0;i<6;i++){w[i]=tw;n[i]=sn;t[i]=st;}
    return vleo_surface(l,cm,flow,air,w,n,t,kind,cd,o);
}

/* Optional v12 calls leave all reference and legacy entry points unchanged. */
#include "vleo_wave12.h"
#include "vleo_geometry12.h"
