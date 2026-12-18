/* A stateless residual field. Geodetic inputs are degrees and metres, UT in seconds.
   Phases are deterministic functions of the seed, independent of sampling history.
   HWM14 and MSIS own the background. The ap term only modulates residual amplitudes. */
#include <stdint.h>
static double wave_sample(uint32_t seed, uint32_t i){
    uint32_t x = seed + UINT32_C(0x9e3779b9)*(i+1);
    x^=x>>16; x*=UINT32_C(0x7feb352d);
    x^=x>>15; x*=UINT32_C(0x846ca68b);
    x^=x>>16;
    return ((double)x+.5)/4294967296.;
}
/* E[exp(a cos(phi))] = I0(a) over a uniform phase. The largest configured
   |a| is 0.184 and the final retained term is below double precision. */
static double wave_log_mean(double a){
    double s=0,y=a*a*.25,t=1;
    for(int j=1;j<=6;j++){t*=y/(j*j);s+=t;}
    return log1p(s);
}
API int vleo_wave12(int seed,double ut,double lat,double lon,double height,
                  const double *ap,const double *q,double *result){
    if(!q||!ap||!result||!isfinite(ut+height+lat+lon)||fabs(lat)>90.0001||ut<0)return -1;
    for(int j=1;j<=4;j++)if(!(ap[j]>=0&&ap[j]<=1e4))return -2;
    if(!(q[0]>=0&&q[0]<=.15&&q[1]>=0&&q[1]<=60&&q[2]>=0&&q[2]<=30&&q[3]>=0&&q[3]<=2&&
         q[4]>=100&&q[4]<=q[5]&&q[5]<=4000&&q[6]>=50&&q[6]<=q[7]&&q[7]<=1200))return -3;
    const int count=12;
    const double phi=lat*PI/180,lambda=lon*PI/180;
    double x=cos(phi),z=sin(phi),l=cos(lambda),m=sin(lambda);
    double north[3]={-z*l,-z*m,x},east[3]={-m,l,0},up[3]={x*l,x*m,z};
    /* Smooth the first 30 minutes after each archived 3-hour bin change using
       the preceding three causal samples. No future bin is queried. */
    double f=fmin(1.,fmod(ut,10800.)/1800.);f*=f*(3-2*f);
    double current=(4*ap[1]+2*ap[2]+ap[3])/7,previous=(4*ap[2]+2*ap[3]+ap[4])/7;
    double level=previous+f*(current-previous),activity=level/(40+level),gain=1+activity*q[3];
    double r=0,n=0,e=0,u=0;
    for(int j=0;j<count;j++){
        double t=(j+.5)/count,zz=1-2*t;
        double az=2*PI*(.61803398874989485*j+wave_sample(seed,0)),a=sqrt(1-zz*zz);
        double d[3]={a*cos(az),a*sin(az),zz};
        /* Permute scales relative to the azimuth sequence. Ground phase is a
           smooth Earth-fixed plane wave restricted to a geodetic shell. */
        double s=((5*j)%count+.5)/count;
        double wavelength=1000*q[4]*pow(q[5]/q[4],s);
        double speed=q[6]+s*(q[7]-q[6]),vertical=105000.+145000.*s;
        double cycles=6596000.*dot(d,up)/wavelength - (height-225000.)/vertical
                      -(ut-2314872000.)*speed/wavelength + wave_sample(seed,j+1);
        double angle=2*PI*remainder(cycles,1.0),w=sin(angle);
        r+=cos(angle);n+=w*dot(d,north);e+=w*dot(d,east);u+=w;
    }
    double scale=gain*sqrt(2./count),amp=q[0]*scale;
    result[0]=exp(amp*r-count*wave_log_mean(amp));
    result[1]=n*sqrt(3.)*q[1]*scale;
    result[2]=e*sqrt(3.)*q[1]*scale;
    result[3]=u*q[2]*scale;
    result[4]=activity;
    for(int j=0;j<5;j++)if(!isfinite(result[j]))return -4;
    return 0;
}
