"""Audit v12 recorded packets and the applied requests. Does not run a pilot or the simulation."""
import json,hashlib,math,argparse
from pathlib import Path
from collections import defaultdict,Counter
import numpy as np
from scipy.spatial.transform import Rotation
from observations import OUT,digest,unit
from observation_stream import HEADERS,pixels
from live import PILOT,DEST
from verify_interface import table,read_run,write_report,actual_spots,timing,verify_clock,verify_fix,close
from sp3 import Broadcast,C
from earthref import reference
SENSOR_KEYS={
 'gyro':'rate_rad_s','star':'valid mask q_IB_wxyz spots_px_e','camera':'valid status exposure_ms readout_ms bits',
 'hk':'wheel_rpm volts current_A temperature_K limits drive_mask eps_mask','tam':'valid mask field_T','gnss':'valid channels pvt'}
def read(p):
 with p.open(encoding='utf8') as f:
  for s in f:yield json.loads(s)
def maxdiff(a,b):
 x=np.asarray(a,dtype=float);y=np.asarray(b,dtype=float)
 assert x.shape==y.shape or not x.shape or not y.shape,(x.shape,y.shape)
 return float(np.max(np.abs(x-y)))
def schedule(r):
 # Independent list of acquisitions, before the 10 Hz controller polls.
 d=r.d;c=r.cfg;expected={}
 gn=round(c['gnss_period_s']*50);cam=round(c['camera_period_s']*50)
 for k,t in enumerate(r.t):
  on=bool(d['bus_power'][k])
  def add(sensor,eid):
   assert (sensor,eid) not in expected
   expected[sensor,eid]=(k,*timing(r,k,sensor))
  if k and on:add('gyro',k)
  if d['tam_sample'][k]:add('tam',k)
  if on and k%5==0:add('hk',k)
  if d['star_sample'][k]:add('star',round(t/c['star_period_s']))
  if on and k%gn==0 and not(c['gnss_blackout'] and c['gnss_outage_start_s']<t<c['gnss_outage_end_s']):add('gnss',k//gn)
  if k%cam==0:add('camera',k//cam)
 return expected

def guide_states(r,delivered):
 # Reproduce the deterministic J2 time update in VLEOGuide only after an actual
 # PVT fix. No truth positions, orbital elements or undelivered fixes enter it.
 def acceleration(p):
  q=p@p;m=-398600435436096./(q*math.sqrt(q));s=1.5*.00108262668*6378137.**2/q
  return m*((1+s*(1-5*p[2]**2/q))*p+[0,0,2*s*p[2]])
 result={};epoch=None;fix=None;d=r.d
 for k,ut in enumerate(d['ut_s']):
  if fix is None:
   assert d['ref_source'][k]==0 and d['ref_age_s'][k]==-1
  else:
   assert d['ref_source'][k]==(1 if ut-fix<12 else 2)
   close(d['ref_age_s'][k],ut-fix,1e-6)
   while ut-epoch>1e-6:
    step=min(1.,ut-epoch)
    v+=.5*step*acceleration(p);p+=step*v;v+=.5*step*acceleration(p);epoch+=step
   if k%5==0:result[k]=(p.copy(),v.copy())
  # Step and telemetry precede Poll. A newly delivered solution can affect
  # the NEXT physics tick, even when it arrived exactly on a poll boundary.
  if k in delivered:
   age,pvt=delivered[k];stamp=ut-age
   if fix is not None and stamp<=fix:continue
   fix=epoch=stamp
   T,w,_=reference(stamp)
   p=T.T@pvt['pos_E_m'];v=T.T@pvt['vel_E_m_s']+np.cross(w,p)
   while ut-epoch>1e-6:
    step=min(1.,ut-epoch)
    v+=.5*step*acceleration(p);p+=step*v;v+=.5*step*acceleration(p);epoch+=step
 return result

def drive_check(r,cmd,delivered,delay):
 d=r.d;v=r.v;cfg=r.cfg
 assert not d['unloading'].any() and cfg['gyro_delay_s']==.02
 guide=guide_states(r,delivered)
 steps=np.array([k for k in guide if k+delay<r.n and cmd[k]['mode']!=3],dtype=int)
 assert all(k in guide for k in range(125,175,5))
 rot=Rotation.from_quat(np.column_stack([d['control_q'+i][steps]for i in 'xyzw'])).inv()
 p,velocity=np.asarray([guide[k]for k in steps]).transpose(1,0,2)
 z=-unit(p);x=unit(velocity-z*np.sum(z*velocity,axis=1)[:,None])
 orb=rot.apply(np.cross(p,velocity)/np.sum(p*p,axis=1)[:,None])
 x=rot.apply(x);z=rot.apply(z);y=unit(np.cross(z,x))
 e=.5*np.column_stack((y[:,2]-z[:,1],z[:,0]-x[:,2],x[:,1]-y[:,0]))
 # Use the actual on-board FIFO delivery rule (UT tolerance in VLEOInstruments).
 ut=d['ut_s'];powered=np.flatnonzero(d['bus_power'])
 gyro_times=ut[powered]+cfg['gyro_delay_s']+d['gyro_bus_s'][powered]
 assert np.all(np.diff(gyro_times)>=0)
 indices=np.searchsorted(gyro_times,ut[steps]+1.e-5,side='right')-1
 assert min(indices)>=0
 measured=v('imu_*_radps')[powered[indices]]
 hk=powered[powered%5==0]
 at=ut[hk]+.02+cfg['housekeeping_delay_s']+d['hk_bus_s'][hk]
 pos=np.searchsorted(at,ut[steps]+1e-5,side='right')-1
 assert np.all(np.diff(at)>=0) and min(pos)>=0
 quantum=float(r.tags['capacity_Nms'])/cfg['rpm_at_capacity']*cfg['wheel_readout_rpm']
 h=np.rint(v('h*_Nms')[hk[pos]]/quantum)*quantum
 close(h,v('ref_h_*_Nms')[steps],1.e-12)
 accel=e*.55**2+2*.92*.55*(orb-measured)
 I=Rotation.from_rotvec(np.array(cfg['principal_to_B_urad'])*1.e-6).as_matrix()
 J=I@np.diag(cfg['principal_kg_m2'])@I.T
 H=h@unit(np.asarray([cfg['wheel_'+j+'_axis_B'] for j in 'xyz']))
 built=accel@J.T+np.cross(measured,H)
 prior=v('request_*_Nm')[steps+delay]
 extra=np.array([cmd[int(k)]['torque_B_Nm']for k in steps])
 delta=maxdiff(prior-built,extra)
 assert delta<5.e-10,delta
 assert maxdiff(prior-built,0)>1.99e-6
 return delta,len(steps)

def check(key,folder=None):
 r=read_run(key,False)
 assert r.tags['pilot']=='True' and r.n==6001 and r.tags['fault_injection']=='False'
 path=DEST/r.p.stem;d=r.d;cfg=r.cfg
 status=json.loads((path/'状态.json').read_text(encoding='utf8'))
 assert status['ok'] and status['input']==r.p.name and status['controller_sha256']==digest(PILOT)
 assert set(status['sha256'])=={'到达观测.jsonl','控制指令.jsonl'}
 for s,h in status['sha256'].items():assert digest(path/s)==h
 transport=verify_clock(r);frames=actual_spots(r);expected=schedule(r)
 nav=Broadcast(r.time0);delivered={};electric=bool(cfg.get('motor_electrical'))
 seen={};cmd={};counts=Counter();max_wait=0.;prev=-1
 for j,(pkt,c) in enumerate(zip(read(path/'到达观测.jsonl'),read(path/'控制指令.jsonl'),strict=True)):
  field='motor_voltage_V' if c['mode']==3 else 'torque_B_Nm'
  assert set(pkt)=={'now_s','events'} and set(c)=={'now_s','frame','mode',field,'dipole_B_Am2'}
  k=j*5;now=k/50
  assert c['frame']==k and pkt['now_s']==now==c['now_s']
  rate=None;motor_read=False
  for item in pkt['events']:
   n=item['sensor'];eid=item['id'];at=item['arrival_s']
   assert prev<=at<=now and (k-5)/50<at,(prev,at,now)
   prev=at;max_wait=max(max_wait,now-at)
   assert (n,eid) not in seen and (n,eid) in expected
   i,label,due=expected[n,eid]
   assert i<=k and at==due
   close(item['device_s'],label,1e-12)
   seen[n,eid]=item;counts[n]+=1
   required=set(SENSOR_KEYS[n].split())|{'sensor','id','device_s','arrival_s'}
   if n=='camera' and item['valid']:required.update(('shape','dn_sha256'))
   if n=='hk' and electric:required.update(('motor_current_A','motor_voltage_V'))
   assert set(item)==required,(n,set(item)^required)
   def xyz(fmt):return [float(d[fmt.replace('*',axis)][i])for axis in 'xyz']
   if n=='gyro':
    rate=item['rate_rad_s'];assert rate==xyz('imu_*_radps')
   if n=='tam':
    assert item['mask']==d['tam_mask'][i] and item['valid']==int(item['mask']==0)
    assert item['field_T']==(xyz('tam_*_T') if item['valid'] else None)
   if n=='star':
    assert item['valid']==d['star_valid'][i] and item['mask']==d['star_mask'][i]
    assert item['q_IB_wxyz']==([d['star_q'+a][i] for a in 'wxyz'] if item['valid'] else None)
    assert item['spots_px_e']==frames[i].tolist()
   if n=='camera':
    assert item['bits']==cfg['camera_bits'] and item['exposure_ms']==cfg['camera_exposure_ms'] and item['readout_ms']==cfg['camera_readout_ms']
    if item['valid']:
     assert item['shape']==[cfg['sensor_height_px'],cfg['sensor_width_px']] and item['status']=='ok'
     assert len(bytes.fromhex(item['dn_sha256']))==32
    else:assert item['status']==('outside_surface' if d['bus_power'][i] else 'no_power')
   if n=='gnss':
    assert all(set(b)=={'prn','code_m','doppler_Hz'}for b in item['channels'])
    raw=[(b['prn'],b['code_m'],b['doppler_Hz'])for b in item['channels']]
    assert len({x[0] for x in raw})==len(raw)
    sol=item['pvt'];assert bool(sol)==bool(item['valid'])
    if sol:
     assert set(sol)=={'pos_E_m','vel_E_m_s','bias_m','drift_m_s','postfit_m'}
     age=now-item['device_s']+sol['bias_m']/C
     if 0<=age<11:delivered[k]=(age,sol)
    else:assert sol is None
    verify_fix(nav,(d['ut_s'][i]-r.t[i])+label,raw,[*sol['pos_E_m'],*sol['vel_E_m_s'],sol['bias_m'],sol['drift_m_s'],sol['postfit_m']]if sol else None)
   if n=='hk':
    for name,source,digits in [('volts','cell_V',3),('current_A','cell_A',3),('temperature_K','T_core_K',1)]:
     assert item[name]==round(float(d[source][i]),digits)
    for name in ('limits','drive_mask','eps_mask'):assert item[name]==int(d[name][i])
    quantum=cfg['wheel_readout_rpm']
    assert item['wheel_rpm']==[round(x*cfg['rpm_at_capacity']/float(r.tags['capacity_Nms'])/quantum)*quantum for x in xyz('h*_Nms')]
    if 'motor_current_A' in item:
     motor_read=True
     assert item['motor_current_A']==[round(x,4)for x in xyz('motor_end_*_A')]
     assert item['motor_voltage_V']==[round(x,3)for x in xyz('motor_applied_*_V')]
  if 125<=k<175:
   assert rate is not None and max(map(abs,rate))<.01
   assert c['mode']==2 and c['torque_B_Nm']==[2e-6 if k<150 else -2e-6,0.,0.]
  elif electric and k in (200,205):
   assert motor_read and c['mode']==3 and c['motor_voltage_V']==[.0008 if k==200 else -.0008,0.,0.]
  else:assert c['mode']==0 and not any(c['torque_B_Nm'])
  assert not any(c['dipole_B_Am2'])
  cmd[k]=c
 assert len(cmd)==status['controller_calls']==1201 and r.n==status['rows_seen']
 assert set(seen)=={key for key,(_,_,t) in expected.items() if t<=now}
 assert len(expected)-len(seen)==status['pending_undelivered']
 assert all(status['counts'][k]==v for k,v in counts.items())
 for name in ('star','camera','tam','gnss'):
  assert sum(item['valid'] for (n,_),item in seen.items() if n==name)==status['counts'][name+'_valid']
 assert counts['star']==counts['camera']==60 and counts['gnss']==(13 if r.v13 else 24)
 gap=None
 if r.v13:
  # Use a separately pinned receiving schedule. Stop tracking strictly *between*
  # the boundary samples. Reset on the tick after the first delivered valid PVT.
  assert sorted(eid for sensor,eid in seen if sensor=='gnss')==[*range(7),*range(18,24)]
  assert r.tracking.contract and seen['gnss',6]['valid'] and seen['gnss',18]['valid']
  before,after=[math.ceil(seen['gnss',j]['arrival_s']*10-1e-8)*5 for j in (6,18)]
  assert 1500<before<1525 and 4500<after<4525 and before in delivered and after in delivered
  assert not any(before<k<after for k in delivered)
  age=d['ref_age_s'];src=d['ref_source'];i=before+1
  assert np.all(np.diff(age[i:after+1])>.0199)
  assert np.all(src[2150:after+1]==2) and src[after+1]==1 and 0<=age[after+1]<.52
  assert 59.8<age[after]<60.6
  gap=dict(record_open_s=[30,90],absent_acquisitions=11,last_before_poll_s=before/50,
    first_after_poll_s=after/50,reset_s=(after+1)/50,age_before_reset_s=age[after],age_after_reset_s=age[after+1],
    ticks_using_propagated_reference=int((src[i:after+1]==2).sum()),new_updates_inside=0)
 delay=max(1,math.ceil(cfg['command_delay_s']/.02-1e-5))
 for i,(src,mode) in enumerate(zip(d['pilot_frame'],d['pilot_mode'])):
  index=max(-1,5*((i-delay)//5))
  assert src==index and mode==(cmd[index]['mode']if index>=0 else 0)
  close(d['cmd_age_s'][i],(i-index)*.02 if index>=0 else -1,1e-7)
 assert np.count_nonzero(d['pilot_mode']==2)==50
 voltage=np.flatnonzero(d['pilot_mode']==3)
 assert len(voltage)==(10 if electric else 0)
 assert np.all(d['motor_rl']==int(electric))
 if electric:
  demand=np.array([cmd[int(d['pilot_frame'][i])]['motor_voltage_V']for i in voltage])
  close(r.v('motor_request_*_V')[voltage],demand,1e-14)
  close(r.v('request_*_Nm')[voltage],0.,1e-14)
  free=(d['drive_mask'][voltage].astype(int)&(2|4|8|128|256|512|1024))==0
  assert free[:5].any() and free[5:].any()
  close(r.v('motor_applied_*_V')[voltage][free],demand[free],1e-10)
 delta,n=drive_check(r,cmd,delivered,delay)
 report=dict(run=r.key,controller_sha256=status['controller_sha256'],counts=counts,callbacks=len(cmd),
             max_poll_delay_after_arrival_ms=round(max_wait*1.e3,7),pending=status['pending_undelivered'],
             pilot_delay_s=delay*.02,added_steps=50,voltage_steps=len(voltage),added_torque_difference_Nm=delta,
             guide_checked_after_fix=n,fixes_delivered=len(delivered),transport_peak_s=transport,
             timing=status['timing'],worker_wall_s=status['worker_wall_s'])
 if folder is not None:
  assert json.loads((folder/'manifest.json').read_text(encoding='utf8'))['run']==r.key
  report['contract']=compare(seen,folder)
 if gap:report['tracking']=gap
 write_report('2U_闭环核验',report,13 if r.v13 else 12)
 print(json.dumps(report,ensure_ascii=False))
def compare(seen,folder):
 obs=folder/'观测';rows={k:table(obs/(k+'.csv'))for k in HEADERS}
 times=Counter();err=defaultdict(float);images=0
 def confirm(k,a,b,tol=1e-12):
  diff=maxdiff(a,b);err[k]=max(err[k],diff)
  assert diff<=tol,(k,diff,tol)
 def get(n,k,line):
  event=seen[n,k];times[n]+=1
  confirm('device_s',event['device_s'],float(line['device_s'])+30)
  # Times in the two streams are rounded independently to 12 decimals.
  # Allow one last decimal and two binary64 ulps when shifting the origin.
  confirm('arrival_s',event['arrival_s'],float(line['arrival_s'])+30,1.e-12+2*math.ulp(100.))
  if 'valid'in line:assert event['valid']==int(line['valid'])
  return event
 for l in rows['gyro_50Hz']:
  e=get('gyro',int(l['id'])+1500,l)
  confirm('gyro',e['rate_rad_s'],[l['w'+i+'_rad_s']for i in 'xyz'])
 for l in rows['camera']:
  e=get('camera',int(l['frame_id'])+15,l)
  assert e['status']==l['status']
  if e['valid']:
   a=pixels(obs,l)
   assert e['dn_sha256']==hashlib.sha256(a.tobytes()).hexdigest(),l['file']
   images+=1
 spots=defaultdict(list)
 for l in rows['star_spots']:spots[l['frame_id']].append([l['u_px'],l['v_px'],l['count_e']])
 for l in rows['star']:
  e=get('star',int(l['frame_id'])+15,l)
  assert e['mask']==int(l['mask'])
  if e['valid']:confirm('q',e['q_IB_wxyz'],[l['q_IB_'+i]for i in 'wxyz'])
  a=e['spots_px_e'];b=spots[l['frame_id']]
  assert len(a)==len(b)
  if a:confirm('centroid_px_e',a,b,1e-9)
 codes=defaultdict(dict)
 for l in rows['gnss_L1']:codes[l['epoch_id']][l['prn']]=[l['code_m'],l['doppler_Hz']]
 for l in rows['gnss_PVT']:
  e=get('gnss',[2,3,4,5,6,18,19,20][int(l['epoch_id'])],l)
  a={str(q['prn']):[q['code_m'],q['doppler_Hz']]for q in e['channels']}
  b=codes[l['epoch_id']];assert set(a)==set(b)
  for prn in b:confirm('code_m_doppler_Hz',a[prn],b[prn],1e-6)
  if e['valid']:
   p=e['pvt']
   confirm('pvt_xyz_m',p['pos_E_m'],[l[k+'_e_m'] for k in 'xyz'],1e-5)
   confirm('pvt_vel_mps',p['vel_E_m_s'],[l['v'+k+'_e_m_s'] for k in 'xyz'],1e-6)
   confirm('pvt_other',[p['bias_m'],p['drift_m_s'],p['postfit_m']],[l[k]for k in ('clock_m','drift_m_s','postfit_m')],1e-5)
 assert times==dict(gyro=3500,star=36,camera=29,gnss=8) and images==29
 return dict(identical_image_hashes=images,common_epochs=times,spots=len(rows['star_spots']),gps_channels=len(rows['gnss_L1']),max_difference=err)
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('key');ap.add_argument('--contract',action='store_true');ap.add_argument('--folder',type=Path)
 a=ap.parse_args();check(a.key,a.folder or (OUT/(a.key+'_标准') if a.contract else None))
