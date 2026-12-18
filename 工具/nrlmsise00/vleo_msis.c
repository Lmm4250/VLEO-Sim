/* Local non-reentrant bridge to unmodified Brodowski NRLMSISE-00. Call on KSP main thread only.
   Ki/Ap history ordering follows nrlmsise-00.h. All output quantities use SI. */
#include <math.h>
#include <stddef.h>
#include "nrlmsise-00.h"
__declspec(dllexport) double vleo_density(int doy, double sec, double km, double lat, double lon,
        double lst, double fint, double fprev, double ap, double *hist, int use_hist, int effective, double *kelvin) {
    struct nrlmsise_input in = {0};
    struct nrlmsise_flags flags = {0};
    struct nrlmsise_output out = {0};
    struct ap_array ap7 = {0};
    int i;
    if (doy<1 || doy>366 || sec<0 || sec>=86400 || km<0 || km>1000 || fabs(lat)>90.000001 ||
        fabs(lon)>180.000001 || lst<0 || lst>=24 || fint<=0 || fprev<=0 || ap<0 || !kelvin) return -1;
    for (i=0;i<24;i++) flags.switches[i]=1;
    in.doy=doy;in.sec=sec;in.alt=km;in.g_lat=lat;in.g_long=lon;in.lst=lst;in.f107A=fint;in.f107=fprev;in.ap=ap;
    if(use_hist && hist) {
        flags.switches[9]=-1;
        for (i=0;i<7;i++) { if (hist[i]<0) return -1; ap7.a[i]=hist[i]; }
        in.ap_a=&ap7;
    }
    if(effective) gtd7d(&in,&flags,&out); else gtd7(&in,&flags,&out);
    *kelvin=out.t[1];
    return out.d[5];
}
