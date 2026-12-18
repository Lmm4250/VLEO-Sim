"""2U instrumentation and standard interface adapter. No project trials or estimators are executed."""
from pathlib import Path
import csv,sys,datetime as dt,hashlib,json,os,math,argparse,shutil,importlib.metadata
import numpy as np
from scipy.spatial.transform import Rotation as Rot
from verify_models import config
from receiver import simulate as simulate12, REF_FIELDS,nav_files
from earthref import position_frames,rates
from mission import ROOT,T0,T1,HERE
from station import eligible
from gnss_plan13 import Tracking
OUT=ROOT/'数据'/'环境接口'
CHANNELS=('gyro','star','camera','gnss','tam','hk')
def dump(path,obj):path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
def digest(path):
 with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def table(path,columns,rows):
 with path.open('w',encoding='utf-8-sig',newline='') as f:
  w=csv.writer(f);w.writerow(columns.split(',') if isinstance(columns,str) else columns)
  w.writerows(rows)
def vec(x):return list(map(float,x))
def unit(x):return x/np.linalg.norm(x,axis=-1,keepdims=True)
def scalar(rot):return np.roll(rot.as_quat(canonical=True),1,axis=-1)
class Run:
 def __init__(self,key,contract=True):
  r=eligible(contract)
  if key and key!='latest':r=[rec for rec in r if rec[1]==key or rec[2].stem==key]
  if not r:raise ValueError('没有符合条件的记录。标准格式要求 GPS 注册、至少 100 s 连续记录和关闭故障的标志。旧航次或短记录可选通用时段。')
  _,self.key,self.p,self.tags=r[0];self.contract=contract
  self.configure()
  self.origin=30 if contract else 0
  with self.p.open(encoding='utf-8-sig') as f:
   names=next(f).strip().split(',')
   # A contract export reads only the necessary 100 s window; it cannot mix later observations.
   m=np.loadtxt(f,delimiter=',',ndmin=2,max_rows=5001 if contract else None)
  self.d={k:a for k,a in zip(names,m.T)}
  if len(names)!=m.shape[1] or len(self.d)!=len(names) or not np.isfinite(m).all():raise ValueError('列、缺失值或截断异常')
  self.n=len(m)
  d=self.d
  if np.max(np.abs(np.diff(d['ut_s'])-.02))>1e-5 or min(d['applied'])!=1 or (contract and self.n!=5001):
   raise ValueError('数据不满足 50 Hz 连续耦合物理条件')
  if float(self.tags['epoch_ut_s'])not in [T0,T1]:raise ValueError('当前只支持两套归档星历')
  self.zero=self.origin*50;self.t=(np.arange(self.n)-self.zero)/50
  self.bind()
 def configure(self,fixture=False):
  self.cfg=config(self.p.with_suffix('.ini'));self.seed=int(self.tags['seed'])
  self.camera_settings=self.p.with_suffix('.camera.ini')
  if not self.camera_settings.is_file():self.camera_settings=ROOT/'配置/camera.ini'
  camera_config=config(self.camera_settings)
  if self.cfg.keys()&camera_config.keys():raise ValueError('相机参数不得覆盖游戏已有的物理设置')
  self.cfg.update(camera_config)
  for k in ['gnss_phase_B_m','camera_center_B_m','gnss_axis_B']:
   val=np.asarray(self.cfg[k])
   if val.shape!=(3,) or np.linalg.norm(val)>1.001:raise ValueError('安装向量不正确 '+k)
  if np.linalg.norm(self.cfg['gnss_axis_B'])<1.e-6 or not 0<self.cfg['gnss_beam_deg']<=90 or not 0<=self.cfg['gnss_cosine_power']<=6:
   raise ValueError('GNSS 方向图参数无效')
  self.v12='clock_gm_ppm' in self.cfg
  self.v13=self.cfg.get('environment_version',0)>=13
  if self.v13 and not fixture and (not self.p.with_suffix('.camera.ini').is_file() or self.tags.get('environment_version')!='13'):
   raise ValueError('v13 航次缺少本次相机快照或版本标记')
  self.tracking=Tracking.from_config(self.cfg) if self.v13 else None
  self.sigma=self.cfg['clock_jitter_ms']*.001
  self.offset=self.cfg['clock_offset_ms']*.001
  self.drift=self.cfg['clock_drift_ppm']*1e-6
  self.gear=self.rng(18).normal(size=3)*self.cfg['camera_mount_urad']*1e-6
  shift=np.asarray(self.cfg.get('camera_mount_fixed_urad',[0,0,0]))
  if shift.shape!=(3,) or np.max(np.abs(shift))>200000:raise ValueError('相机固定安装角超出标定范围')
  self.gear+=1.e-6*shift
  self.rngs={name:self.rng(i)for i,name in enumerate(['gyro','star','camera','gnss','tam','hk'],21)}
  self.synchronised='channel_bias_us' in self.cfg
  biases=np.asarray(self.cfg.get('channel_bias_us',[0.]*6),float)*1e-6
  if biases.shape!=(6,)or np.max(abs(biases))>.5:raise ValueError('各设备时间偏差须为 6 项，绝对值不超过 500000 µs')
  self.channel_bias=dict(zip(CHANNELS,biases))
  self.tc=self.cfg.get('clock_temp_ppm_K',0.)*1.e-6
  if abs(self.tc)>1e-4 or self.sigma<0:raise ValueError('振荡器误差设置超出范围')
  for name in CHANNELS:
   latency=self.cfg.get('housekeeping_delay_s',.04)if name=='hk'else self.cfg.get(name+'_delay_s',.04)
   if not 0<=latency<=10:raise ValueError('参数超出范围 '+name+'_delay_s')
 def bind(self):
  d=self.d
  self.pos=self.v('*i_m');self.vel=self.v('v*_center_mps');self.rxe=self.v('*e_m')
  self.R=Rot.from_matrix(np.stack([self.v('b'+k+'_i_*')for k in 'xyz'],-1))
  self.omega=self.v('w*_b_radps')
  self.time0=float(d['ut_s'][self.zero])
  self.ticks=np.arange(self.zero,self.n,50)
  position_frames(self)
  self.exposure=np.zeros((self.n,3)) if 'mount_x_rad' not in d else self.v('mount_*_rad')
  self.RTN=np.stack([unit(self.pos),np.cross(unit(np.cross(self.pos,self.vel)),unit(self.pos)),unit(np.cross(self.pos,self.vel))],1)
  self.nom=Rot.from_matrix(self.RTN[:,[1,2,0],:].transpose(0,2,1)*np.array([1.,-1.,-1.]))
  self.rates=self.drift+self.tc*(d['T_core_K']-293.15)
  self.clock=self.offset+np.r_[0.,np.cumsum(self.rates[:-1]*.02)]
  if 'osc_bias_s' in d:self.clock=d['osc_bias_s'];self.rates=d['osc_rate']
 def v(self,s):return np.column_stack([self.d[s.replace('*',k)]for k in 'xyz'])
 def mounted(self,k,lever,instrument=None):
  drift=0.
  if instrument and instrument+'_shift_x_m' in self.d:
   lever=np.asarray(lever)+np.array([self.d[instrument+'_shift_'+a+'_m'][k] for a in 'xyz'])
   if instrument=='gnss':drift=np.array([self.d['gnss_drift_'+a+'_mps'][k] for a in 'xyz'])
  arm=self.R[k].apply(lever)
  velocity=self.R[k].apply(np.cross(self.omega[k],lever)+drift)
  rel=velocity-np.cross(rates(self,k),arm)
  return self.rxe[k]+self.ec[k].apply(arm),self.vxe[k]+self.ec[k].apply(rel)
 def gnss(self,k):
  p,v=self.mounted(k,self.cfg['gnss_phase_B_m'],'gnss')
  ins=np.asarray(self.cfg.get('gnss_mount_urad',[0.,0.,0.]),float)*1.e-6
  if ins.shape!=(3,) or np.max(np.abs(ins))>.2:raise ValueError('天线轴安装误差越界')
  if 'gnss_bend_x_rad' in self.d:ins+=np.array([self.d['gnss_bend_'+a+'_rad'][k]for a in 'xyz'])
  return p,v,(self.ec[k]*self.R[k]*Rot.from_rotvec(ins)).apply(unit(self.cfg['gnss_axis_B']))
 def rng(self,i):return np.random.default_rng(np.random.SeedSequence([self.seed,i]))
 def make_stamp(self,k,t,sensor,clock):
  if getattr(self,'v12',False):
   sample=getattr(self,'current_row',None)
   def read(key):return float(sample[key] if sample is not None else self.d[key][k])
   delay=self.cfg['housekeeping_delay_s' if sensor=='hk' else sensor+'_delay_s']
   return [float(t+clock+read(sensor+'_tag_s')),round(float(t+delay+read(sensor+'_bus_s')),12)]
  # Noise is linked to the acquisition index, never to the choice of export window.
  if self.synchronised:
   err=np.random.default_rng([self.seed,100+CHANNELS.index(sensor),int(k)]).normal()*self.sigma
  else:err=self.rngs[sensor].normal()*self.sigma
  delay=self.cfg.get('housekeeping_delay_s',.04) if sensor=='hk' else self.cfg.get(sensor+'_delay_s',.04)
  return [float(t+clock+self.channel_bias[sensor]+err),round(float(t+delay),12)]
 def stamp(self,n,sensor):
  t=self.t[n]
  return self.make_stamp(n,t,sensor,self.clock[n] if self.synchronised else self.offset+self.drift*t)
def star_projection(r,idx,state=None):
 # 42 Skymap. Synthetic inertial sky rotated once from catalog to the KSP I axes.
 # The absolute tie is declared explicitly. No ID from the input catalog goes into observations.
 if state is None:state={}
 if not state:state.update(sky=np.loadtxt(HERE/'NASA42/upstream/Model/Skymap07.txt',skiprows=1),rng=r.rng(43))
 sky=state["sky"]
 z=unit(np.array(r.cfg['star_axis_B']))
 aux=[0.,1.,0.]if abs(z[1])<.95 else [0.,0.,1.]
 x=unit(np.cross(aux,z));y=np.cross(z,x);c=np.column_stack((x,y,z))
 fixed=Rot.from_euler('z',-99.950408751145,degrees=True).apply(unit(sky[:,:3]))
 N=int(r.cfg.get('star_pixels',1024));f=(N/2)/math.tan(math.radians(.5*r.cfg.get('star_fov_deg',18.)))
 lim=r.cfg.get('star_mag_limit',6.5)
 rng=state['rng'];centroids=[];ids=[]
 bend=r.v('bend_*_rad');flex=r.v('star_mount_*_rad') if 'star_mount_x_rad' in r.d else r.v('flex_*_rad')
 rms=r.v('star_rms_*_rad') if 'star_rms_x_rad' in r.d else np.zeros_like(flex)
 dwell=r.cfg.get('star_exposure_ms',8.)*.001
 for tag,k,stamp,arr in idx:
  if r.d['star_valid'][k]!=1:continue
  if getattr(r,'synchronised',False):rng=np.random.default_rng([r.seed,43,k+getattr(r,'frame_offset',0)])
  # Project true attitude with a separate mount and centroid model. 42 solved star output remains separate.
  q=r.R[k]*Rot.from_rotvec(.15*bend[k]+.2*flex[k])*Rot.from_rotvec(np.asarray(r.cfg.get('star_mount_urad',[0.,0.,0.]))*1e-6)
  rays=fixed
  if r.cfg.get('star_aberration',0):
   from geography import apparent
   beta=np.array([r.d['star_beta_i'+a][k]for a in 'xyz'])
   if not 5e-5<np.linalg.norm(beta)<1.5e-4:raise ValueError('星光行差所需的观测者速度不在有效范围内')
   rays=apparent(fixed,beta)
  stars=q.inv().apply(rays)@c
  take=np.where((stars[:,2]>.85)&(sky[:,3]<=lim))[0]
  uv=f*stars[take,:2]/stars[take,2:]+(N-1)/2
  inside=np.where(((uv>=0)&(uv<N)).all(axis=1))[0]
  w=q.inv().apply(r.R[k].apply(r.omega[k]))@c
  rate=-np.cross(w,stars[take])
  trail=f*dwell*(rate[:,:2]-rate[:,2:]*stars[take,:2]/stars[take,2:])/stars[take,2:]
  spread=.2*f*np.linalg.norm(rms[k])
  for seq,j in enumerate(rng.permutation(inside)):
   sid=take[j];mag=sky[sid,3]
   photons=max(1.,1600.*(dwell/.008)*10**(-.4*(mag-6.)))
   sig=np.sqrt(.015**2+(1.1**2+spread**2+trail[j]**2/12)/photons) if getattr(r,'synchronised',False) else math.hypot(.015,1.1/math.sqrt(photons))
   px=uv[j]+rng.normal(size=2)*sig
   centroids.append([tag,stamp,arr,seq,*px,rng.poisson(photons)])
   ids.append([tag,seq,sid,*fixed[sid],mag])
 return centroids,ids
def star_centroids(r,idx,star_i,channel,truth):
 if getattr(r,'v12',False):
  from startracker import flight_spots
  centroids,ids=flight_spots(r,idx)
 else:centroids,ids=star_projection(r,idx)
 table(channel/'star_spots.csv','frame_id,device_s,arrival_s,spot,u_px,v_px,count_e',centroids)
 table(truth/'star_catalog_match.csv','frame_id,spot,skymap_row0,sx_i,sy_i,sz_i,mag',ids)
 return len(centroids)
def measurement(r,channel,truth):
 d=r.d;cfg=r.cfg;counts={}
 if r.v12:simulate=simulate12
 else:from receiver_legacy11 import simulate
 imu=r.v('imu_*_radps')
 raw=[];integ=[];times={}
 for k in range(r.zero+1,r.n):
  stamp,arr=r.stamp(k,'gyro');times[k]=(stamp,arr)
  if d['bus_power'][k]==1:raw.append([k-r.zero,stamp,arr,*imu[k]])
 table(channel/'gyro_50Hz.csv','id,device_s,arrival_s,wx_rad_s,wy_rad_s,wz_rad_s',raw)
 for k in r.ticks[1:]:
  ok=np.all(d['bus_power'][k-49:k+1])
  # Compose finite turns on SO(3) rather than summing large slew angles.
  acc=Rot.identity()
  if ok:
   for turn in Rot.from_rotvec(imu[k-49:k+1]*.02):acc=acc*turn
  integ.append([int(r.t[k]),*times[k],int(ok),*(acc.as_rotvec() if ok else ['']*3)])
 table(channel/'gyro_1s.csv','interval_end_id,device_s,arrival_s,valid,dtheta_x_rad,dtheta_y_rad,dtheta_z_rad',integ)
 counts.update(gyro_raw=len(raw),gyro_intervals=len(integ))
 rows=[];idx=[]
 if r.contract and abs(cfg['star_period_s']-2)>1.e-5:raise ValueError('标准接口要求星敏间隔为 2 s')
 for k in np.where((d['star_sample']==1)&(r.t>=0))[0]:
  stamp,arr=r.stamp(k,'star');tag=len(rows)
  valid=int(d['star_valid'][k])
  idx.append((tag,k,stamp,arr))
  rows.append([tag,stamp,arr,valid,int(d['star_mask'][k]),*([d['star_q'+j][k]for j in 'wxyz'] if valid else ['']*4)])
 table(channel/'star.csv','frame_id,device_s,arrival_s,valid,mask,q_IB_w,q_IB_x,q_IB_y,q_IB_z',rows)
 counts.update(star_epochs=len(rows),star_valid=sum(v[3]for v in rows),spots=star_centroids(r,idx,rows,channel,truth))
 points=[]
 required=[(t+r.origin)*50 for t in [-20,-15,-10,-5,0,60,65,70]]
 if r.contract and not r.synchronised:epochs=required
 else:
  epochs=range(0,r.n,max(1,round(cfg['gnss_period_s']*50)))
  if r.contract and (any(n not in epochs for n in required) or (not r.tracking.contract if r.v13 else cfg['gnss_blackout'])):raise ValueError('当前 GNSS 周期或中断不符合标准时序，请使用通用导出')
 for i,k in enumerate(epochs):
  t=r.t[k]
  if r.v13 and not r.tracking.permits(k):continue
  if not r.v13 and not r.contract and cfg['gnss_blackout'] and cfg['gnss_outage_start_s']<t<cfg['gnss_outage_end_s']:continue
  if not d['bus_power'][k]:continue
  stamp,arr=r.stamp(k,'gnss')
  xyz,vel,axis=r.gnss(k)
  points.append((i,d['ut_s'][k],t,xyz,vel,stamp,arr,r.clock[k] if r.synchronised else r.offset+r.drift*t,r.rates[k],axis))
 if r.synchronised:
  codes=[];pvt=[];ref=[];session={}
  for pt in points:
   raw,fix,reference=simulate([pt],cfg,r.seed,session)
   k=round((pt[2]+r.origin)*50)
   if r.contract and k not in required:continue
   for lines,target in ((raw,codes),(fix,pvt),(reference,ref)):
    for a in lines:
     if r.contract:a[0]=required.index(k)
     target.append(a)
 else:codes,pvt,ref=simulate(points,cfg,r.seed) if points else ([],[],[])
 table(channel/'gnss_L1.csv','epoch_id,device_s,arrival_s,prn,code_m,doppler_Hz',codes)
 table(channel/'gnss_PVT.csv','epoch_id,device_s,arrival_s,n_sv,valid,x_e_m,y_e_m,z_e_m,vx_e_m_s,vy_e_m_s,vz_e_m_s,clock_m,drift_m_s,postfit_m',pvt)
 table(truth/'gnss_channel.csv',REF_FIELDS if r.v12 else 'epoch_id,t_s,prn,elevation_deg,geometric_m,sat_clock_s,partial_slant_TECU,L1_code_delay_m,receiver_clock_s,rate_s_s,off_axis_deg,relative_gain_dB',ref)
 counts.update(gnss_epochs=len(pvt),gnss_valid=sum(x[4]for x in pvt),code_doppler_pairs=len(codes))
 return counts
def reference(r,truth):
 d=r.d;idx=r.ticks
 def cols(k,axes='xyz'):return [k+'_'+s for s in axes]
 accB=r.v('fa_*_N')/d['mass_kg'][:,None];accI=r.R.apply(accB)
 accRTN=np.einsum('nij,nj->ni',r.RTN,accI)
 fb=r.v('fa_*_N');tb=r.v('aero_*_Nm');vi=r.R.apply(r.v('vs_*_mps'))
 v_air_i=r.ec.inv().apply(r.v('v*e_mps'))-vi
 body=(r.nom.inv()*r.R).as_rotvec()
 field=['t_s','rho_kg_m3','T_K']+cols('v_rel_I_m_s')+cols('a_aero_I_m_s2')+cols('a_aero_RTN_m_s2','RTN')+cols('F_B_N')+cols('tau_B_Nm')
 field+=cols('delta_r_RTN_m','RTN')+cols('delta_v_RTN_m_s','RTN')+cols('r_I_m')+cols('v_I_m_s')+cols('r0_I_m')+cols('v0_I_m_s')
 field+=cols('q_IB','wxyz')+cols('omega_BI_B_rad_s')+cols('body_rotvec_rad')+['q_Pa','area_proj_m2','Cd_proj','Kn_proxy','drag_N']+cols('wind_I_m_s')
 rows=[]
 for k in idx:
  # Keep unpaired fields empty. This is a single physical run, no fictitious zero baseline.
  row=[int(r.t[k]),d['rho_kgm3'][k],d['T_K'][k],*vi[k],*accI[k],*accRTN[k],*fb[k],*tb[k],*(['']*6),*r.pos[k],*r.vel[k],*(['']*6),
    *scalar(r.R[k]),*r.omega[k],*body[k],d['q_Pa'][k],d['area_drag_m2'][k],d['cd'][k],d['Kn'][k],d['drag_N'][k],*v_air_i[k]]
  assert len(row)==len(field)==54
  rows.append(row)
 table(truth/'参考载荷.csv',field,rows)
 fb2=r.v('bias_*_radps');m=r.v('bend_*_rad')+r.exposure+r.gear
 table(truth/'sensors.csv','t_s,ut_s,gyro_bias_x,gyro_bias_y,gyro_bias_z,cam_tilt_x,cam_tilt_y,cam_tilt_z,star_mask,hold,limits,bus_power',
   ([r.t[k],d['ut_s'][k],*fb2[k],*m[k],d['star_mask'][k],d['hold'][k],d['limits'][k],d['bus_power'][k]]for k in idx))
 return len(rows)
def check(folder,contract):
 t=folder/'仅评分参考';m=folder/'观测'
 for p in m.glob('*.csv'):
  with p.open(encoding='utf-8-sig')as f:rows=list(csv.DictReader(f))
  if not rows:continue
  for k in rows[0]:
   if k.startswith(('true','truth','rho','F_B','tau_','bias_','wind_','r_I_','star_id','xyz_','ut_s')):raise ValueError('观测通道含参考列 '+k)
  assert all(float(b['arrival_s'])>=float(a['arrival_s'])for a,b in zip(rows,rows[1:])),p
 with (t/'参考载荷.csv').open(encoding='utf-8-sig')as f:vv=list(csv.DictReader(f))
 if contract:
  assert [int(z['t_s'])for z in vv]==list(range(71))
  assert len(list(csv.DictReader((m/'gyro_1s.csv').open(encoding='utf-8-sig'))))==70
  assert len(list(csv.DictReader((m/'star.csv').open(encoding='utf-8-sig'))))==36
  with (m/'gnss_PVT.csv').open(encoding='utf-8-sig') as f:
   for row in csv.DictReader(f):
    assert int(row['epoch_id']) in range(8)
 return True
def valid_export_file(folder,name,h):
 if not isinstance(name,str) or not isinstance(h,str) or len(h)!=64:return False
 if not name or ':' in name or '\\' in name or any(v in ('','.','..')for v in name.split('/')):return False
 p=folder/name
 return p.resolve()==p and p.is_relative_to(folder) and p.is_file() and digest(p)==h

def reusable(z,request,key):
 # Each prior copy is self-contained. Preserve damage for diagnosis and try another copy.
 try:
  meta=z/'manifest.json'
  if z.resolve()!=z or meta.resolve()!=meta or not meta.is_file() or meta.stat().st_size>4*1024**2:return False
  old=json.loads(meta.read_text(encoding='utf-8-sig'))
  if (not isinstance(old,dict) or old.get('request')!=request or old.get('run')!=key
     or old.get('schema')!='VLEO2U-interface/1.1'):return False
  files=old.get('sha256')
  if not isinstance(files,dict) or not files or len(files)>256:return False
  required={'观测/'+name+'.csv' for name in ('gnss_L1','gnss_PVT','gyro_1s','gyro_50Hz','star','star_spots')}
  required.update('仅评分参考/'+name for name in ('camera.ini','physics.ini','参考载荷.csv','sensors.csv','标记.json'))
  if request['camera']:required.update(('观测/camera.csv','仅评分参考/tiles.csv','仅评分参考/camera_reference.csv'))
  if not required.issubset(files):return False
  if not all(valid_export_file(z,p,h) for p,h in files.items()):return False
  if {p.relative_to(z).as_posix() for p in z.rglob('*') if p.is_file() and p!=meta}!=set(files):return False
  if request['camera']:
   with (z/'观测/camera.csv').open(encoding='utf-8-sig',newline='') as f:
    names={'观测/'+row['file'] for row in csv.DictReader(f) if row['valid']=='1'}
   if names!={k for k in files if k.endswith('.npz')} or len(names)!=old['counts']['camera_valid']:return False
   if names and '相机读数.html' not in files:return False
   with (z/'仅评分参考/tiles.csv').open(encoding='utf-8-sig',newline='') as f:
    for row in csv.DictReader(f):
     path=row['path']
     if not path.startswith('地表影像/') or not valid_export_file(ROOT,path,row['sha256']):return False
  return True
 except (ValueError,TypeError,RuntimeError,KeyError,OSError,OverflowError,csv.Error,AttributeError):return False

def export(key='latest',contract=True,camera=True):
 r=Run(key,contract)
 name=r.key+('_标准'if contract else '_通用')
 out=OUT/name
 # Existing successful exports are never overwritten, reuse when adapter, inputs and options match.
 inputs=[r.p,r.p.with_suffix('.txt'),r.p.with_suffix('.ini'),Path(__file__),HERE/'receiver.py',HERE/'IRI2020/VLEOIRI.exe',HERE/'verify_models.py']
 from sp3 import PRODUCTS
 inputs+=[HERE/'sp3.py',HERE/'mission.py',HERE/'NASA42/upstream/Model/Skymap07.txt',ROOT/'下载'/PRODUCTS[float(r.tags['epoch_ut_s'])][0],r.camera_settings]
 inputs+=[HERE/'earthref.py',HERE/'gnss_plan13.py']
 if r.v13:
  inputs.extend([r.p.with_suffix('.uncertainty.json'),r.p.with_suffix('.desk.json'),HERE/'scene13.py'])
 if r.v12:
  inputs.extend([r.p.with_suffix('.spots'),HERE/'startracker.py',HERE/'VLEOStarTracker.cs',HERE/'VLEOStarTracker.exe',*nav_files(r.time0),ROOT/'数据/地球定向/earth.csv'])
 else:inputs.extend([HERE/'receiver_legacy11.py',HERE/'sp3_legacy11.py'])
 inputs.extend(p for p in (HERE/'IRI2020').iterdir() if p.suffix.lower() in ('.dat','.asc'))
 if r.cfg.get('star_aberration',0):inputs.extend([HERE/'geography.py',ROOT/'数据/天体星历/sun_moon.csv'])
 if camera:
  from detector import data_files,tiles,validate
  validate(r.cfg)
  inputs+=data_files(r)
 hashes={f.relative_to(ROOT).as_posix():digest(f)for f in set(inputs)}
 request={'inputs':hashes,'mode':'contract'if contract else 'general','camera':camera,
          'runtime':{'python':sys.version.split()[0],**{m:importlib.metadata.version(m) for m in ('numpy','scipy','Pillow')}}}
 if camera:request['tile_inventory']=hashlib.sha256(json.dumps(tiles(),sort_keys=True).encode()).hexdigest()
 if out.exists():
  for z in [out,*sorted(OUT.glob(name+'_*'))]:
   if reusable(z,request,r.key):return z
  out=OUT/(name+'_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f'))
 out.mkdir(parents=True);obs=out/'观测';truth=out/'仅评分参考';obs.mkdir();truth.mkdir()
 shutil.copyfile(r.camera_settings,truth/'camera.ini')
 shutil.copyfile(r.p.with_suffix('.ini'),truth/'physics.ini')
 counts=measurement(r,obs,truth)
 counts['reference_rows']=reference(r,truth)
 if camera:
  from detector import render
  counts.update(render(r,obs,truth))
 assert check(out,contract)
 dump(truth/'标记.json',dict(source=str(r.p.relative_to(ROOT)),source_UT_s=r.time0,clock_seed=r.seed,mount_rad=vec(r.gear),saved_game=r.tags['save'],
  handoff=r.tags['handoff_stable'],vacuum_pair=False,space_available=bool(r.d.get('iri_ok',np.array([0])).min()),initial_RTN_from_I=r.RTN[r.zero].tolist()))
 manifest=dict(schema='VLEO2U-interface/1.1',request=request,counts=counts,completed_local=dt.datetime.now().isoformat(timespec='seconds'),
   run=r.key,simulator=r.tags.get('source'),nominal_flags={k:r.tags.get(k) for k in ('fault_injection','testflight')},
   time_base='arrival_s = acquisition + channel latency + recorded transport. Device times include drift, offset, jitter. Filter by arrival_s.',
   pairing=False,real_flight=False,registration='synthetic simulation sample',
   epoch='1951-01-01 00:00 + KSP UT; UTC approximation',axes='B=(T,-N,-R) nominal, q_IB scalar first. I is simulation inertial. '+('E follows ITRF with IERS Earth orientation, ie_ij maps I to E.' if r.v12 else 'E is RSS rotating.'),
   scoring_only='仅评分参考',allowed_inputs='观测',gps_product='Signals GFZ + ANTEX, receiver BRDC, GPS-UTC 18 s in May 2024.' if r.v12 else 'GFZ IGS20 SP3, 300 s header spacing, transmit-time and Earth rotation corrections. GPS-UTC 18 s in May 2024.',
   limitations=['No vacuum pairing. delta and r0/v0 deliberately empty.','Simulation inertial frame, distinct from ICRF.','Traces are simulated, not flight observations.'],
   sha256={f.relative_to(out).as_posix():digest(f)for f in out.rglob('*')if f.is_file()})
 manifest['tracking']=r.tracking.metadata(r.origin) if r.v13 else {'legacy':True,'contract_downselection_only':bool(contract)}
 dump(out/'manifest.json',manifest)
 return out
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--run',default='latest');ap.add_argument('--all-times',action='store_true');ap.add_argument('--no-camera',action='store_true');ap.add_argument('--list',action='store_true')
 a=ap.parse_args()
 if a.list:
  for x in eligible(not a.all_times):print(x[1])
 else:print(export(a.run,not a.all_times,not a.no_camera))

