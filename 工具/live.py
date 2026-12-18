"""Local, step-locked observation generator. Only active for an explicit -Controller.
The private adapter holds the simulation reference. A user callback receives a
fresh JSON-value copy and delivered image arrays. This is a data contract for
trusted local code, not an OS security sandbox.
"""
from pathlib import Path
import sys, os, contextlib, math, time, json, traceback, heapq, copy, hashlib
from concurrent.futures import ThreadPoolExecutor
from collections import Counter, defaultdict
HERE=Path(__file__).resolve().parent
if str(HERE) not in sys.path:sys.path.insert(0,str(HERE))
from observations import ROOT, Run, dump, digest, unit, star_projection
from detector import Detector, validate
from gnss_plan13 import Tracking
from receiver import simulate
import numpy as np

PILOT=ROOT/'控制器'/'本机控制器.py'
DEST=ROOT/'数据'/'在线控制'
MODES={'hold':0,'replace':1,'add':2,'voltage':3}

def lines(value):
 return json.dumps(value,ensure_ascii=False,separators=(',',':'),allow_nan=False)

def parse(cmd):
 if not isinstance(cmd,dict) or not set(cmd)<=set(('mode','torque_B_Nm','dipole_B_Am2','motor_voltage_V')) or cmd.get('mode') not in MODES:
  raise ValueError('指令须使用约定字段与模式')
 code=MODES[cmd['mode']]
 if code==3 and ('motor_voltage_V' not in cmd or 'torque_B_Nm' in cmd) or code!=3 and 'motor_voltage_V' in cmd:
  raise ValueError('逐轮端电压模式只能使用 motor_voltage_V，不得混用力矩')
 def vec(key):
  a=cmd.get(key,[0.,0.,0.])
  if not isinstance(a,(list,tuple)) or len(a)!=3 or any(isinstance(x,(bool,str)) for x in a):raise ValueError(key+' 需要三轴数值')
  v=list(map(float,a))
  if not math.hypot(*v)<=(100. if key=='motor_voltage_V' else 5.0) or code==0 and any(v):raise ValueError(key+' 数值或模式无效')
  return v
 return code,vec('motor_voltage_V' if code==3 else 'torque_B_Nm'),vec('dipole_B_Am2')

def save_dn(dn):
 if dn is None:return None
 a=np.ascontiguousarray(dn,dtype='<u2')
 a.setflags(write=False)
 return a

class Stream:
 def __init__(self,source,out):
  self.src=source;self.out=out
  r=self.r=Run.__new__(Run);r.p=source;r.contract=False;r.origin=r.zero=0
  r.tags=dict(l.split('=',1) for l in source.with_suffix('.txt').read_text(encoding='utf-8-sig').splitlines() if '=' in l)
  if r.tags['bus']!='VLEO2U' or r.tags['gps_start_registered']!='True' or r.tags.get('fault_injection')!='False':
   raise ValueError('需要已注册 GPS 且不含故障的 2U 航次')
  r.configure();c=r.cfg;validate(c)
  self.camera_period=round(c['camera_period_s']*50)
  self.tracking=Tracking.from_config(c)
  self.gps_period=self.tracking.period
  if not 1<=self.gps_period<=180000 or abs(c['gnss_period_s']*50-self.gps_period)>1e-7:raise ValueError('GPS 采样周期须为 0.02 s 的正整数倍')
  for key in ('gyro_delay_s','star_delay_s','camera_delay_s','gnss_delay_s','tam_delay_s','housekeeping_delay_s'):
   if not 0<=c.get(key,.04)<=10:raise ValueError(key)
  if not .001<=c.get('wheel_readout_rpm',1)<=1000:raise ValueError('wheel_readout_rpm')
  if c['camera_delay_s']/c['camera_period_s']*2*c['sensor_width_px']*c['sensor_height_px']>192*1024**2:raise ValueError('待交付的图像队列超过 192 MiB')
  self.gnss_session={};self.star_session={};self.cam=None
  self.n=-1;self.start_ut=None;self.actions=0;self.serial=0;self.queue=[]
  self.drift_sum=0.
  self.count=Counter();self.duration=defaultdict(list)
  self.t0=time.perf_counter();self.raw=source.open(encoding='utf-8-sig')
  self.star_file=source.with_suffix('.spots').open(encoding='ascii') if r.v12 else None
  self.keys=next(self.raw).strip().split(',')
  if len(self.keys)!=len(set(self.keys)):raise ValueError('字段重复')
  self.sensor_workers={name:ThreadPoolExecutor(max_workers=1,thread_name_prefix=name) for name in ('camera','gnss')}
  self.obs=(out/'到达观测.jsonl').open('x',encoding='utf8')
  self.cmd=(out/'控制指令.jsonl').open('x',encoding='utf8')
  self.pilot_text=PILOT.read_bytes()
  self.signature=hashlib.sha256(self.pilot_text).hexdigest()
  env={'__name__':'local_controller','__file__':str(PILOT)}
  exec(compile(self.pilot_text,str(PILOT),'exec'),env)
  self.callback=env['step']
 def snapshot(self,frame,d):
  r=copy.copy(self.r);r.n=1;r.frame_offset=frame;r.t=np.array([frame/50])
  r.d={key:np.array([v])for key,v in d.items()}
  r.bind()
  return r
 def image(self,r):
  start=time.perf_counter()
  if self.cam is None:self.cam=Detector(r)
  else:self.cam.r=r
  dn,_=self.cam.simulate(0)
  self.duration['camera'].append(time.perf_counter()-start)
  return save_dn(dn)
 def fix(self,r,epoch,stamp,arr):
  start=time.perf_counter()
  c=r.cfg;t=r.t[0];p,v,axis=r.gnss(0);ut=r.d['ut_s'][0]
  simulate_now=simulate
  if not r.v12:from receiver_legacy11 import simulate as simulate_now
  codes,pvt,_=simulate_now([(epoch,ut,t,p,v,stamp,arr,r.captured_clock,r.rates[0],axis)],c,r.seed,self.gnss_session)
  x=pvt[0]
  sol=dict(pos_E_m=list(x[5:8]),vel_E_m_s=list(x[8:11]),bias_m=x[11],drift_m_s=x[12],postfit_m=x[13]) if x[4] else None
  self.duration['gnss'].append(time.perf_counter()-start)
  return dict(valid=x[4],channels=[dict(prn=a[3],code_m=a[4],doppler_Hz=a[5]) for a in codes],pvt=sol)
 def push(self,sensor,k,t,extras=None,later=None):
  r=self.r;shift=.02 if sensor=='hk' else 0.
  device,arr=r.make_stamp(self.n,t+shift,sensor,self.clock+self.rate*shift)
  event=dict(sensor=sensor,id=int(k),device_s=float(device),arrival_s=arr)
  if extras:event.update(extras)
  task=None if later is None else later(event['device_s'],arr)
  self.serial+=1;heapq.heappush(self.queue,(arr,self.serial,event,task))
 def observe(self):
  row=self.raw.readline()
  if not row.endswith('\n'):raise ValueError('物理行没有完整写入')
  a=np.fromstring(row,sep=',')
  if len(a)!=len(self.keys) or not np.isfinite(a).all():raise ValueError('物理输入损坏')
  d=dict(zip(self.keys,a));self.n+=1;k=self.n;t=k/50
  if not k:self.start_ut=d['ut_s']
  if abs(d['t_s']-t)>.02 or (k and abs(d['step_s']-.02)>1e-5) or not d['applied']:raise ValueError('物理时钟不连续')
  c=self.r.cfg
  self.clock=self.r.offset+self.drift_sum
  self.rate=self.r.drift+self.r.tc*(d['T_core_K']-293.15)
  self.drift_sum+=self.rate*.02
  self.r.current_row=d
  if self.r.v12:self.clock=d['osc_bias_s'];self.rate=d['osc_rate']
  def xyz(fmt):return [float(d[fmt.replace('*',s)]) for s in 'xyz']
  on=d['bus_power']==1
  if k and on:self.push('gyro',k,t,dict(rate_rad_s=xyz('imu_*_radps')))
  if d['tam_sample']:
   mask=int(d['tam_mask'])
   self.push('tam',k,t,dict(valid=int(not mask),mask=mask,field_T=xyz('tam_*_T') if not mask else None))
  if k%5==0 and on:
   quantum=c.get('wheel_readout_rpm',1)
   rpm=[round(z*30/math.pi/quantum)*quantum for z in xyz('spin_*_radps')]
   # Spin is sampled at the start; convert the measured speed to the end of this physics step for housekeeping.
   if 'axis_x_Nm' in d:
    rpm=[round(z*c['rpm_at_capacity']/float(self.r.tags['capacity_Nms'])/quantum)*quantum for z in xyz('h*_Nms')]
   readout={}
   if 'motor_end_x_A' in d and c.get('motor_electrical',0):
    readout['motor_current_A']=[round(a,4) for a in xyz('motor_end_*_A')]
    readout['motor_voltage_V']=[round(a,3) for a in xyz('motor_applied_*_V')]
   self.push('hk',k,t,dict(**readout,wheel_rpm=rpm,volts=round(float(d['cell_V']),3),current_A=round(float(d['cell_A']),3),
       temperature_K=round(float(d['T_core_K']),1),limits=int(d['limits']),drive_mask=int(d.get('drive_mask',0)),eps_mask=int(d['eps_mask'])))
  star=bool(d['star_sample'])
  gps=on and self.tracking.permits(k)
  camera=k%self.camera_period==0
  if not (star or gps or camera):return
  s=self.snapshot(k,d)
  s.captured_clock=self.clock
  if star:
   valid=int(d['star_valid']);tag=round(t/c['star_period_s'])
   if self.star_file is None:
    spots=star_projection(s,[(tag,0,0,0)],self.star_session)[0] if valid else []
    points=[[float(z[4]),float(z[5]),float(z[6])]for z in spots]
   else:
    from startracker import read_spots
    spots=read_spots(self.star_file,k,int(d['star_count']))
    points=spots.tolist() if valid else []
   self.push('star',tag,t,dict(valid=valid,mask=int(d['star_mask']),q_IB_wxyz=[float(d['star_q'+i])for i in 'wxyz'] if valid else None,
     spots_px_e=points))
  if gps:
   eid=k//self.gps_period
   self.push('gnss',eid,t,later=lambda stamp,arr:self.sensor_workers['gnss'].submit(self.fix,s,eid,stamp,arr))
  if camera:
   self.push('camera',k//self.camera_period,t,dict(bits=int(c['camera_bits']),exposure_ms=c['camera_exposure_ms'],readout_ms=c['camera_readout_ms'],
     valid=0,status='no_power'),(lambda *_:self.sensor_workers['camera'].submit(self.image,s)) if on else None)
 def step(self,frame):
  if frame!=self.actions*5:raise ValueError('控制周期不连续')
  while self.n<frame:self.observe()
  now=frame/50;events=[];images={}
  while self.queue and self.queue[0][0]<=now:
   _,_,e,future=heapq.heappop(self.queue)
   if future is not None:
    start=time.perf_counter();answer=future.result()
    self.duration['wait'].append(time.perf_counter()-start)
    if e['sensor']=='camera':
     if answer is None:e['status']='outside_surface'
     else:
      e.update(valid=1,status='ok',shape=list(answer.shape),dn_sha256=hashlib.sha256(answer).hexdigest())
      images[e['id']]=answer
    else:e.update(answer)
   events.append(e)
   self.count[e['sensor']]+=1
   if 'valid' in e:self.count[e['sensor']+'_valid']+=e['valid']
  # Only a received PVT solution may update the built-in orbit guide. Its
  # receiver time tag is corrected by its OWN clock solution.
  correction=[-1.,0.,0.,0.,0.,0.,0.]
  for event in events:
   if event['sensor']=='gnss' and event['valid']:
    pv=event['pvt'];age=now-event['device_s']+pv['bias_m']/299792458.
    if 0<=age<11:correction=[float(age),*pv['pos_E_m'],*pv['vel_E_m_s']]
  line=lines(dict(now_s=now,events=events))
  self.obs.write(line+'\n')
  start=time.perf_counter()
  mode,tau,rod=parse(self.callback(json.loads(line),images))
  self.duration['callback'].append(time.perf_counter()-start)
  if mode==3 and not self.r.cfg.get('motor_electrical',0):raise ValueError('需启用绕组模型才能下发电压')
  field='motor_voltage_V' if mode==3 else 'torque_B_Nm'
  self.cmd.write(lines(dict(frame=frame,now_s=now,mode=mode,dipole_B_Am2=rod,**{field:tau}))+'\n')
  self.actions+=1
  if frame%50==0:self.obs.flush();self.cmd.flush()
  return mode,*tau,*rod,*correction
 def close(self,ok):
  self.raw.close();self.obs.close();self.cmd.close()
  if self.star_file is not None:self.star_file.close()
  for w in self.sensor_workers.values():w.shutdown(wait=True,cancel_futures=True)
  stats={k:dict(n=len(x),mean_s=np.mean(x),peak_s=max(x),sum_s=sum(x))for k,x in self.duration.items()if x}
  dump(self.out/'状态.json',dict(ok=ok,input=self.src.name,rows_seen=self.n+1,controller_calls=self.actions,counts=dict(self.count),
    pending_undelivered=len(self.queue),timing=stats,worker_wall_s=time.perf_counter()-self.t0,
    controller_sha256=self.signature,sha256={p.name:digest(p) for p in (self.obs_path,self.cmd_path)}))
 @property
 def obs_path(self):return self.out/'到达观测.jsonl'
 @property
 def cmd_path(self):return self.out/'控制指令.jsonl'

def main():
 source=Path(sys.argv[1]).resolve(strict=True)
 if source.parent!=(ROOT/'KSP-RO'/'OrbitData').resolve() or not source.name.startswith('VLEO_Principia_') or source.suffix!='.csv':
  raise ValueError('仅接受本机 RO 飞行记录')
 out=DEST/source.stem;out.mkdir(exist_ok=False,parents=True)
 wire=sys.stdout
 with (out/'运行.log').open('x',encoding='utf8') as log,contextlib.redirect_stdout(log),contextlib.redirect_stderr(log):
  stream=None;ok=False
  try:
   stream=Stream(source,out)
   for line in sys.stdin:
    frame=int(line)
    result=stream.step(frame)
    print('VLEOCTRL',frame,*result,file=wire,flush=True)
   ok=True
  except Exception:
   traceback.print_exc();log.flush();print('VLEOCTRL ERROR',file=wire,flush=True)
  finally:
   if stream is not None:stream.close(ok)
if __name__=='__main__':main()

