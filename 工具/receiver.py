"""Synthetic GPS L1 C/A. The signal generator uses GFZ precise states.
The receiver is given only its clock tag, observables, and GPS navigation messages.
"""
from pathlib import Path
import math,subprocess,os,datetime,hashlib
from functools import lru_cache
from earthref import reference as earth_frame
import numpy as np
from sp3 import GFZ, Broadcast, BRDC, GPS_UTC, C, OMEGA, rot, EPOCH, QUIET
HERE=Path(__file__).resolve().parent;F=1575.42e6;LAM=C/F
REF_FIELDS=('epoch_id,t_s,prn,elevation_deg,geometric_m,sat_clock_s,partial_slant_TECU,L1_code_delay_m,'
 'receiver_clock_s,rate_s_s,off_axis_deg,relative_gain_dB,brdc_iode,brdc_age_s,brdc_orbit_delta_m,brdc_clock_delta_m,'
 'relativity_s,tgd_s,l1_bias_m,sv_phase_offset_m,rx_pcv_m,rx_group_m,echo_code_m,echo_phase_m,iono_rate_m_s,'
 'phase_rate_m_s,code_noise_m,rate_noise_m_s')
def nav_files(ut):
 day=ut//86400*86400+43200
 return [HERE.parent/'下载'/BRDC[day][0],HERE.parent/'下载'/'igs20.atx',HERE.parent/'数据/天体星历/sun_moon.csv']

@lru_cache(maxsize=2)
def antennas(day):
 _,path,celestial=nav_files(day)
 with path.open('rb') as file:
  if hashlib.file_digest(file,'sha256').hexdigest().upper()!='CC99F064F99A03DB28AB5F8C45E31465CE8857313AB151826F57E11C45C63F2C':
   raise IOError('Bad IGS20 satellite antenna file')
 # GPS satellite blocks only. Select by PRN and validity at the supported date.
 out={};prn=None
 with path.open(encoding='latin1') as file:
  for line in file:
   label=line[60:].strip()
   if label=='TYPE / SERIAL NO':
    prn=line[20:23] if line[20]=='G' and line[21:23].isdigit() else None
    if out and prn is None:break
    ok=True;freq=None
   if not prn:continue
   if label in ('VALID FROM','VALID UNTIL'):
    y,m,d,h,mi,s=map(float,line[:60].split())
    stamp=(datetime.datetime(*map(int,[y,m,d,h,mi]))-EPOCH).total_seconds()+s
    ok&=(stamp<=day if label=='VALID FROM' else stamp>=day)
   elif label=='ZEN1 / ZEN2 / DZEN':lo,hi,step=map(float,line[:60].split())
   elif label=='START OF FREQUENCY':freq=line[:60].strip()
   elif ok and freq=='G01':
    if label=='NORTH / EAST / UP':offset=np.fromstring(line[:60],sep=' ')*.001
    elif line[:8].strip()=='NOAZI':
     values=np.fromstring(line[8:],sep=' ')*.001
     if len(values)!=round((hi-lo)/step)+1 or len(offset)!=3:raise ValueError('Bad GPS antenna block')
     out[prn]=(offset,np.linspace(lo,hi,len(values)),values)
 sun=np.loadtxt(celestial,delimiter=',',skiprows=1,usecols=(0,1,2,3))
 return out,sun

def precise(g,prn,ut,rx,cal):
 # SP3 positions are mass centres. Use GPS nominal yaw steering for ANTEX
 # X/Y/Z and add the periodic eccentricity term absent from IGS clocks.
 rho,position,clk=g.range_to(prn,ut,rx)
 if clk is None:return None
 tau=rho/C;sec=ut-g.base+GPS_UTC-tau
 before,_=g.satellite(prn,sec-.5);after,_=g.satellite(prn,sec+.5)
 velocity=rot(-OMEGA*tau,np.subtract(after,before))
 p=np.array(position);rel=-2*(p@velocity)/C**2
 table,sun=cal;offset,nadir,phase=table[prn]
 t=ut-QUIET
 if t<sun[0,0]-1 or t>sun[-1,0]+1:raise ValueError('Outside archived Sun ephemeris')
 s=[np.interp(t,sun[:,0],sun[:,j]) for j in (1,2,3)]
 # Input Sun vectors are GCRS, rotate into the game inertial convention first.
 sv=earth_frame(ut)[0]@np.asarray(rot(-math.radians(99.950408751145),s))-p
 z=-p/np.linalg.norm(p);y=np.cross(z,sv)
 y/=np.linalg.norm(y);x=np.cross(y,z)
 apc=p+offset[0]*x+offset[1]*y+offset[2]*z
 dist=np.linalg.norm(apc-rx)
 angle=math.degrees(math.acos(np.clip((rx-apc)@z/dist,-1.,1.)))
 pcv=np.interp(angle,nadir,phase)
 return dist,apc,clk+rel,rel,pcv,dist-rho
def geodetic(x):
 a=6378137.;f=1/298.257223563;b=a*(1-f);e=f*(2-f)
 p=np.hypot(x[:,0],x[:,1]);z=x[:,2];q=np.arctan2(a*z,b*p)
 phi=np.arctan2(z+b*e/(1-e)*np.sin(q)**3,p-a*e*np.cos(q)**3)
 return np.stack([np.degrees(phi),np.degrees(np.arctan2(x[:,1],x[:,0])),.001*(p*np.cos(phi)+z*np.sin(phi)-a*np.sqrt(1-e*np.sin(phi)**2))],1)
def iri_points(x,ut):
 if len(x)>8000:
  return np.concatenate([iri_points(x[i:i+8000],ut[i:i+8000])for i in range(0,len(x),8000)])
 d=HERE/'IRI2020';data=[]
 for (la,lo,h),t in zip(geodetic(x),ut):
  u=EPOCH+datetime.timedelta(seconds=float(t))
  data.append(f'{u.year} {u.timetuple().tm_yday} {t%86400:.5f} {la:.7f} {lo:.7f} {h:.5f}\n')
 env=os.environ.copy()
 for k in ('GFORTRAN_STDIN_UNIT','GFORTRAN_STDERR_UNIT','GFORTRAN_STDOUT_UNIT'):env.pop(k,None)
 r=subprocess.run([str(d/'VLEOIRI.exe'),'--ne'],input=''.join(data),cwd=d,env=env,text=True,capture_output=True,
    creationflags=subprocess.CREATE_NO_WINDOW,timeout=160)
 vals=[float(l.split()[-1])for l in r.stdout.splitlines() if l.startswith('VLEOIRI')]
 if len(vals)!=len(x) or min(vals)<0 or r.returncode:raise ValueError('IRI 电子密度采样失败 '+r.stderr[:160])
 return np.array(vals)
def slant_tec(entries):
 # Integrate electron density along each line of sight. Stop at 1500 km.
 # Gauss-Legendre quadrature on height-stratified path segments. Ellipsoid heights are
 # recalculated at each node. No ground-based tropospheric correction for a space receiver.
 rays=np.array([r['xyz'] for r in entries]);start=np.array([r['rx'] for r in entries])
 r=np.linalg.norm(start,axis=1)
 d=rays-start;d=d/np.linalg.norm(d,axis=1)[:,None]
 along=np.sum(d*start,axis=1);u=np.array([r['ut'] for r in entries])
 xyz=[];weights=[]
 p,w=np.polynomial.legendre.leggauss(4)
 lo=np.zeros(len(r))
 for top in [250.,350.,500.,750.,1050.,1500.]:
  guess=6371000.+1000*top
  hi=np.maximum(0,np.sqrt(np.maximum(0,along**2+guess**2-r**2))-along)
  for _ in range(3):
   curr=start+hi[:,None]*d
   hh=geodetic(curr)[:,2]
   deriv=np.maximum(.025,(along+hi)/np.linalg.norm(curr,axis=1))
   hi=np.maximum(lo,hi+(top-hh)*1000/deriv)
  for node,m in zip(p,w):
   xyz.append(start+d*(lo+(hi-lo)*(node+1)/2)[:,None])
   weights.append(.5*m*(hi-lo))
  lo=hi
 W=np.stack(weights);X=np.stack(xyz)
 ok=W>.01
 ne=np.zeros_like(W);ne[ok]=iri_points(X[ok],np.broadcast_to(u,W.shape)[ok])
 return np.sum(ne*W,axis=0)*1e-16
def known(g,prn,t,code):
 # A receiver-time tag minus L1 code/c gives satellite transmit clock time.
 # Solve back to GPS time with the available broadcast L1 clock polynomial.
 tag=t-g.base+GPS_UTC-code/C
 rec=g.message(prn,tag)
 if rec is None:return None
 tx=tag
 for _ in range(3):
  x,dc,tgd=g.position(rec,tx)
  tx=tag-dc+tgd
 y1,c1,_=g.position(rec,tx+.25);y0,c0,_=g.position(rec,tx-.25)
 return x,2*(np.array(y1)-np.array(y0)),dc-tgd,(c1-c0)*2

def spin(a,tau):
 theta=-OMEGA*tau;s=np.sin(theta);c=np.cos(theta)
 x,y,z=a.T
 return np.column_stack((x*c-y*s,x*s+y*c,z))

def pvt(g,t,obs):
 # No GFZ lookup, true state, channel biases or IRI path integral enter this fit.
 if not isinstance(g,Broadcast):raise TypeError('Receiver requires broadcast navigation data')
 sat=[];vel=[];p=[];v=[]
 for prn,code,doppler in obs:
  data=known(g,prn,t,code)
  if data is None:continue
  xyz,w,clk,dclk=data
  sat.append(xyz);vel.append(w);p.append(code+C*clk);v.append(-doppler*LAM+C*dclk)
 if len(sat)<4:return None
 sv,vel,p,v=map(np.asarray,(sat,vel,p,v))
 r=np.zeros(3);b=0.
 for _ in range(12):
  tau=(p-b)/C
  sat=spin(sv,tau)
  dist=np.linalg.norm(r-sat,axis=1)
  A=np.column_stack([(r-sat)/dist[:,None],np.ones(len(sat))])
  if np.linalg.matrix_rank(A)<4 or np.linalg.cond(A)>2000:return None
  change=np.linalg.lstsq(A,p-dist-b,rcond=None)[0];r+=change[:3];b+=change[3]
  if np.linalg.norm(change)<1e-5:break
 else:return None
 # Retarded-time range rate: d(t_tx)/dt_rx = 1 - rho_dot/c.
 vel=spin(vel,tau)
 factor=1-np.sum(A[:,:3]*(vel+np.cross([0.,0.,OMEGA],sat)),axis=1)/C
 design=A.copy();design[:,3]=factor
 velocity=np.linalg.lstsq(design,v*factor+np.sum(vel*A[:,:3],axis=1),rcond=None)[0]
 residual=np.sqrt(np.mean((p-np.linalg.norm(sat-r,axis=1)-b)**2))
 return [*r,*velocity[:3],b,velocity[3],residual]

def antenna(conf,cosine):
 # Receiver PCV (carrier) and group delay (code) have distinct amplitudes.
 # One coherent, short-delay specular echo. Code uses the group derivative
 # of the complex transfer function; the carrier uses its phase.
 side=1-cosine**2
 a=conf.get('gnss_echo_ratio',.12)*side
 path=2*conf.get('gnss_echo_height_m',.075)*cosine
 phi=2*math.pi*path/LAM+math.pi
 re=1+a*math.cos(phi);im=a*math.sin(phi)
 code=path*(a*math.cos(phi)+a*a)/(re*re+im*im)
 phase=LAM*math.atan2(im,re)/(2*math.pi)
 return conf.get('gnss_pcv_edge_m',.012)*side,conf.get('gnss_group_edge_m',.08)*side,code,phase

def screen(seed,stream,t):
 # Smooth, deterministic finite spectral approximation to a Gaussian process
 # with a Gaussian autocorrelation. A common component is shared across LOS.
 rng=np.random.default_rng([seed,741,stream])
 a,b,freq=rng.standard_normal((3,24))
 return (a@np.cos(freq*t)+b@np.sin(freq*t))/math.sqrt(len(a))
def simulate(rows,conf,seed,session=None):
 if not rows:return [],[],[]
 if session is None:session={}
 if not session:
  if not 0<=conf.get('gnss_echo_ratio',.12)<.8 or not 0<=conf.get('gnss_echo_height_m',.075)<=1:
   raise ValueError('GNSS short-path reflection settings outside model')
  if not 1<=conf.get('gnss_iono_tau_s',60)<=3600:raise ValueError('GNSS ionosphere time scale')
  for key in ('gnss_code_m','gnss_doppler_mps','gnss_iono_zenith_m','gnss_l1_bias_sigma_m'):
   if conf.get(key,0)<0:raise ValueError('Negative receiver standard deviation '+key)
  session.update(orbit=GFZ(rows[0][1]),nav=Broadcast(rows[0][1]),rng=np.random.default_rng(np.random.SeedSequence([seed,9])),prior={})
 g=session['orbit'];nav=session['nav'];rng=session['rng'];cal=antennas(g.ut)
 listobs=[];results=[];ref=[]
 for index,ut,t,xyz,v,stamp,arrival,clock,rate,axis in rows:
  for prn in g.gps:
   signal=precise(g,prn,ut,xyz,cal)
   if signal is None:continue
   rho,tx,clk,rel,pcv,offset=signal
   los=(tx-xyz)/rho
   elev=math.degrees(math.asin(np.clip(xyz@los/np.linalg.norm(xyz),-1,1)))
   if elev<conf['gnss_mask_deg']:continue
   cosang=float(np.clip(np.dot(los,axis),-1,1))
   angle=math.degrees(math.acos(cosang))
   if angle>conf['gnss_beam_deg']:continue
   power=max(1.e-5,max(0.,cosang)**conf['gnss_cosine_power'])
   sec=ut-g.base+GPS_UTC-rho/C
   message=nav.message(prn,sec)
   if message is None:continue
   # Health and TGD come from the transmitted signal. The broadcast orbit
   # and broadcast clock below are diagnostic only, not the truth states.
   prediction,bclk,tgd=nav.position(message,sec)
   delta=np.linalg.norm(np.asarray(rot(-OMEGA*rho/C,prediction))-tx)
   diagnostic=[message[-1][0],sec-message[0],delta,C*(bclk-clk),rel,tgd]
   plus=precise(g,prn,ut+.05,xyz+.05*v,cal)
   minus=precise(g,prn,ut-.05,xyz-.05*v,cal)
   if plus is None or minus is None:continue
   range_rate=(plus[0]-minus[0]-C*(plus[2]-minus[2])+plus[4]-minus[4])/.10
   listobs.append(dict(index=index,ut=ut,tag=t,rx=xyz,xyz=tx,stamp=stamp,arrival=arrival,prn=prn,rho=rho,clock=clock,rate=rate,
      clk=clk,elev=elev,drange=range_rate,off_axis=angle,power=power,tgd=tgd,offset=offset,
      diagnostic=diagnostic,antenna=antenna(conf,cosang)))
 # A functioning receiver reports an invalid fix even when no satellite is in the beam.
 tec=slant_tec(listobs) if listobs else []
 codes={};prior=session['prior']
 # Explicit clock model. Common receiver bias and unknown drift also affect PVT.
 for j,a in enumerate(listobs):
  prn=a['prn'];i=a['index'];ut=a['ut'];sv=int(prn[1:])
  gain=1/math.sqrt(max(.01,a['power']))
  ion=40.3e16*tec[j]/F**2
  noise=rng.normal()*conf['gnss_code_m']*gain
  # Thin-shell obliquity factor for the *residual only*. The mean already
  # follows the whole partial IRI sight line, not a surface receiver model.
  mapping=1/math.sqrt(1-(np.linalg.norm(a['rx'])*math.cos(math.radians(a['elev']))/6821000.)**2)
  arg=(ut-g.ut)/conf.get('gnss_iono_tau_s',60)
  pert=.6*screen(seed,0,arg)+.8*screen(seed,sv,arg)
  ion=max(0,ion+pert*conf['gnss_iono_zenith_m']*mapping)
  pcv,group,echo,phase=a['antenna']
  then,last_ion,last_phase=prior.get(prn,(ut,ion,pcv+phase));dt=ut-then
  if conf.get('environment_version',0)>=13 and dt>1.5*conf['gnss_period_s']:dt=0. # Reacquisition breaks carrier history.
  ion_rate=(ion-last_ion)/dt if 0<dt<=15 else 0.
  phase_rate=(pcv+phase-last_phase)/dt if 0<dt<=15 else 0.
  prior[prn]=(ut,ion,pcv+phase)
  bias=np.random.default_rng([seed,742,sv]).normal()*conf.get('gnss_l1_bias_sigma_m',.3)
  code=a['rho']+C*(a['clock']-a['clk']+a['tgd'])+ion+noise+bias+group+echo
  # Carrier first-order ionospheric sign is opposite to code.
  rate_noise=conf['gnss_doppler_mps']*gain*rng.normal()
  doppler=-(a['drange']+C*a['rate']-ion_rate+phase_rate+rate_noise)/LAM
  results.append([i,a['stamp'],a['arrival'],prn,code,doppler])
  codes.setdefault(i,[]).append((prn,code,doppler))
  ref.append([i,a['tag'],prn,a['elev'],a['rho'],a['clk'],tec[j],ion,a['clock'],a['rate'],a['off_axis'],10*math.log10(a['power']),
      *a['diagnostic'],bias,a['offset'],pcv,group,echo,phase,ion_rate,phase_rate,noise,rate_noise])
 pvtRows=[]
 for index,ut,t,xyz,v,stamp,arrival,clock,rate,axis in rows:
  obs=codes.get(index,[])
  # The registered origin plus receiver time tag defines the receiver epoch.
  z=pvt(nav,(ut-t)+stamp,obs)
  pvtRows.append([index,stamp,arrival,len(obs),int(z is not None),*(z if z is not None else ['']*9)])
 return results,pvtRows,ref
