"""Physics configuration audit. No game launch, project writes, network or controller calls."""
import argparse,csv,hashlib,json,math,re,sys
from datetime import datetime,timezone
from pathlib import Path
from dataclasses import asdict
from collections import Counter
from mission import HERE,ROOT
from operations import Plan
from observation_stream import HEADERS
from station import FIELDS,point
from sp3 import PRODUCTS, BRDC
from verify_models import config

RO=ROOT/'KSP-RO'
VLEO=RO/'GameData/VLEOOrbitLab'
BASE=ROOT/'记录/物理条件基线_v13.json'
CANDIDATE=ROOT/'记录/物理条件待验_v13.json'
SHEET=ROOT/'说明/物理量速查.html'
def need(ok,msg):
 if not ok:raise ValueError(msg)
def sha(p):
 with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def names(keys,title):
 c=Counter(keys)
 need(all(v==1 for v in c.values()),title+' duplicate '+str([k for k,v in c.items()if v!=1]))
 return set(c)
def table(tag,n):
 with (HERE/(tag+'.tsv')).open(encoding='utf-8-sig',newline='')as f:a=list(csv.reader(f,delimiter='\t',quoting=csv.QUOTE_NONE))
 for i,line in enumerate(a):
  need(len(line) in ({5,6} if n==6 else {n})and all(s.strip() for s in line[:5]),f'{tag} row {i+1}')
  if len(line)<n:line.append('')
 names((x[0]for x in a),tag)
 return a
def header():
 src=(HERE/'VLEOFlight.cs').read_text(encoding='utf-8-sig')
 a=src.split('writer.WriteLine("ut_s',1)[1].split('writer.Flush()',1)[0]
 b=src.split('const string ExtendedHeader=',1)[1].split(';',1)[0]
 def strings(s):return [k for k in re.findall(r'"([^"]*)"',s)if k not in {'wings,','comm_home,comm_quality,comm_delay_s,'}]
 return (''.join(strings('"ut_s'+a))+''.join(strings(b))).split(',')
def entry(p):
 s=p.read_text(encoding='utf-8-sig')
 out=config(p)
 return {k:next(line.partition('=')[2].strip()for line in s.splitlines()if line.partition('=')[0].strip()==k)for k in out}
def usage(keys):
 sources={p.name:p.read_text(encoding='utf-8-sig') for p in list(HERE.glob('VLEO*.cs'))+[HERE/k for k in ('gnss_plan13.py','scene13.py','observations.py','detector.py','geography.py','live.py','receiver.py','startracker.py','earthref.py','sp3.py')]}
 for k in 'xyz':
  name='VLEOActuation.cs'
  if '"wheel_"+k+"_axis_B"' in sources[name]:sources[name]+=' "wheel_'+k+'_axis_B"'
 for k in ('camera','star','gnss'):
  name='VLEOPayload.cs'
  for v in ('busy_s','period_s','extra_W'):
   if 'key+"_'+v+'"' in sources[name] and '"'+k+'"' in sources[name]:sources[name]+=' "'+k+'_'+v+'"'
 result={k:[p for p,s in sources.items()if re.search(r'(?<!\w)'+re.escape(k)+r'(?!\w)',s)]for k in keys}
 need(all(result.values()),'unreferenced parameters '+str([k for k in result if not result[k]]))
 return result
LAUNCH={
 'profile':('运行目录','选项'),'km':('RSS 初始近地点高','km'),'apo':('RSS 初始远地点高','km'),'inc':('初始轨道倾角','°'),
 'region':('定位预设','选项'),'lat':('自选初始纬度','°'),'lon':('自选初始经度','°'),'epoch':('历元 UT','s'),
 'down':('降轨过境','开关'),'seconds':('记录时长','s'),'aero':('中性气动模型','编号'),'atmosphere':('热层模型','选项'),
 'torque':('单轮力矩上限','mN·m'),'capacity':('单轮角动量容量','mN·m·s'),'fill':('Y 轮初始占用','%'),
 'rod':('磁偶极矩上限','A·m²'),'control':('控制方式','选项'),'seed':('传感器及情景种子','整数'),
 'detail':('补图级别','编号'),'nadir':('起始对地','开关'),'gps':('加入 GPS 星座','开关')}
OBS={'id':('陀螺采样号','编号'),'interval_end_id':('区间末采样号','编号'),'frame_id':('帧号','编号'),'epoch_id':('历元号','编号'),
'device_s':('仪器时间标签','s'),'arrival_s':('仿真到达时间','s'),'valid':('读数有效','开关'),'mask':('无效原因','位掩码'),
'spot':('星点序号','编号'),'u_px':('星点横坐标','px'),'v_px':('星点纵坐标','px'),'count_e':('星点电荷','e⁻'),
'prn':('GPS 卫星编号','编号'),'code_m':('L1 伪距','m'),'doppler_Hz':('L1 多普勒频移','Hz'),'n_sv':('参与解算的卫星数','颗'),
'clock_m':('接收机钟差等效距离','m'),'drift_m_s':('钟漂等效速度','m/s'),'postfit_m':('伪距拟合残差','m'),
'status':('相机状态','枚举'),'exposure_ms':('曝光时长','ms'),'readout_ms':('逐行读出时长','ms'),
'width_px':('图像宽度','px'),'height_px':('图像高度','px'),'bits':('量化位数','bit'),'file':('原始数组路径','文件')}
for a in 'xyz':
 OBS['w'+a+'_rad_s']=('陀螺角速度 '+a,'rad/s')
 OBS['dtheta_'+a+'_rad']=('角增量 '+a,'rad')
 OBS[a+'_e_m']=('地固位置 '+a,'m')
 OBS['v'+a+'_e_m_s']=('地固速度 '+a,'m/s')
for a in 'wxyz':OBS['q_IB_'+a]=('姿态四元数 '+a,'1')
def scale(u,v):
 if u==v:return 1
 conv={('1','%'):100,('1','倍'):1,('kg/m³','10⁻¹⁰ kg/m³'):1e10,('m⁻³','10¹¹ m⁻³'):1e-11,('rad/s','rpm'):30/math.pi}
 if (u,v) in conv:return conv[u,v]
 for prefix,factor in [('m',1e3),('μ',1e6),('n',1e9),('p',1e12),('k',1e-3)]:
  if v==prefix+u:return factor
 raise ValueError('unsupported unit '+u+' -> '+v)
def station(raw):
 names((x[0]for x in FIELDS),'station')
 # Explicit numerical test with asymmetric nonzero sample, including all 17 derived fields.
 x={k:i*.019+.001 for i,k in enumerate(raw,1)}
 x.update(ec=30,ec_cap=72,iri_ok=1,tam_age_s=.5,af_valid=1,msis21=1,wx_b_radps=.9,wy_b_radps=-.34,wz_b_radps=.003)
 def norm(template):return math.sqrt(sum(x[template.replace('*',a)]**2 for a in 'xyz'))
 derived={'speed':(norm('v*i_mps')/1000,'地心惯性速度模长 ÷ 1000'),
 'pressure':(500*x['rho_kgm3']*x['rel_speed_mps']**2,'0.5 ρ |v相对|² × 1000'),
 'angular':(norm('w*_b_radps')*180/math.pi,'体角速率模长 × 180/π'),
 'energy':(100*x['ec']/x['ec_cap'],'100 × ec / ec_cap'),
 'incl':(x['inc_deg'],'inc_deg')}
 for key,pattern,factor in [('mag','geomag_*_T',1e6),('dipole','dipole_*_Am2',1),('tam_read','tam_*_T',1e6),('tam_ctrl','tam_ctrl_*_T',1e6),('tam_self','tam_self_*_T',1e6),('rod_demand','rod_cmd_*_Am2',1),('aero_norm','aero_*_Nm',1e6),('gg_norm','gg_*_Nm',1e9),('srp_norm','srp_*_Nm',1e9),('plasma_norm','plasma_*_Nm',1e9),('ion_norm','ion_*_N',1e9),('lorentz_norm','lorentz_*_N',1e12)]:
  derived[key]=(norm(pattern)*factor,pattern+' 三轴模长 × '+format(factor,'g'))
 observed=point(x)[1:];need(len(observed)==len(FIELDS),'station width')
 need(set(derived)=={k for k,*_ in FIELDS}-set(raw),'unknown derived channel')
 result=[]
 for (k,label,u,f),actual in zip(FIELDS,observed):
  if k in derived:expect,note=derived[k]
  else:
   factor=scale(raw[k][3],u)
   need(math.isclose(factor,f,rel_tol=1e-13),'display unit '+k)
   expect=x[k]*factor;note='原始值 × '+format(factor,'.9g')
  need(actual!=None and math.isclose(actual,expect,rel_tol=1e-12),'display formula '+k)
  result.append(['地面站','派生量' if k in derived else raw[k][1],k,label,u,'仅显示','',note])
 return result
def catalog():
 t=table('telemetry',6);p=table('parameters',5);keys=header()
 need([r[0]for r in t]==keys,'telemetry source order or columns differ '+str((len(keys),set(keys)^{r[0] for r in t})))
 a,b=[entry(ROOT/'配置'/k)for k in ('physics.ini','camera.ini')]
 names([*a,*b],'configs');both=a|b
 need(set(both)=={r[0]for r in p},'config / catalog mismatch')
 u=usage(both)
 startup=asdict(Plan());need(set(startup)==set(LAUNCH),'launcher schema')
 data=[['启动项','任务设置',k,label,unit,'启动',str(startup[k]),'默认值，启动时可修改']for k,(label,unit)in LAUNCH.items()]
 for k,g,label,unit,effect in p:
  data.append(['配置',g,k,label,unit,effect,both[k],('physics.ini' if k in a else 'camera.ini')+' · '+', '.join(u[k])])
 rows=table('desk13',10)
 need(len(rows)==318 and {v[0] for v in rows}>set(both),'desk schema')
 for k,g,label,unit,effect,value,lo,hi,kind,alias in rows:
  if k not in both:data.append(['游戏物理台',g,k,label,unit,effect,value,'Alt+P · '+('可选 '+kind.replace('|',' / ') if '|' in kind else '范围 '+lo+' 至 '+hi)])
 data.extend(['原始遥测',g,k,label,unit,effect,'',note]for k,g,label,unit,effect,note in t)
 for s,h in HEADERS.items():
  names(h.split(','),s)
  for k in h.split(','):
   data.append(['导出观测',s,k,*OBS[k],'观测','',s+'.csv · 以 arrival_s 判断是否可取，不同产品可能来自同一帧'])
 data.extend(station({r[0]:r for r in t}))
 return data
def deployed():
 for p in HERE.glob('VLEO*.cfg'):need(sha(p)==sha(VLEO/p.name),'deployed '+p.name)
 need(sha(HERE/'VLEOOrbitLab.dll')==sha(VLEO/'Plugins/VLEOOrbitLab.dll'),'deployed VLEO plugin')
 need(len(list(RO.glob('VLEO*_x64.dll')))==5,'native bridge installation')
 need(len(list((VLEO/'PluginData').glob('*')))==8,'space weather and wind coefficients')
def write_catalog(data):
 template=(HERE/'physics_spec.template.html').read_text(encoding='utf8')
 content=json.dumps(data,ensure_ascii=False,separators=(',',':')).replace('<','\\u003c')
 SHEET.write_text(template.replace('@@DATA@@',content),encoding='utf8')
def inventory():
 groups=[
 '配置/*.ini','控制器/*.py','数据/天体星历/*.csv','数据/地球定向/*.bin','数据/地球定向/*.csv','数据/地球定向/*.json',
 '工具/*.cs','工具/*.cfg','工具/*.py','工具/*.ps1','工具/*.tsv','工具/*.html','工具/VLEOOrbitLab.dll','工具/VLEOStarTracker.exe',
 '工具/IRI2020/*.asc','工具/IRI2020/*.dat','工具/IRI2020/*.exe','工具/IRI2020/*.f90',
 '工具/NASA42/upstream/Model/Skymap07.txt','工具/longarc/reference.dat','工具/NASA42/*.c','工具/HWM14/*.f90',
 '工具/nrlmsise00/*.[ch]','工具/earth12/*.c','工具/zh13/*.cs',
 'KSP-RO/GameData/VLEOOrbitLab/PluginData/*','KSP-RO/GameData/VLEOOrbitLab/*.cfg','KSP-RO/GameData/VLEOFlightVisuals/*.cfg',
 'KSP-RO/GameData/VLEOKIUSandbox/*.cfg','KSP-RO/VLEO*_x64.dll','KSP-RO/nrlmsis21.dll','KSP-RO/KSP_x64.exe',
 'KSP-RO/KSP_x64_Data/Managed/Assembly-CSharp.dll','KSP-RO/GameData/**/*.dll','KSP-RO/GameData/RealSolarSystem/**/*.cfg',
 'KSP-RO/GameData/Principia/real_solar_system/*.cfg','KSP-RO/Physics.cfg','地表影像/BMNG-200405/index.json',
 '下载/ETOPO_2022_v1_60s_N90W180_surface.tif','下载/us_nga_egm08_25.tif','下载/GIBS-MODIS-CloudFraction.xml','下载/GIBS-CloudDay-2024-05-*.png',
 '下载/igs20.atx','下载/地球定向/finals2000A.all','下载/地球定向/EGM2008.head','下载/地球定向/fes2004_Cnm-Snm.dat',
 '下载/独立校核13/*.whl','下载/独立校核13/*.gfc','下载/独立校核13/packages/brahe/*.pyd',
 'runtime/python*.exe','runtime/python*.dll','runtime/python314._pth','runtime/Lib/site-packages/**/*.pyd','runtime/Lib/site-packages/**/*.dll',
 '记录/版本13验收工况.json','记录/版本13火箭与画面.json','记录/版本13模组汉化.json','记录/版本13单项验收.json','记录/版本13地表影像核验.json']
 groups+=['下载/'+i[0] for i in [*PRODUCTS.values(),*BRDC.values()]]
 for pattern in groups:
  files=sorted(x for x in ROOT.glob(pattern)if x.is_file())
  need(files,'missing '+pattern)
  yield from files
def snapshot():
 files={f.relative_to(ROOT).as_posix():sha(f)for f in inventory()}
 for item,h in json.loads((ROOT/'记录/版本13模组汉化.json').read_text(encoding='utf8'))['deployed'].items():
  p=(ROOT/item).resolve();need(p.is_relative_to(RO/'GameData') and sha(p)==h,'localized files '+item)
  files[item]=h
 for name,h in [*PRODUCTS.values(),*BRDC.values()]:need(files['下载/'+name]==h.lower(),'SP3 digest')
 return files
def main():
 ap=argparse.ArgumentParser()
 g=ap.add_mutually_exclusive_group()
 g.add_argument('--candidate',action='store_true',help='record inputs for acceptance, not a release')
 g.add_argument('--freeze',action='store_true',help='one-time release, refuses overwrite')
 g.add_argument('--check',action='store_true',help='compare physical baseline')
 g.add_argument('--render',action='store_true',help='refresh offline dictionary')
 opt=ap.parse_args()
 rows=catalog();deployed()
 counts=Counter(r[0]for r in rows);print(dict(counts))
 if opt.render or opt.freeze:write_catalog(rows)
 files=snapshot()
 digest=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
 if opt.candidate:
  need(not BASE.exists(),'v13 is already frozen')
  if CANDIDATE.exists():
   old=json.loads(CANDIDATE.read_text(encoding='utf8'))
   if old['sha256']!=digest:
    archive=ROOT/'记录'/('先前待验_v13_'+old['sha256'][:14]+'.json')
    if not archive.exists():archive.write_bytes(CANDIDATE.read_bytes())
   else:print('Candidate unchanged',digest);return
  CANDIDATE.write_text(json.dumps(dict(version=13,state='pending',utc=datetime.now(timezone.utc).isoformat(),counts=counts,sha256=digest,files=files),ensure_ascii=False,indent=2),encoding='utf8')
 if opt.freeze:
  from verify_release import verify,rocket
  from release_index import verify as check_index
  need(not BASE.exists(),'release baseline already exists')
  pending=json.loads(CANDIDATE.read_text(encoding='utf8'))
  need(pending['sha256']==digest and pending['files']==files and counts==pending['counts'],'candidate changed since launch')
  evidence=verify(preview=True); evidence['rocket']=rocket()
  need(files==snapshot(),'runtime inputs changed during acceptance')
  report=ROOT/'记录/版本13环境验收.json'
  report.write_text(json.dumps(evidence,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf8')
  with BASE.open('x',encoding='utf8')as f:
   json.dump(dict(version=13,state='frozen',utc=datetime.now(timezone.utc).isoformat(),candidate=sha(CANDIDATE),evidence=sha(report),
                  counts=counts,sha256=digest,files=files),f,ensure_ascii=False,indent=2)
  check_index(update=True)
 if opt.check:
  captured=json.loads(BASE.read_text(encoding='utf8'))
  need(captured['state']=='frozen' and captured['evidence']==sha(ROOT/'记录/版本13环境验收.json') and captured['candidate']==sha(CANDIDATE),'release evidence')
  old=captured['files']
  changed=[k for k in files.keys()|old.keys()if files.get(k)!=old.get(k)]
  need(not changed and captured['sha256']==digest and captured['counts']==counts,'baseline differs '+str(changed))
 print('PASS',len(files),'SHA256',digest)
if __name__=='__main__':main()
