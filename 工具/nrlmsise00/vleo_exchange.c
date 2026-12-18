/* SI. Independent engineering implementation. No trajectory propagation here.
   Diffuse Lambertian Earth integrated over spacecraft solid angle, plus gas heat flux. */
#include <math.h>
#include <stddef.h>
#define API __declspec(dllexport)
#define PI 3.141592653589793238462643383279502884
#define K 1.380649e-23
#define AMU 1.66053906660e-27
static const double mass[7]={4,16,28,32,40,1,14};
/* Incident flux moments for the Maxwellian in the wall frame. Positive normal
   means the surface is moving into the gas. Two active rotational degrees of
   freedom on N2,O2. Diffuse outgoing flux equilibrated at Tw, with energy
   accommodation multiplying the difference. No internal vibrational chemistry. */
API int vleo_heat(const double *air,const double *v,const double *wall,double alpha,double *out){
 if(!air||!v||!wall||!out||!(air[0]>=0&&air[1]>0&&alpha>=0&&alpha<=1))return -1;
 double T=air[1],v2=v[0]*v[0]+v[1]*v[1]+v[2]*v[2];
 for(int i=0;i<6;i++){
   double u=(i<3?1:-1)*v[i%3],t2=fmax(0,v2-u*u);
   out[i]=0;
   for(int j=0;j<7;j++){
     double m=mass[j]*AMU,var=K*T/m,s=sqrt(var);
     double f=.5*erfc(-u/(sqrt(2)*s)),g=s*exp(-.5*u*u/var)/sqrt(2*PI);
     double M1=fmax(0,u*f+g),M3=fmax(0,u*(u*u+3*var)*f+(u*u+2*var)*g);
     double rot=(j==2||j==3)?1:0,nt=air[0]*air[2+j]/m;
     out[i]+=alpha*nt*(.5*m*(M3+(t2+2*var)*M1)+K*(rot*(T-wall[i])-2*wall[i])*M1);
   }
   if(!isfinite(out[i]))return -2;
 }
 return 0;
}
static double fetch(const double *values,double lat,double lon){
 double x=(lon*180/PI+179.5),y=lat*180/PI+89.5;
 int j=(int)floor(x),i=(int)floor(y);
 double a=x-j,b=y-i;
 int l=((j%360)+360)%360,r=(l+1)%360;
 int p=(i<0?0:i>179?179:i)*360,q=(i+1<0?0:i+1>179?179:i+1)*360;
 return (1-b)*((1-a)*values[p+l]+a*values[p+r])+b*((1-a)*values[q+l]+a*values[q+r]);
}
/* b[0:3] Sun unit, [3:6] nadir unit, [6:9] north, [9:12] east in B.
   b[12:18] latitude rad, longitude rad, R/r, OLR, S0, scalar albedo.
   output W/m2 on each of six faces, SW then LW. Last 18 values are c*pressure
   in B per face. Map is the 180x360 CERES grid, south to north, west to east.
   Half of the Gauss-Legendre abscissae/weights on [-1,1]. */
static const double glx[8]={.09501250983763744,.28160355077925891,.45801677765722739,.61787624440264375,
 .75540440835500303,.86563120238783174,.94457502307323258,.98940093499164993};
static const double glw[8]={.1894506104550685,.1826034150449236,.16915651939500254,.14959598881657673,
 .12462897125553387,.09515851168249278,.06225352393864789,.02715245941175409};
API int vleo_earth(const double *b,const double *map,int use_map,const double *absorb,const double *spec,
                 const double *eps,int azimuths,double *out){
 if(!b||!out||!absorb||!spec||!eps||(use_map&&!map)||!(b[14]>.5&&b[14]<1)||azimuths<8||azimuths>192)return -1;
 double sinL=b[14],lo=sqrt(1-sinL*sinL);
 double sl=sin(b[12]),cl=cos(b[12]);
 for(int j=0;j<30;j++)out[j]=0;
 for(int t=0;t<16;t++){
   int a=t/2;
   double u=.5*(1+lo+(t%2?1:-1)*(1-lo)*glx[a]),r=sqrt(1-u*u);
   double d=u-sqrt(fmax(0,u*u+sinL*sinL-1));
   double z=(1-d*u)/sinL,weight=glw[a]*(1-lo)/azimuths;
   for(int h=0;h<azimuths;h++){
     double angle=2*PI*(h+.5*(t%2))/azimuths;
     double n=r*cos(angle),e=r*sin(angle);
     double north=d*n/sinL,east=d*e/sinL;
     double w[3],sun=0;
     for(int j=0;j<3;j++){
       w[j]=u*b[3+j]+n*b[6+j]+e*b[9+j];
       sun+=b[j]*(d*w[j]-b[3+j])/sinL;
     }
     double albedo=b[17];
     if(use_map&&sun>0){
       double lat=asin(fmax(-1,fmin(1,sl*z+cl*north))),lon=b[13]+atan2(east,cl*z-sl*north);
       albedo=fetch(map,lat,lon);
     }
     double sw=weight*b[16]*albedo*fmax(0,sun),lw=weight*b[15];
     for(int j=0;j<3;j++){
        int k=(w[j]>=0)?j:j+3;
        double side=k<3?1:-1,mu=fabs(w[j]),shortIn=sw*mu,longIn=lw*mu;
        out[k]+=shortIn;out[6+k]+=longIn;
        double p=shortIn*(1-spec[k])+longIn;
        for(int m=0;m<3;m++)out[12+k*3+m]-=p*w[m];
        out[12+k*3+j]-=side*(2*shortIn*spec[k]*mu+(2./3.)*((1-absorb[k]-spec[k])*shortIn+(1-eps[k])*longIn));
     }
   }
 }
 for(int j=0;j<30;j++)if(!isfinite(out[j]))return -2;
 return 0;
}
