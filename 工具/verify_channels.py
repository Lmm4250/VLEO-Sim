"""Instrument bus fixture only. No game launch or control file execution."""
import io,json,math,hashlib,heapq,argparse
import numpy as np
from collections import Counter,defaultdict
from concurrent.futures import Future
from live import Stream,parse,save_dn
from observations import Run,ROOT,HERE,digest
from verify_interface import write_report
from startracker import read_spots
from physics_spec import header
def fixture(report_enabled=True):
 r=Run.__new__(Run);r.p=ROOT/'配置/physics.csv';r.tags={'seed':'20240509','capacity_Nms':'.003'};r.contract=False;r.origin=r.zero=0;r.configure(fixture=True)
 assert r.v12
 # Fixed synthetic timing and readout values keep this a bounded unit test.
 r.cfg.update(gyro_delay_s=.02,star_delay_s=.20,camera_delay_s=.25,tam_delay_s=.04,
              housekeeping_delay_s=.04,wheel_readout_rpm=1.,rpm_at_capacity=8500.,motor_electrical=1.)
 st=Stream.__new__(Stream);st.r=r
 st.star_file=io.StringIO('0,0\n')
 st.n=-1;st.drift_sum=0.;st.keys=header();st.raw=io.StringIO()
 st.duration=defaultdict(list);st.queue=[];st.serial=st.actions=0;st.count=Counter()
 st.obs=io.StringIO();st.cmd=io.StringIO();st.camera_period=100;st.gps_period=250;st.tracking=r.tracking
 # No star, GNSS or camera task may be scheduled while unpowered.
 for k in range(26):
  d=dict.fromkeys(st.keys,0.)
  d.update(ut_s=2314872000.+k*.02,t_s=k*.02,step_s=.02,applied=1,bus_power=int(k>=4),T_core_K=293.15,
    rotation_s=86164.,xi_m=6596000.,xe_m=6596000.,vyi_mps=7777.,vy_center_mps=7777.,imu_x_radps=k/200.,
    bx_i_x=1.,by_i_y=1.,bz_i_z=1.,star_sample=int(k==0),star_mask=16,tam_sample=int(k%5==0),tam_mask=16 if k<4 else 0,
    cell_V=7.34,cell_A=.12,hx_Nms=.0015,ie_00=1.,ie_11=1.,ie_22=1.,
    osc_bias_s=.001+.000002*.02*k,osc_rate=.000002,gyro_bus_s=.001,gyro_tag_s=.000003,
    star_tag_s=-.000013,star_bus_s=0.,camera_tag_s=.000008,camera_bus_s=0.,tam_bus_s=.0002,
    hk_bus_s=.0011,hk_tag_s=.000005,motor_end_x_A=.012349,motor_applied_y_V=-.0008)
  assert list(d)==st.keys
  st.raw.write(','.join(map(str,d.values()))+'\n')
 st.raw.seek(0)
 def inspect(packet,images):
  assert set(packet)=={'now_s','events'}
  t=packet['now_s']
  for item in packet['events']:
   assert t-.1<item['arrival_s']<=t
   assert not (set(item)&{'truth','ut_s','xi_m','mu_m3s2','rho_kgm3','lat_geod_deg'})
   if item['sensor']=='camera':assert not item['valid'] and item['status']=='no_power' and not images
   if item['sensor']=='star':assert item['mask']==16 and item['q_IB_wxyz'] is None and not item['spots_px_e']
   if item['sensor']=='gyro':
    assert item['id']>=4 and item['rate_rad_s']==[item['id']/200.,0.,0.]
    s=item['id']/50
    assert abs(item['device_s']-(s*1.000002+.001003))<1e-12
    assert abs(item['arrival_s']-(s+.021))<1e-12
   if item['sensor']=='hk':
    assert item['wheel_rpm']==[4250,0,0] and item['volts']==7.34
    assert item['current_A']==.12 and item['temperature_K']==293.1
    assert item['motor_current_A']==[.0123,0.,0.] and item['motor_voltage_V']==[0.,-.001,0.]
    end=item['id']/50+.02
    assert abs(item['device_s']-(end*1.000002+.001005))<1e-12
    assert abs(item['arrival_s']-(end+.0411))<1e-12
  packet['events'].clear()
  return dict(mode='hold')
 st.callback=inspect
 for k in range(0,26,5):assert st.step(k)==(0,0.,0.,0.,0.,0.,0.,-1.,0.,0.,0.,0.,0.,0.)
 assert st.count['gyro']==20 and st.count['camera']==st.count['star']==1 and not st.count['gnss']
 assert st.count['hk']==4 and st.count['tam']==5 and st.count['tam_valid']==4
 assert len(st.queue)==4
 assert st.star_file.read()=='' and st.obs.getvalue().count('"sensor":"gyro"')==20
 # Check the image data path at a between-tick arrival, independently of any optics.
 a=save_dn(np.arange(40,dtype=np.uint16).reshape(5,8))
 assert not a.flags.writeable
 task=Future();task.set_result(a);st.n=30
 heapq.heappush(st.queue,(.55,999,dict(sensor='camera',arrival_s=.55,id=1,valid=0),task))
 # An exact cutoff is delivered; the next representable instant is held back.
 solution=dict(pos_E_m=[6596000.,1.,2.],vel_E_m_s=[0.,7777.,0.],bias_m=299792.458,drift_m_s=0.,postfit_m=1.)
 for eid,at in enumerate((.6,float(np.nextafter(.6,1.)))):
  item=dict(sensor='gnss',id=eid,arrival_s=at,device_s=.501,valid=1,pvt=solution,channels=[])
  heapq.heappush(st.queue,(at,1000+eid,item,None))
 def image(packet,images):
  assert set(images)=={1} and np.array_equal(images[1],a)
  frame=next(z for z in packet['events'] if z['sensor']=='camera')
  assert frame['valid'] and frame['dn_sha256']==hashlib.sha256(a).hexdigest()
  assert [e['id']for e in packet['events'] if e['sensor']=='gnss']==[0]
  packet['events'].clear()
  return dict(mode='replace',torque_B_Nm=[.2e-6,0.,0.],dipole_B_Am2=[0.,0.,.1])
 st.callback=image
 out=st.step(30)
 assert out[:7]==(1,.2e-6,0,0,0,0,.1) and abs(out[7]-.1)<1e-12
 assert list(out[8:])==solution['pos_E_m']+solution['vel_E_m_s'] and len(st.queue)==1
 st.n=35
 def volts(packet,images):
  assert not images and [e['id']for e in packet['events']]==[1]
  return dict(mode='voltage',motor_voltage_V=[-.0008,0.,0.])
 st.callback=volts
 assert st.step(35)[:7]==(3,-.0008,0.,0.,0.,0.,0.)
 direct=json.loads(st.cmd.getvalue().splitlines()[-1])
 assert 'torque_B_Nm' not in direct and direct['motor_voltage_V']==[-.0008,0.,0.]
 assert len(st.queue)==0
 # The non-electrical variant still has telemetry columns. Never advertise
 # them to the pilot as measured current or accept a direct voltage request.
 r.cfg['motor_electrical']=0.
 d.update(ut_s=2314872000.8,t_s=.8,tam_sample=1)
 st.n=39;st.raw=io.StringIO(','.join(map(str,d.values()))+'\n')
 st.callback=lambda packet,images:dict(mode='hold')
 st.step(40)
 st.n=45
 def passive(packet,images):
  hk,=[e for e in packet['events']if e['sensor']=='hk']
  assert hk['id']==40 and 'motor_current_A' not in hk and 'motor_voltage_V' not in hk
  return dict(mode='voltage',motor_voltage_V=[.0008,0.,0.])
 st.callback=passive
 try:st.step(45)
 except ValueError as exc:assert '绕组' in str(exc)
 else:raise AssertionError('Voltage accepted without an electrical motor')
 assert not st.queue and len(st.cmd.getvalue().splitlines())==9
 bad=[{},dict(mode='hold',extra=True),dict(mode='move'),dict(mode='hold',torque_B_Nm=[0,1,0])]
 bad.extend([dict(mode='voltage'),dict(mode='voltage',motor_voltage_V=[0,0,0],torque_B_Nm=[0,0,0]),
             dict(mode='voltage',motor_voltage_V=[101,0,0]),dict(mode='add',motor_voltage_V=[0,0,0])])
 for x in ([0,1],[0,np.nan,1],[0,0,False],[6,0,0],['A',0,0],[0,math.inf,0]):bad.append(dict(mode='add',torque_B_Nm=x))
 for cmd in bad:
  try:parse(cmd)
  except (ValueError,TypeError):continue
  raise AssertionError(cmd)
 pts=read_spots(io.StringIO('25,2,20,30,410,56,76,320\n'),25,2)
 assert pts.tolist()==[[20,30,410],[56,76,320]]
 for line in ('26,1,0,0,1\n','25,2,0,0,1\n','25,1,0,0,-1\n','25,1,3,4,9'):
  try:read_spots(io.StringIO(line),25,1)
  except ValueError:continue
  raise AssertionError('Bad .spots frame accepted')
 report=dict(run='合成输入',fixture='synthetic instrument bus',delivery_ticks=10,counts=st.count,rejected=len(bad)+1,undelivered_after_drain=len(st.queue),
    strict_boundary=True,voltage_mode=True,disabled_voltage_rejected=True,spot_reader=True,
    source={name:digest(HERE/name)for name in ('live.py','observations.py','startracker.py','verify_channels.py')})
 if report_enabled:write_report('仪器数据通路单元检查',report,13)
 print('PASS',dict(st.count),report['rejected'])
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--no-report',action='store_true')
 fixture(not ap.parse_args().no_report)
