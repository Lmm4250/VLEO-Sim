"""Isolated desk checks and exact per-flight provenance. No agent or project execution."""
import argparse,json,math,pathlib,tempfile
from desk13 import *
from physics_spec import header,table
from uncertain13 import realize

def unit():
 d=defaults();assert len(d)==318 and SCHEMA.read_bytes()==schema_bytes()
 assert [r[0]for r in table('telemetry',6)]==header() and len(header())==539
 baseline={k:(CFG/k).read_bytes() for k in INPUT}
 before=sha(SCHEMA.read_bytes())
 cases=[dict(orbit_apo='220'),dict(rod_limit='1'),dict(wheel_capacity='0'),dict(wheel_y_fill='-1.1'),
   dict(gnss_blackout='0.2'),dict(gnss_period_s='0.031'),dict(gnss_outage_end_s='20'),
   dict(gyro_delay_s='-1'),dict(sigma_n='1,1,1,1,1,4'),dict(gnss_axis_B='0,0,0'),dict(wheel_x_axis_B='0,-1,0'),
   dict(aero_lens_radius_m='.045'),dict(bus_Mbps='0.01'),dict(camera_period_s='.02',camera_busy_s='.1'),
   dict(gravity_degree='280.1'),dict(uncertainty_seed='0'),dict(unknown_switch='1'),dict(scene_model='1'),
   dict(center_mass_B_m='0,0,.051'),dict(uncertainty_strength='nan'),dict(heat_shared='0,0'),
   dict(momentum_mix='1,1,1'),dict(principal_kg_m2='.04,.001,.002'),dict(sensor_width_px='1e400'),
   dict(motor_stop_K='201'),dict(battery_min_V=d['battery_max_V']),dict(sensor_seed='1;exit')]
 with tempfile.TemporaryDirectory(dir=ROOT/'下载') as parent:
  p=Path(parent)
  def build(k,overrides,slot=None):
   target=p/str(k);target.mkdir();(target/'request.tsv').write_bytes(packed(d|overrides))
   info=prepare(target,slot)
   return target,info
  normal,meta=build('standard',{},p/'slot1.tsv')
  assert meta['contract_cadence'] and not meta['adjustments']
  assert all((normal/k).read_bytes()==v for k,v in baseline.items())
  assert read_request(p/'slot1.tsv')==d
  before_slot=(p/'slot1.tsv').read_bytes()
  for i,case in enumerate(cases):
   try:build(i,case,p/'slot1.tsv')
   except ValueError:pass
   else:raise AssertionError(case)
   assert (p/'slot1.tsv').read_bytes()==before_slot
  changes=dict(orbit_inc='36',record_seconds='98',gnss_blackout='0',uncertainty_mode='1',density_multiplier='1.01',
     map_east_m='-23.1',wheel_capacity='.001',com_mm='1.5,0.2,0.1',gravity_degree='222',imager_column_e='3')
  active,m=build('sample',changes,p/'slot2.tsv')
  assert not m['contract_cadence'] and m['uncertainty']=='sample' and m['input']==read_request(p/'slot2.tsv')
  repeat,_=build('repeated',read_request(p/'slot2.tsv'))
  for k in [*INPUT,'runtime.tsv','physics.uncertainty.json']:assert (active/k).read_bytes()==(repeat/k).read_bytes()
  assert config(active/'camera.ini')['map_east_m']==-23.1 and config(active/'physics.ini')['density_multiplier']!=1.01
  fixed,m=build('fixed',dict(uncertainty_mode='2',uncertainty_strength='1',gnss_period_s='2'))
  assert m['uncertainty']=='fixed' and not m['contract_gap']
  high,m=build('4K',dict(sensor_height_px='2160',sensor_width_px='3840'))
  assert not m['contract_cadence'] and m['contract_gap']
  assert before==sha(SCHEMA.read_bytes()) and all((CFG/k).read_bytes()==v for k,v in baseline.items())
 print('PASS',len(d),'fields',len(header()),'channels',len(cases),'rejections; three modes, 4K export guard, no invalid slot writes')

def flight(key,mode):
 assert re.fullmatch(r'KSP-RO\.VLEO_Principia_\d{8}_\d{6}_\d{3}',key)
 p=ROOT/'KSP-RO/OrbitData'/(key.partition('.')[2]+'.csv')
 info=json.loads(p.with_suffix('.desk.json').read_text(encoding='utf-8-sig'))
 assert info['schema']=='VLEO-desk/13.1' and info['uncertainty']==mode
 assert info['baseline_sha256']=={k:sha((CFG/k).read_bytes()) for k in INPUT}
 d=info['input'];tags=dict(l.split('=',1)for l in p.with_suffix('.txt').read_text(encoding='utf-8-sig').splitlines()if '=' in l)
 assert tags['environment_version']=='13' and tags['contract_gap']==str(info['contract_gap']) and tags['contract_cadence']==str(info['contract_cadence'])
 for key1,key2 in [('orbit_km','demo_km'),('orbit_apo','apo_km'),('orbit_inc','inc'),('orbit_lan','lan'),('orbit_phase','phase'),('wheel_torque','max_torque_Nm'),('wheel_capacity','capacity_Nms'),('wheel_y_fill','initial_hy_fraction'),('sensor_seed','seed'),('aero_model','aero'),('rod_limit','dipole_limit_Am2'),('record_seconds','seconds_requested')]:
  assert math.isclose(float(d[key1]),float(tags[key2]),rel_tol=1e-12,abs_tol=1e-12),key1
 assert tags['drag_requested']=='True' and tags['srp_requested']=='True'
 with tempfile.TemporaryDirectory(dir=ROOT/'下载')as tmp:
  temp=Path(tmp);(temp/'request.tsv').write_bytes(packed(d));replay=prepare(temp)
  assert replay==info
  for src,dst in [('camera.ini','.camera.ini'),('physics.uncertainty.json','.uncertainty.json')]:
   assert (temp/src).read_bytes()==p.with_suffix(dst).read_bytes()
  actual=p.with_suffix('.ini').read_bytes().split(b'\n',1)[1]
  assert actual==(temp/'physics.ini').read_bytes() and config(p.with_suffix('.ini'))==config(temp/'physics.ini')
  assert config(p.with_suffix('.camera.ini'))==config(CFG/'camera.ini')
  assert (temp/'base.ini').read_bytes()==(CFG/'physics.ini').read_bytes()
  assert (temp/'uncertainty.ini').read_bytes()==(CFG/'uncertainty.ini').read_bytes()
  changes=json.loads(p.with_suffix('.uncertainty.json').read_bytes())['changes']
  if mode=='nominal':assert not changes
  else:
   assert set(['principal_kg_m2','center_mass_B_m','density_multiplier','sigma_n','sigma_t','heat_accommodation'])<=set(changes)
 return dict(fields=len(d),channels=len(header()),effective_sha256=info['effective_sha256'],mode=mode,changes=len(changes))
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('--key');ap.add_argument('--mode',default='nominal');a=ap.parse_args()
 if a.key:print(flight(a.key,a.mode))
 else:unit()
