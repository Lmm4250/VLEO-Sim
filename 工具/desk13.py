"""VLEO 13. Validated, per-flight snapshots. No writes to game files, baseline or research directories."""
from pathlib import Path
import sys,os,re,hashlib,json,math,tempfile,argparse
HERE=Path(__file__).resolve().parent
if str(HERE) not in sys.path:sys.path.insert(0,str(HERE))
ROOT=HERE.parent
CFG=ROOT/'配置'
WORK=ROOT/'数据/游戏控制台'
SCHEMA=HERE/'desk13.tsv'
from gnss_plan13 import Tracking
from uncertain13 import realize
from verify_models import config
from detector import validate as validate_camera
from scene13 import FIELD_INFO
def sha(b):return hashlib.sha256(b).hexdigest()
def check(ok,msg):
 if not ok:raise ValueError(msg)
def write(p,b):
 # A slot is only replaced by an explicitly requested, fully validated save.
 p.parent.mkdir(exist_ok=True,parents=True)
 with tempfile.NamedTemporaryFile(dir=p.parent,delete=False)as f:
  f.write(b);f.flush();os.fsync(f.fileno())
 try:os.replace(f.name,p)
 finally:Path(f.name).unlink(missing_ok=True)
def js(o):return json.dumps(o,ensure_ascii=False,allow_nan=False,indent=2).encode()
def number(v):return str(int(v)) if int(v)==v else repr(v)
def raw(p):
 return {a.strip():b.strip() for l in p.read_text(encoding='utf-8-sig').splitlines() if l.strip() and not l.lstrip().startswith('#') for a,_,b in [l.partition('=')]}
INPUT=['physics.ini','camera.ini','uncertainty.ini']
# Last field binds the bridge to a fixed argument or built-in selector. Never parse an argument name from a preset.
LAUNCH=[
 ('orbit_km','近地点高 · RSS 球面','km',225,150,300,'n','-vleodemo'),
 ('orbit_apo','远地点高 · RSS 球面','km',225,150,300,'n','-vleoapo'),
 ('orbit_inc','轨道倾角','°',51.6,0,180,'n','-vleoinc'),
 ('orbit_lan','升交点赤经','°',48.777261,0,360,'n','-vleolan'),
 ('orbit_phase','入轨平近点角','°',33.5,0,360,'n','-vleophase'),
 ('record_seconds','记录时长','s',120,5,7200,'i','-vleoseconds'),
 ('aero_model','中性气动力模型','模型',2,0,5,'关闭|投影面积|七组分 + 导轨|固定面积|Storch 六面|平均气体','-vleoaero'),
 ('neutral_model','热层模型','模型',1,0,1,'MSISE-00|NRLMSIS 2.1','-vleomsis21'),
 ('solar_pressure','太阳光压与辐射反冲','开关',1,0,1,'b','-vleonosrp'),
 ('wheel_torque','单轮峰值力矩','N·m',.001,1.e-6,5,'n','-vleotorque'),
 ('wheel_capacity','单轮角动量容量','N·m·s',.003,1.e-5,100,'n','-vleohmax'),
 ('wheel_y_fill','Y 轮初始占用比例','1',0,-1,1,'n','-vleofill'),
 ('rod_limit','磁偶极矩上限','A·m²',.2,0,.2,'n','-vleodipole'),
 ('sensor_seed','传感器与场景种子','整数',20240509,1,2000000000,'i','-vleoseed'),
 ('uncertainty_mode','参数不确定性','模式',0,0,2,'标称|按种子抽样|固定偏差','-vleosample'),
 ('uncertainty_seed','物理参数抽样种子','整数',20240509,1,2000000000,'i','-vleouseed'),
 ('uncertainty_strength','偏差强度 · 0 至 1','1',.5,0,1,'n','-vleostrength')]
WIDTH_LABELS={
 'density_log_width':('对数密度半宽','1',5),'wave_fraction':('波动相对半宽','1',1),'vertical_bias_mps':('垂直风半宽','m/s',500),
 'momentum_logit_width':('动量适应系数偏差半宽','logit',5),'heat_logit_width':('热适应系数偏差半宽','logit',5),
 'adsorption_log_width':('吸附常数对数半宽','1',5),'binding_fraction':('结合温度相对半宽','1',1),
 'clean_fraction':('洁净表面响应相对半宽','1',1),'momentum_mix':('共同、分量与面间偏差权重','1',1),
 'heat_shared':('热适应与动量的共享权重','1',1),'clean_shared':('洁净响应共享权重','1',1),
 'com_mm':('质心三轴偏移半宽','mm',50),'spread_common_fraction':('共同尺度相对半宽','1',1),
 'spread_axis_fraction':('三轴尺度相对半宽','1',1),'axis_urad':('主轴误差半宽','µrad',500000)}
FIXED={'atmosphere':'大气与风','surface':'表面响应','face':'六面系数','material':'三种材料','com':'质心偏移','spread':'质量分布','axis':'惯量主轴'}
BOUNDS=dict(optical_psf_px=(0,20),camera_bits=(1,16),sensor_width_px=(64,3840),sensor_height_px=(64,2160),vertical_fov_deg=(2,60),radial_k1=(-.1,.1),
 radial_k2=(-.01,.01),principal_x_px=(-100,100),principal_y_px=(-100,100),camera_center_B_m=(-.2,.2),gnss_phase_B_m=(-.2,.2),
 gnss_axis_B=(-1,1),gnss_beam_deg=(.01,90),gnss_cosine_power=(0,6),vignetting_power=(0,8),vertical_optical_depth=(0,5),path_radiance=(0,1),
 pixel_gain_sigma=(0,.5),pixel_dark_sigma_e=(0,100),camera_center_drift_px_K=(-20,20),camera_focal_ppm_K=(-10000,10000),
 camera_mount_fixed_urad=(-200000,200000),camera_mount_urad=(0,100000),camera_peak_e_per_ms=(0,1.e8),camera_full_well_e=(50,1e7),
 camera_read_e=(0,1.e5),camera_dark_e_s=(0,1.e7),gnss_code_m=(0,10000),gnss_doppler_mps=(0,200),gnss_iono_zenith_m=(0,1000),
 gnss_mask_deg=(0,89.99),gnss_iono_tau_s=(.02,86400),gnss_delay_s=(0,10),gnss_echo_height_m=(0,2),gnss_echo_ratio=(0,.95),
 gnss_group_edge_m=(-1,1),gnss_mount_urad=(-200000,200000),gnss_pcv_edge_m=(-1,1),gnss_l1_bias_sigma_m=(0,1000),
 gnss_outage_start_s=(0,7200),gnss_outage_end_s=(0,7200),environment_version=(13,13))
def schema():
 # Use the strictest bound if multiple C# consumers specify ranges for one item.
 bounds=BOUNDS.copy()
 sources='\n'.join(p.read_text(encoding='utf-8-sig') for p in sorted(HERE.glob('VLEO*.cs')))
 for k,lo,hi in re.findall(r'\b(?:Get|Set|V)\("(\w+)",\s*(?:\d+,\s*)?([-.0-9eE+]+),\s*([-.0-9eE+]+)\)',sources):
  a,b=bounds.get(k,(-math.inf,math.inf));bounds[k]=(max(a,float(lo)),min(b,float(hi)))
 for k in ['camera','star','gnss']:bounds[k+'_extra_W']=(0,100);bounds[k+'_busy_s']=(0,3600)
 for k in 'xyz':bounds['wheel_'+k+'_axis_B']=(-1,1)
 for k,item in FIELD_INFO.items():bounds[k]=item[2:]
 for k,l,u,v,lo,hi,kind,alias in LAUNCH:
  yield k,'任务与轨道' if not k.startswith('uncertainty') else '不确定性',l,u,'新航次',number(v),number(lo),number(hi),kind,alias
 param=raw(CFG/INPUT[0])|raw(CFG/INPUT[1])
 for row in (HERE/'parameters.tsv').read_text(encoding='utf-8-sig').splitlines():
  k,g,l,u,e=row.split('\t')
  is_switch=u=='开关'
  if is_switch:bounds[k]=(0,1)
  lo,hi=bounds[k]
  kind='b' if is_switch else 'i' if k in ('gravity_degree','sensor_width_px','sensor_height_px','star_pixels','camera_bits','scene_model') else 'n'
  if k=='scene_model':kind='旧版|增强';lo=0;hi=13
  if lo==hi:kind='r'
  yield k,g,l,u,e,param.pop(k),number(lo),number(hi),kind,'-'
 check(not param,'未编入物理台 '+str(param))
 for k,v in raw(CFG/'uncertainty.ini').items():
  fixed=k.startswith('fixed_')
  l,u,hi=('固定偏差 · '+FIXED[k[6:]],'1',1) if fixed else WIDTH_LABELS[k]
  yield k,'不确定性',l,u,'参数分布',v,'-1' if fixed else '0',number(hi),'n','-'
def schema_bytes():return ''.join('\t'.join(row)+'\n' for row in schema()).encode()
def packed(d):return ''.join(k+'\t'+v+'\n'for k,v in d.items()).encode()
def read_request(p):
 check(p.stat().st_size<120000,'预设文件过大')
 r={}
 for row in p.read_text(encoding='utf-8-sig').splitlines():
  k,v=row.split('\t');check(k not in r and len(v)<=256 and re.fullmatch(r'[0-9+\-.,eE ]+',v),'预设键值格式错误 '+k[:40]);r[k]=v.strip()
 return r
def parse(inputs):
 c={};clean={}
 for k,g,l,u,e,v,lo,hi,kind,alias in schema():
  check(k in inputs,l+' 缺失')
  try:q=[float(s.strip()) for s in inputs[k].split(',')]
  except ValueError:raise ValueError(l+' 需要数字，多项用英文逗号隔开')
  check(len(q)==len(v.split(',')),l+' 需要 '+str(len(v.split(',')))+' 个数')
  check(all(float(lo)<=x<=float(hi) and (kind=='n' or x==int(x)) for x in q),l+' 有效范围 '+lo+' 至 '+hi+' '+u)
  clean[k]=v if q==[float(a) for a in v.split(',')] else ','.join(number(x)for x in q)
  c[k]=q[0] if len(q)==1 else q
 check(c.keys()==inputs.keys(),'预设有未知参数')
 validate(c)
 return c,clean
def validate(c):
 import numpy as np
 check(c['environment_version']==13 and c['scene_model'] in (0,13),'版本选择无效')
 check(c['orbit_apo']>=c['orbit_km'],'远地点不能低于近地点')
 check(c['battery_min_V']<c['battery_max_V'],'电池电压上下限顺序错误')
 check(c['motor_soft_K']<c['motor_stop_K'],'电机降额温度须低于停机温度')
 for item in ('star','gnss','camera'):
  p=c[item+'_period_s'];check(abs(p*50-round(p*50))<1.e-6 and p>=c[item+'_busy_s'],item+' 周期应为 0.02 秒整数倍且不短于工作时间')
 check(.0005*c['star_exposure_ms']<=c['star_delay_s']<c['star_period_s'],'星敏曝光、时延与采样周期冲突')
 check(c['camera_delay_s']/c['camera_period_s']*2*c['sensor_width_px']*c['sensor_height_px']<=192*1024**2,'图像队列将超过 192 MiB')
 use=np.dot(c['bus_packet_B'],[50,1/c['star_period_s'],1/c['camera_period_s'],1/c['gnss_period_s'],10,10])*8e-6/c['bus_Mbps']
 check(use+c['bus_background_load']<.95,'仪器读数将超过总线容量')
 for k in ('wave_wavelength_km','wave_phase_speed_mps'):check(c[k][0]<=c[k][1],k+' 要按从小到大排列')
 axes=np.array([c['wheel_'+k+'_axis_B']for k in 'xyz']);length=np.linalg.norm(axes,axis=1)
 check(max(abs(length-1))<=.02 and np.linalg.det(axes/length[:,None])>=.5,'飞轮轴应为右手系三条独立单位轴')
 for k in ['gnss_axis_B','star_axis_B','panel_mode_axis_B','body_flex_axis_B']:check(math.hypot(*c[k])>1.e-6,k+' 方向向量为零')
 if c['aero_geometry']:
  x,y,z=c['aero_bus_m'];w=c['aero_rail_width_m'];r=c['aero_lens_radius_m'];a,b=map(abs,c['aero_lens_xy_m'])
  check(x<.2 and .1-2*w<y<.1 and .1-2*w<z<.1 and (not c['aero_lens_height_m'] or (a+r<x*.5 and b+r<.05-w)),'检查导轨接触、镜头位置与箱体包络')
 Tracking.from_config(c);validate_camera(c)
def override(p,clean):
 original=p.read_bytes()
 if all(clean[k]==v for k,v in raw(p).items()):return original
 lines=original.decode('utf-8-sig').splitlines(keepends=True)
 for i,l in enumerate(lines):
  k,_,v=l.partition('=');k=k.strip()
  if k in clean and clean[k]!=v.strip():lines[i]=k+'='+clean[k]+l[len(l.rstrip('\r\n')):]
 return ''.join(lines).encode()
def prepare(path,save=None):
 schema_source=schema_bytes()
 check(SCHEMA.read_bytes()==schema_source,'物理台目录与软件不匹配，请复核冻结环境')
 requested=read_request(path/'request.tsv')
 c,clean=parse(requested)
 base=path/'base.ini';profile=path/'uncertainty.ini'
 write(base,override(CFG/'physics.ini',clean));write(profile,override(CFG/'uncertainty.ini',clean))
 mode=['nominal','sample','fixed'][int(c['uncertainty_mode'])]
 result,meta=realize(base,mode,int(c['uncertainty_seed']),c['uncertainty_strength'],profile)
 check(min(meta['mass_check']['witness_margin_B_m'])>=0,'主惯量与质心不能在 2U 包络内重建')
 write(path/'physics.ini',result.encode());write(path/'physics.uncertainty.json',js(meta))
 write(path/'camera.ini',override(CFG/'camera.ini',clean))
 effective=config(path/'physics.ini')|config(path/'camera.ini')
 validate(c|effective)
 runtime=clean|raw(path/'physics.ini')|raw(path/'camera.ini')
 plan=Tracking.from_config(c)
 contract=plan.contract and c['camera_period_s']==2 and c['star_period_s']==2 and c['record_seconds']>=100 and 58*c['sensor_width_px']*c['sensor_height_px']<=256*1024**2
 write(path/'runtime.tsv',packed(runtime))
 details=dict(schema='VLEO-desk/13.1',input=clean,uncertainty=mode,contract_gap=plan.contract,contract_cadence=contract,
  tracking=plan.metadata(0),baseline_sha256={k:sha((CFG/k).read_bytes()) for k in INPUT},
  effective_sha256={k:sha((path/k).read_bytes()) for k in [*INPUT,'base.ini','physics.uncertainty.json','runtime.tsv']})
 initial=defaults();details['adjustments']={k:v for k,v in clean.items() if v!=initial[k]}
 write(path/'desk.json',js(details))
 if save is not None:write(save,packed(clean))
 write(path/'ok.txt',('contract' if contract else 'general').encode())
 return details
def defaults():return {row[0]:row[5] for row in schema()}
def main():
 ap=argparse.ArgumentParser()
 ap.add_argument('--catalog',action='store_true');ap.add_argument('--prepare');ap.add_argument('--slot',type=int,choices=[0,1,2,3],default=0);ap.add_argument('--test',action='store_true')
 a=ap.parse_args()
 if a.catalog:
  data=schema_bytes();parse(defaults());write(SCHEMA,data);print(len(data.splitlines()),'fields',sha(data));return
 check(a.prepare and re.fullmatch('[a-f0-9]{32}',a.prepare),'无效的本次设置目录')
 path=WORK/'航次'/a.prepare
 check(path.is_dir() and path.resolve()==path and not (path/'ok.txt').exists(),'无效的航次')
 try:
  slot=(WORK/('自检' if a.test else '预设')/('slot'+str(a.slot)+'.tsv')) if a.slot else None
  prepare(path,slot)
 except Exception as ex:
  write(path/'error.txt',str(ex)[:300].encode());raise
if __name__=='__main__':main()
