"""Synthetic GPS L1 C/A code and Doppler. Independent receiver solution uses only generated code/rate
and the public reference ephemeris. Model accuracy is not a claim about an actual receiver."""
from pathlib import Path
import math,subprocess,os,datetime
import numpy as np
from sp3_legacy11 import GFZ, GPS_UTC, C, OMEGA, rot, EPOCH
HERE=Path(__file__).resolve().parent;F=1575.42e6;LAM=C/F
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
 # Resolve transmit epoch and satellite clock. Geometry estimation has no true receiver input.
 tau=code/C
 tx=t-g.base+GPS_UTC-tau
 x,dc=g.satellite(prn,tx)
 y1,c1=g.satellite(prn,tx+.25);y0,c0=g.satellite(prn,tx-.25)
 return np.array(rot(-OMEGA*tau,x)),np.array(rot(-OMEGA*tau,2*(np.array(y1)-np.array(y0)))),dc,(c1-c0)*2
def pvt(g,t,obs):
 # Textbook least-squares reference receiver. Single-frequency, no perfect TEC correction.
 if len(obs)<4:return None
 sat=[];vel=[];p=[];v=[]
 for prn,code,doppler in obs:
  xyz,w,clk,dclk=known(g,prn,t,code)
  sat.append(xyz);vel.append(w);p.append(code+C*clk);v.append(-doppler*LAM+C*dclk)
 sat,vel=np.array(sat),np.array(vel)
 r=np.zeros(3);b=0.
 for _ in range(12):
  dist=np.linalg.norm(r-sat,axis=1)
  A=np.column_stack([(r-sat)/dist[:,None],np.ones(len(sat))])
  if np.linalg.matrix_rank(A)<4 or np.linalg.cond(A)>2000:return None
  change=np.linalg.lstsq(A,p-dist-b,rcond=None)[0];r+=change[:3];b+=change[3]
  if np.linalg.norm(change)<1e-5:break
 else:return None
 velocity=np.linalg.lstsq(A,v+np.sum(vel*A[:,:3],axis=1),rcond=None)[0]
 residual=np.sqrt(np.mean((p-np.linalg.norm(sat-r,axis=1)-b)**2))
 return [*r,*velocity[:3],b,velocity[3],residual]
def simulate(rows,conf,seed,session=None):
 if not rows:return [],[],[]
 if session is None:session={}
 if not session:
  session.update(orbit=GFZ(rows[0][1]),rng=np.random.default_rng(np.random.SeedSequence([seed,9])),prior={})
 g=session['orbit'];rng=session['rng']
 listobs=[];results=[];ref=[]
 for index,ut,t,xyz,v,stamp,arrival,clock,rate,axis in rows:
  for prn in g.gps:
   rho,tx,clk=g.range_to(prn,ut,xyz)
   if clk is None:continue
   los=(np.array(tx)-xyz)/rho
   elev=math.degrees(math.asin(np.clip(xyz@los/np.linalg.norm(xyz),-1,1)))
   if elev<conf['gnss_mask_deg']:continue
   cosang=float(np.clip(np.dot(los,axis),-1,1))
   angle=math.degrees(math.acos(cosang))
   if angle>conf['gnss_beam_deg']:continue
   power=max(1.e-5,max(0.,cosang)**conf['gnss_cosine_power'])
   plus,_,cp=g.range_to(prn,ut+.05,xyz+.05*v)
   minus,_,cm=g.range_to(prn,ut-.05,xyz-.05*v)
   range_rate=(plus-minus-C*(cp-cm))/.10
   listobs.append(dict(index=index,ut=ut,tag=t,rx=xyz,xyz=tx,stamp=stamp,arrival=arrival,prn=prn,rho=rho,clock=clock,rate=rate,
      clk=clk,elev=elev,drange=range_rate,off_axis=angle,power=power))
 # A functioning receiver reports an invalid fix even when no satellite is in the beam.
 tec=slant_tec(listobs) if listobs else []
 codes={};prior=session['prior']
 # Explicit clock model. Common receiver bias and unknown drift also affect PVT.
 for j,a in enumerate(listobs):
  prn=a['prn'];i=a['index'];ut=a['ut'];sin=max(.1,math.sin(math.radians(a['elev'])))
  gain=1/math.sqrt(max(.01,a['power']))
  ion=40.3e16*tec[j]/F**2
  noise=rng.normal()*conf['gnss_code_m']*gain
  # Correlated uncertainty on top of IRI climatology for unmodelled topside and small-scale structure.
  dt=ut-prior[prn][0] if prn in prior else 1e4
  k=math.exp(-dt/60)
  pert=k*prior.get(prn,(0,0,0))[1]+math.sqrt(1-k*k)*rng.normal()
  ion=max(0,ion+pert*conf['gnss_iono_zenith_m']/math.sqrt(sin))
  ion_rate=(ion-prior[prn][2])/dt if 0<dt<=15 else 0.
  prior[prn]=(ut,pert,ion)
  code=a['rho']+C*(a['clock']-a['clk'])+ion+noise
  # Carrier first-order ionospheric sign is opposite to code.
  doppler=-(a['drange']+C*a['rate']-ion_rate+conf['gnss_doppler_mps']*gain*rng.normal())/LAM
  results.append([i,a['stamp'],a['arrival'],prn,code,doppler])
  codes.setdefault(i,[]).append((prn,code,doppler))
  ref.append([i,a['tag'],prn,a['elev'],a['rho'],a['clk'],tec[j],ion,a['clock'],a['rate'],a['off_axis'],10*math.log10(a['power'])])
 pvtRows=[]
 for index,ut,t,xyz,v,stamp,arrival,clock,rate,axis in rows:
  obs=codes.get(index,[])
  # GNSS receiver clock is inferred jointly. Its oscillator only affects GPS
  # time tags and the unknown in PVT. Use the nominal tags, not receiver truth.
  z=pvt(g,ut+(stamp-t),obs)
  pvtRows.append([index,stamp,arrival,len(obs),int(z is not None),*(z if z is not None else ['']*9)])
 return results,pvtRows,ref
