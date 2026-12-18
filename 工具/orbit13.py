"""Independent propagation using unmodified Brahe Rust bindings, no KSP or research process.
The local wheel is authenticated before import. EOP and static field data are shared inputs.
No position/velocity after the first sample is provided to the independent dynamics.
"""
import argparse,hashlib,importlib.util,json,math,os,re,sys,zipfile
from pathlib import Path
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'下载/独立校核13'
EARTH=ROOT/'下载/地球定向'
EOP=EARTH/'finals2000A.all'
SRC=EARTH/'EGM2008.head'
GFC=DATA/'EGM2008n280.gfc'
PYD=DATA/'packages/brahe/_brahe.cp314-win_amd64.pyd'
WHEEL=DATA/'brahe-1.10.0-cp314-cp314-win_amd64.whl'
EXPECTED='725cde349e358bc24dd3368c11c146e37a40f8bc2cd5c33288db829bf9bca450'
Z=math.radians(99.950408751145)
Q=np.array([[math.cos(Z),-math.sin(Z),0],[math.sin(Z),math.cos(Z),0],[0,0,1.]])
T0=2314872000.
def digest(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def require(condition,err):
 if not condition:raise ValueError(err)
def authenticate():
 require(digest(WHEEL)==EXPECTED,'Brahe wheel mismatch')
 with zipfile.ZipFile(WHEEL) as w:require(w.read('brahe/'+PYD.name)==PYD.read_bytes(),'native module mismatch')
 # Never insert the wheel's package path on sys.path (logging.py would shadow stdlib).
 os.environ['BRAHE_CACHE_DIR']=os.environ['XDG_CACHE_HOME']=str(DATA/'cache')
 spec=importlib.util.spec_from_file_location('_brahe',PYD)
 b=importlib.util.module_from_spec(spec);spec.loader.exec_module(b)
 h,c=SRC.read_text(encoding='ascii').split('end_of_head')
 h=re.sub('max_degree +2190','max_degree 280',h)
 rows=[l.replace('d','e') for l in c.splitlines()[1:] if int(l.split()[1])<=280]
 require([tuple(map(int,l.split()[1:3])) for l in rows]==[(n,m) for n in range(281) if n!=1 for m in range(n+1)],'missing or duplicate gravity term')
 generated=(h+'end_of_head\n'+'\n'.join(rows)+'\n').encode('ascii')
 if not GFC.exists():GFC.write_bytes(generated)
 require(generated==GFC.read_bytes().replace(b'\r\n',b'\n'),'degree 280 truncation differs from original EGM2008')
 b.set_global_eop_provider_from_file_provider(b.FileEOPProvider.from_standard_file(str(EOP),True,'Error'))
 m=b.GravityModel.from_file(str(GFC))
 require(m.gm==398600441500000. and m.radius==6378136.3 and m.n_max==m.m_max==280 and abs(m.get_c(2,0)+.000484165143790815)<1e-17,'gravity normalization')
 m.precompute_clenshaw_coefficients()
 return b,m
def epoch(b,ut):
 elapsed=float(ut)-T0
 require(0<=elapsed<=8500 or 172800<=elapsed<=181300,'outside supported UTC dates')
 return b.Epoch.from_string('2024-05-09T12:00:00Z')+elapsed
def gravity(b,m,ep,x):
 C=b.rotation_eci_to_ecef(ep)
 return (b.accel_gravity_spherical_harmonics_clenshaw(x[:3],C,m,280,280)+b.accel_relativity(x)
         +b.accel_third_body_sun(ep,x[:3])+b.accel_third_body_moon(ep,x[:3]))
def propagate(b,m,t0,t,external,initial,checks,step):
 calls=0
 def rhs(s,x,_):
  nonlocal calls
  calls+=1
  require(-1.e-5<=s<=t[-1]+1.e-5,'integration outside load segment')
  k=max(1,min(len(t)-1,int(np.searchsorted(t,s))))
  a=(s-t[k-1])/(t[k]-t[k-1])
  u=external[k-1]+a*(external[k]-external[k-1])
  y=np.empty(6);y[:3]=x[3:];y[3:]=gravity(b,m,t0+float(s),x)+u
  return y
 cfg=(b.NumericalPropagationConfig.default().with_method(b.IntegrationMethod.RKF78)
      .with_initial_step(step/2).with_max_step(step).with_abs_tol(2.e-8).with_rel_tol(1.e-11))
 p=b.NumericalPropagator(t0,initial.copy(),rhs,cfg)
 traj=[]
 for s in checks:
  p.propagate_to(t0+float(s))
  traj.append(p.current_state().copy())
 traj=np.array(traj)
 require(np.isfinite(traj).all() and calls>=checks[-1]/step,'nonfinite or too few evaluations')
 return traj,calls
def test(b,m):
 # Check the exact straight-line solution and verify callback times across successive calls.
 e=epoch(b,T0);x=np.arange(6,dtype=float);times=[]
 def straight(s,x,_):
  times.append(s)
  return np.r_[x[3:],0.,0.,0.]
 p=b.NumericalPropagator(e,x,straight,b.NumericalPropagationConfig.default())
 for sec in [10.,20.]:
  p.propagate_to(e+sec);np.testing.assert_allclose(p.current_state()[:3],x[:3]+sec*x[3:],atol=1e-10,rtol=0)
  require(abs(max(times)-sec)<1.e-7,'relative times across checkpoints')
 # Compare EOP without importing any game code into the numerical equations.
 from earthref import reference
 vals=[]
 for u in [T0,T0+6400,T0+172800,T0+179200]:
  vals.append(np.linalg.norm(b.rotation_eci_to_ecef(epoch(b,u))@Q-reference(u)[0]))
 require(max(vals)<1e-8,'EOP comparison')
 t=np.arange(6001)/50
 state=np.array([6596000.,0.,0.,0.,5000.,5960.])
 checks=np.array([30.,60.,90.,120.]);a=np.zeros((len(t),3));a[:,1]=-1e-4
 fine,_=propagate(b,m,e,t,a,state,checks,1.)
 coarse,_=propagate(b,m,e,t,a,state,checks,2.)
 noforce,_=propagate(b,m,e,t,np.zeros_like(a),state,checks,2.)
 err=np.linalg.norm(fine[:,:3]-coarse[:,:3],axis=1).max()
 signal=np.linalg.norm(fine[-1,:3]-noforce[-1,:3])
 require(err<1e-3 and .68<signal<.76,'independent test step size or force response')
 print('PASS Brahe 1.10.0, EOP matrix',max(vals),'synthetic step delta m',err,'remove acceleration m',signal)
def read(p):
 fields=['ut_s','mass_kg','applied','physics_dt_s','mu_m3s2']
 for name in ('*i_m','v*i_mps','f*_i_N','grav_ocean_*_mps2','grav_solid_*_mps2','v*_center_mps'):
  fields.extend(name.replace('*',j) for j in 'xyz')
 fields.extend('ie_'+str(i)+str(j) for i in range(3) for j in range(3))
 with p.open(encoding='utf-8-sig') as file:
  header=file.readline().strip().split(',')
  arr=np.loadtxt(file,delimiter=',',usecols=[header.index(f) for f in fields])
 require(arr.ndim==2 and arr.shape[1]==32 and len(arr)>50 and np.isfinite(arr).all(),'data shape/finite check')
 require(max(abs(np.diff(arr[:,0])-.02))<1.e-5 and np.all(arr[:,2]==1) and np.all(abs(arr[:,1]-3.2)<1.e-5),'incomplete history')
 require(np.max(abs(arr[:,3]-.02))<1.e-6,'physics step')
 return arr
# Pre-flight consistency limits. These are engineering regression checks, not flight-accuracy bounds.
LIMITS={'short':dict(position_m=3.,velocity_mps=.03,step_delta_m=.08,step_delta_mps=.002,eop_frobenius=1e-8),
        'lap':dict(position_m=150.,velocity_mps=.25,step_delta_m=2.,step_delta_mps=.005,eop_frobenius=1e-8)}
def evaluate(b,m,key):
 require(re.fullmatch(r'KSP-RO\.VLEO_Principia_\d{8}_\d{6}_\d{3}',key),'invalid flight key')
 p=ROOT/'KSP-RO/OrbitData'/(key.partition('.')[2]+'.csv')
 tags=dict(l.split('=',1) for l in p.with_suffix('.txt').read_text(encoding='utf-8-sig').splitlines() if '=' in l)
 require(tags.get('environment_version')=='13' and tags.get('stop_reason') in ('complete','lap'),'unfinished or previous environment')
 a=read(p);t=a[:,0]-a[0,0];ep=epoch(b,a[0,0]);epoch(b,a[-1,0])
 lap=tags['stop_reason']=='lap'
 require((lap and 4900<t[-1]<5900) or (not lap and 99<t[-1]<200),'duration outside validation plan')
 # Game-specific native velocity is half a central-gravity kick ahead of the position.
 # No position fit, clock correction, restart or updated initial condition.
 pos=a[:,5:8];raw=a[:,8:11]
 vel=raw+pos*(.5*a[:,3]*a[:,4]/np.linalg.norm(pos,axis=1)**3)[:,None]
 ext=(a[:,11:14]/a[:,1,None]+a[:,14:17]+a[:,17:20])@Q.T
 ids=np.unique(np.r_[np.arange(1500 if lap else 250,len(t)-1,1500 if lap else 250),len(t)-1])
 ref=np.column_stack((pos@Q.T,vel@Q.T))
 fine,fc=propagate(b,m,ep,t,ext,ref[0],t[ids],1.)
 coarse,cc=propagate(b,m,ep,t,ext,ref[0],t[ids],2.)
 records=[]
 for j,k in enumerate(ids):
  C=b.rotation_eci_to_ecef(ep+float(t[k]))@Q
  r,v=ref[k,:3],ref[k,3:]
  R=r/np.linalg.norm(r);H=np.cross(r,v);N=H/np.linalg.norm(H)
  diff=fine[j]-ref[k]
  records.append(dict(row=int(k),ut_relative_s=t[k],position_m=np.linalg.norm(diff[:3]),velocity_mps=np.linalg.norm(diff[3:]),
    position_RTN_m=(np.array([R,np.cross(N,R),N])@diff[:3]).tolist(),
    step_delta_m=np.linalg.norm(fine[j,:3]-coarse[j,:3]),step_delta_mps=np.linalg.norm(fine[j,3:]-coarse[j,3:]),
    logged_velocity_difference_mps=np.linalg.norm(fine[j,3:]-Q@a[k,20:23]),
    eop_frobenius=np.linalg.norm(C-a[k,23:].reshape(3,3))))
 limits=LIMITS['lap' if lap else 'short'];peaks={k:max(d[k] for d in records) for k in limits}
 bad={k:v for k,v in peaks.items() if not 0<=v<limits[k]}
 info=dict(run=key,passed=not bad,limits=limits,maxima=peaks,rows=len(t),flight_sha256=digest(p),
  independent='Brahe 1.10.0 Rust, RKF78 continuous propagation, 1 s / 2 s maximum step, IERS, EGM2008 280x280 Clenshaw, PN, analytic Moon and Sun',
  shared='Initial state, absolute dates, field coefficients and EOP source. Replay of non-gravitational acceleration and ocean/solid time-varying tides, linear interpolation in UT. No independent validation of aerodynamic coefficients or vehicle truth.',
  inertial_velocity='native minus half central kick, no fit',evaluations=[fc,cc],checkpoints=records,
  sha256={f.relative_to(ROOT).as_posix():digest(f) for f in [WHEEL,PYD,SRC,EOP,GFC,Path(__file__).resolve()]})
 print(key,json.dumps(peaks,ensure_ascii=False))
 require(not bad,'Brahe propagation regression '+str(bad))
 from verify_interface import write_report
 write_report('2U_独立传播',info,13)
 return info
if __name__=='__main__':
 ap=argparse.ArgumentParser();group=ap.add_mutually_exclusive_group(required=True)
 group.add_argument('--key');group.add_argument('--self-test',action='store_true');args=ap.parse_args()
 b,m=authenticate()
 if args.self_test:test(b,m)
 else:evaluate(b,m,args.key)
