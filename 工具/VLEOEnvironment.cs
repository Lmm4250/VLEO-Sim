using System;
using System.IO;
using System.Runtime.InteropServices;
namespace VLEOOrbitLab {
 // Neutral wind relative to the co-rotating Earth. SI except for HWM's native interface.
 internal sealed class Thermosphere {
   [DllImport("VLEOWind_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_wind(int yyddd,double sec,double km,double glat,double glon,double ap,[Out] double[] result);
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_wave12(int seed,double ut,double lat,double lon,double height,[In] double[] history,[In] double[] parameters,[Out] double[] result);
   internal double rhoModel,multiplier,up;
   internal double rhoWave=1,waveN,waveE,waveU,activity;
   internal readonly double[] wind=new double[2];
   readonly double[] background=new double[2],wave=new double[5],waveConfig;
   readonly int waveSeed;
   readonly Noise noise;readonly bool hwm;readonly double sigma,corr,factor;
   readonly Noise vertical;readonly double upBias,upSigma,upCorr;
   double upState;
   double value,next=double.NegativeInfinity;
   static readonly DateTime epoch=new DateTime(1951,1,1);
   internal Thermosphere(Settings q){
     noise=new Noise(q.seed,1);hwm=q.On("wind");
     waveSeed=q.seed;
     if(q.On("thermosphere_waves")){
       double[] length=q.Set("wave_wavelength_km",2,100,4000),speed=q.Set("wave_phase_speed_mps",2,50,1200);
       if(length[0]>length[1]||speed[0]>speed[1])throw new InvalidDataException("Wave ranges must be ascending");
       waveConfig=new double[]{q.Get("wave_log_sigma",0,.15),q.Get("wave_horizontal_rms_mps",0,60),
       q.Get("wave_vertical_rms_mps",0,30),q.Get("wave_weather_gain",0,2),length[0],length[1],speed[0],speed[1]};
     }
     vertical=new Noise(q.seed,2);upState=vertical.N();
     upBias=q.rigid?0:q.Get("vertical_wind_bias_mps",-500,500);
     upSigma=q.rigid?0:q.Get("vertical_wind_sigma_mps",0,200);upCorr=q.Get("vertical_wind_tau_s",.1,10000);
     if(hwm && (String.IsNullOrEmpty(Environment.GetEnvironmentVariable("HWMPATH")) ||
          Environment.GetEnvironmentVariable("GFORTRAN_STDIN_UNIT")!="-1"))
       throw new InvalidOperationException("Use the 2U launcher to initialize HWM14");
     sigma=q.rigid?0:q.Get("density_log_sigma",0,1);corr=q.Get("density_correlation_s",0.1,100000);
     factor=q.rigid?1:q.Get("density_multiplier",0.01,20);value=noise.N();
   }
   internal Vector3d Apply(Vessel v,LabFrame f,Weather w,double ut,double dt,double[] air){
     rhoModel=air[0];
     if(waveConfig!=null){
       if(vleo_wave12(waveSeed,ut,f.geodetic,f.longitude,f.hell,w.history,waveConfig,wave)!=0)
         throw new InvalidOperationException("Thermosphere residual field");
       rhoWave=wave[0];waveN=wave[1];waveE=wave[2];waveU=wave[3];activity=wave[4];
     }
     double k=Math.Exp(-dt/corr);
     value=k*value+Math.Sqrt(1-k*k)*noise.N();
     multiplier=factor*Math.Exp(sigma*value-.5*sigma*sigma)*rhoWave;
     air[0]*=multiplier;air[9]*=multiplier;
     if(!hwm&&upBias==0&&upSigma==0&&waveConfig==null)return f.Body(f.surfaceVelocity);
     if(hwm&&(ut>=next||ut<next-1.0)){
       int iyd=1000*(epoch.AddDays(Math.Floor(ut/86400.0)).Year%100)+w.doy;
       int status=vleo_wind(iyd,ut%86400,f.hell/1000,f.geodetic,f.longitude,w.history[1],background);
       if(status!=0||!(Math.Abs(background[0])+Math.Abs(background[1])<3000))throw new InvalidOperationException("Invalid HWM14 output, status "+status);
       next=ut+.199;
     }
     double phi=f.geodetic*Math.PI/180,lam=f.longitude*Math.PI/180;
     Vector3d east=-Math.Sin(lam)*f.ex+Math.Cos(lam)*f.ey;
     Vector3d north=-Math.Sin(phi)*(Math.Cos(lam)*f.ex+Math.Sin(lam)*f.ey)+Math.Cos(phi)*f.ez;
     Vector3d radial=Math.Cos(phi)*(Math.Cos(lam)*f.ex+Math.Sin(lam)*f.ey)+Math.Sin(phi)*f.ez;
     double u=Math.Exp(-dt/upCorr);
     upState=u*upState+Math.Sqrt(1-u*u)*vertical.N();
     // Never accumulate perturbations in the held HWM14 samples.
     wind[0]=background[0]+waveN;wind[1]=background[1]+waveE;
     up=upBias+upSigma*upState+waveU;
     return f.Body(f.surfaceVelocity-wind[0]*north-wind[1]*east-up*radial);
   }
 }
 // Six physical faces and an internal thermal node. Face order +X,+Y,+Z,-X,-Y,-Z in B.
 internal sealed class Surfaces {
   static readonly Vector3d[] axes={new Vector3d(1,0,0),new Vector3d(0,1,0),new Vector3d(0,0,1),
                                     new Vector3d(-1,0,0),new Vector3d(0,-1,0),new Vector3d(0,0,-1)};
   static readonly double[] area={.01,.02,.02,.01,.02,.02};
   static readonly double[] cells={0,.0129056,.0064528,0,.0129056,.0129056};
   readonly Vector3d cm;
   const double c=299792458.0,sb=5.670374419e-8;
   internal readonly double[] t=new double[6],sn,st;
   readonly double[] heat=new double[6],eps,alpha,spec,capacity,conduct;
   readonly double albedo,ir,kin,coreC,eta,tc;
   internal bool detailHeat;
   readonly bool thermal;
   internal readonly bool useMap,gasExchange;
   readonly double[] directions=new double[18],map=new double[180*360];
   internal readonly double[] radiation=new double[30],gasFlux=new double[6];
   internal double longwave,shortwave;
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_earth([In]double[] q,[In]double[] a,int use,[In]double[] abs,[In]double[] spec,[In]double[] eps,int rings,[Out]double[] result);
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_heat([In]double[] air,[In]double[] vs,[In]double[] t,double ka,[Out]double[] q);
   internal double core,solarW,earthW,airW,emitW,absorbedW,dTdt,heatBalance;
   internal Vector3d bend,lightForce,lightTorque,thermalForce,thermalTorque,earthForce,earthTorque;
   internal Surfaces(Settings cfg,VLEOCubeBody b){
     cm=cfg.com;
     thermal=cfg.On("thermal");
     gasExchange=cfg.On("gas_energy_flux");useMap=cfg.On("ceres_map");
     if(useMap){
       string input=Path.Combine(Lab.Root,"GameData","VLEOOrbitLab","PluginData","Earth_ALB_2018_CERES_All_1x1.csv");
       int row=0;
       foreach(var line in File.ReadAllLines(input)){
         if(String.IsNullOrWhiteSpace(line))continue;
         string[] data=line.Trim().Split(',');
         if(data.Length!=360||row>=180)throw new InvalidDataException("Unexpected CERES grid");
         for(int j=0;j<360;j++){
           double val=double.Parse(data[j],Lab.CI);
           if(!(val>=0&&val<=1))throw new InvalidDataException("Bad CERES albedo");
           map[row*360+j]=val;
         }
         row++;
       }
       if(row!=180)throw new InvalidDataException("Incomplete CERES grid");
       Lab.Log("Earth irradiance CERES annual 2018 1 deg all sky, 16 x 48 directions");
     }
     sn=cfg.Set("sigma_n",6,0,1);st=cfg.Set("sigma_t",6,0,1);
     eps=cfg.Set("epsilon_IR",6,0,1);alpha=cfg.Set("alpha_solar",6,0,1);spec=cfg.Set("specular",6,0,1);
     capacity=cfg.Set("face_capacity_J_K",6,2,20000);conduct=cfg.Set("face_contact_W_K",6,0,30);
     albedo=cfg.Get("earth_albedo",0,1);ir=cfg.Get("earth_IR_W_m2",0,500);
     kin=cfg.Get("heat_accommodation",0,1);
     coreC=cfg.Get("core_capacity_J_K",10,100000);eta=cfg.Get("solar_efficiency",0,.5);tc=cfg.Get("pv_temperature_per_K",-.02,0);
     core=cfg.rigid?300:cfg.Get("core_initial_K",120,450);
     for(int j=0;j<6;j++){
       if(spec[j]+alpha[j]>1.00000001)throw new ArgumentException("Optical fraction > 1");
       t[j]=cfg.rigid?300:cfg.Get("wall_initial_K",120,450);
       if(cfg.rigid)sn[j]=st[j]=1;
     }
     if(thermal&&b.hasTemp&&b.wallState!=""){
       string[] saved=b.wallState.Split(',');
       if(saved.Length==7){
         for(int j=0;j<6;j++)t[j]=double.Parse(saved[j],Lab.CI);
         core=double.Parse(saved[6],Lab.CI);
       }
     }
   }
   void Dir(int i,Vector3d v){directions[i]=v.x;directions[i+1]=v.y;directions[i+2]=v.z;}
   internal void Inputs(LabFrame f,Vector3d s,Vector3d down,double sinLimb,double direct,double flux,double[] air,double[] relative,double q,bool light,bool drag){
     solarW=earthW=airW=emitW=absorbedW=longwave=shortwave=0;
     lightForce=lightTorque=thermalForce=thermalTorque=earthForce=earthTorque=Vector3d.zero;
     double lat=f.latitude*Math.PI/180,lon=f.longitude*Math.PI/180;
     Vector3d north=Math.Cos(lat)*f.ez-Math.Sin(lat)*(Math.Cos(lon)*f.ex+Math.Sin(lon)*f.ey);
     Dir(0,s);Dir(3,down);Dir(6,f.Body(north));Dir(9,f.Body(-Math.Sin(lon)*f.ex+Math.Cos(lon)*f.ey));
     directions[12]=lat;directions[13]=lon;directions[14]=sinLimb;
     directions[15]=ir;directions[16]=flux;directions[17]=albedo;
     if(vleo_earth(directions,map,useMap?1:0,alpha,spec,eps,48,radiation)!=0)throw new InvalidOperationException("Earth disk radiance");
     bool ready=detailHeat;detailHeat=false;
     if(drag&&!ready&&gasExchange&&vleo_heat(air,relative,t,kin,gasFlux)!=0)throw new InvalidOperationException("Gas energy exchange");
     double pv,reflected,absorb,hemisphere;
     for(int j=0;j<6;j++){
       Vector3d n=axes[j],arm=n*(j%3==0?.10:.05)-cm;
       double u=Math.Max(0,Vector3d.Dot(n,s));
       double sun=area[j]*u*direct;
       double diff=1-alpha[j]-spec[j];
       reflected=area[j]*radiation[j];hemisphere=area[j]*radiation[6+j];
       longwave+=hemisphere;shortwave+=reflected;
       absorb=alpha[j]*(sun+reflected)+eps[j]*hemisphere;
       double converted=Math.Max(0,Math.Min(.5,eta*(1+tc*(t[j]-298.15))));
       pv=Math.Min(absorb,(sun+reflected)*converted*.8*cells[j]/area[j]);
       double rerad=sb*area[j]*eps[j]*Math.Pow(t[j],4);
       if(!drag)gasFlux[j]=0;
       else if(!ready&&!gasExchange)gasFlux[j]=kin*q*Math.Max(0,(j<3?1:-1)*relative[j%3]);
       double aero=area[j]*gasFlux[j];
       heat[j]=absorb+aero-rerad-pv;
       solarW+=pv;absorbedW+=sun*alpha[j];earthW+=alpha[j]*reflected+eps[j]*hemisphere;
       emitW+=rerad;airW+=aero;
       if(light){
         Vector3d fs=-sun/c*((1-spec[j])*s+(2*spec[j]*u+2*diff/3)*n);
         lightForce+=fs;lightTorque+=Vector3d.Cross(arm,fs);
         int k=12+3*j;
         Vector3d fe=area[j]/c*new Vector3d(radiation[k],radiation[k+1],radiation[k+2]);
         earthForce+=fe;earthTorque+=Vector3d.Cross(arm,fe);
         Vector3d ft=-(2.0/3)*rerad/c*n;
         thermalForce+=ft;thermalTorque+=Vector3d.Cross(arm,ft);
       }
     }
   }
   internal void Advance(double dt,double equipment,VLEOCubeBody b,int tick){
     if(!thermal)return;
     double net=equipment,actual=0;
     for(int j=0;j<6;j++){
       double contact=(core-t[j])*conduct[j];
       net-=contact;
       double old=t[j];t[j]+=dt*(heat[j]+contact)/capacity[j];
       actual+=capacity[j]*(t[j]-old)/dt;
       if(!(t[j]>1&&t[j]<1500))throw new InvalidOperationException("Thermal model out of range");
     }
     dTdt=net/coreC;
     double prev=core;core+=dt*dTdt;actual+=coreC*(core-prev)/dt;
     heatBalance=actual-(absorbedW+earthW+airW-solarW-emitW+equipment);
     if(tick%25==0){
       string str="";
       for(int j=0;j<6;j++)str+=t[j].ToString("R",Lab.CI)+",";
       b.wallState=str+core.ToString("R",Lab.CI);b.hasTemp=true;
     }
   }
 }
}
