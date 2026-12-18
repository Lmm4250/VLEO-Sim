"""Command line and desktop share exactly one launch planner. No project jobs."""
from mission import *
from dataclasses import dataclass
import os,shutil,subprocess,json
PY=Path(sys.executable).with_name('python.exe')
LOG=ROOT/'记录'
SITES={'直布罗陀海峡':'strait','维多利亚湖':'lake','自选经纬度':'custom','赤道交点':'node'}
EPOCHS={'05 月 09 日  ·  较平静':T0,'05 月 11 日  ·  磁暴':T1}
PROFILES={'RO  ·  真实地球沙盒':'KSP-RO'}
AEROS={'七组分  ·  箱体、导轨与镜头':2,'Storch  ·  六面':4,'平均气体  ·  六面':5,'姿态投影面积':1,'固定参考面积':3,'关闭中性气动':0}
ATMOS={'NRLMSIS 2.1':'MSIS21','NRLMSISE-00':'MSIS00'}
LIVE='本机闭环  ·  四传感器'
CONTROLS={'对地保持  ·  传感器反馈':[],LIVE:['-Controller'],'自由漂移':['-Drift'],'理想姿态反馈':['-IdealFeedback'],'等温刚体对照':['-Reference','-IdealFeedback']}
DETAIL={'仅本地影像':0,'沿轨细节  ·  按需补图':4,'沿轨均衡  ·  按需补图':2,'关闭附加图层':-1}
def configure():
 d=str(ROOT/'下载')
 os.environ.update(TMP=d,TEMP=d,PYTHONUTF8='1',PYTHONDONTWRITEBYTECODE='1',MPLCONFIGDIR=str(ROOT/'下载/matplotlib'))
def used():
 return sum(p.stat().st_size for p in (ROOT/'地表影像/S2-2021').glob('z*/*') if p.is_file())/1024**3
def pretty(x):
 if isinstance(x,str):return x
 return format(x,'.14f').rstrip('0').rstrip('.') if isinstance(x,float) else str(x)
def argv(items):
 return [v for k,x in items.items()for v in (k,pretty(x))]
def check(x,a,b,label,integer=False):
 try:y=float(x)
 except (ValueError,TypeError):raise ValueError(label+' 需要数字') from None
 if not a<=y<=b or (integer and int(y)!=y):raise ValueError(f'{label} 取值范围 {a} 至 {b}'+('，请用整数'if integer else ''))
 return int(y)if integer else y
@dataclass
class Plan:
 profile:str='KSP-RO'
 km:float=225
 apo:float=225
 inc:float=51.6
 region:str='strait'
 lat:float=36.05
 lon:float=-5.45
 epoch:int=T0
 down:bool=False
 seconds:int=120
 aero:int=2
 atmosphere:str='MSIS21'
 torque:float=1
 capacity:float=3
 fill:float=0
 rod:float=.2
 control:str=next(iter(CONTROLS))
 seed:int=20240509
 detail:int=0
 nadir:bool=True
 gps:bool=True
 def __post_init__(self):
  for k,a,b,name,integer in [('km',150,300,'近地点高度',0),('apo',150,300,'远地点高度',0),('inc',0,180,'倾角',0),('lat',-90,90,'纬度',0),('lon',-180,180,'经度',0),
     ('seconds',5,7200,'记录时长',1),('torque',.001,5000,'单轴力矩',0),('capacity',.01,100000,'单轴动量容量',0),('fill',-100,100,'Y 轮初始占用',0),('rod',0,.2,'磁偶极矩',0),('seed',1,2000000000,'种子',1)]:
   setattr(self,k,check(getattr(self,k),a,b,name,integer))
  validate(self.km,self.apo,self.inc)
  if self.control==LIVE and not self.gps:raise ValueError('本机闭环需要加载 GPS 星座')
  if self.atmosphere not in ATMOS.values():raise ValueError('不支持的大气模型')
  if self.profile not in PROFILES.values() or self.epoch not in EPOCHS.values() or self.aero not in AEROS.values() or self.region not in SITES.values() or self.control not in CONTROLS or self.detail not in DETAIL.values():raise ValueError('选择项无效')
  self.lan,self.phase=plan(self.km,self.apo,self.inc,self.region,self.lat,self.lon,self.epoch,self.down)
 def geometry(self,t):return track(self.km,self.apo,self.inc,self.lan,self.phase,self.epoch,t)
 def parameters(self):
  return dict(km=self.km,apo=self.apo,inclination=self.inc,lan=self.lan,phase=self.phase,ut=self.epoch,seconds=self.seconds)
 def cmd(self,only=False,menu=False,test=False,desk=False):
  args=['powershell.exe','-NoProfile','-ExecutionPolicy','Bypass','-File',str(HERE/'launch.ps1'),'-Instance',self.profile]
  if menu=='rocket':args+=['-Rocket','-Ut',str(self.epoch)]
  elif menu:args.append('-Menu')
  else:
   surf=self.detail>=0
   p=self.parameters()
   p.update(aero=self.aero,Atmosphere=self.atmosphere,MaxTorque=self.torque*.001,MaxMomentum=self.capacity*.001,WheelFill=self.fill*.01,Dipole=self.rod,Seed=self.seed)
   args+=argv({'-'+k:v for k,v in p.items()})+CONTROLS[self.control]
   if self.gps:args+=['-GPS']
   if not surf:args+=['-NoSurface']
   if self.nadir:args+=['-NadirCamera']
   if self.rod==0:args+=['-NoMagnet']
  if desk and not menu:args+=['-Desk']
  if only:args+=['-PlanOnly']
  if test:args+=['-Test','-ExitAfterTest']
  return args
 def fetch_args(self,dry=False):
  if self.detail<1:raise ValueError('请选择按需补图模式')
  p=self.parameters();p.update(detail=self.detail,limit=6,batch=256,tiles=36)
  return [str(PY),'-I','-B','-X','utf8',str(HERE/'prefetch.py')]+argv({'--'+k:v for k,v in p.items()})+(['--dry']if dry else [])
def run(args,timeout=60):
 r=subprocess.run(args,cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW,timeout=timeout)
 try:s=r.stdout.decode('utf8').strip()
 except UnicodeDecodeError:s=r.stdout.decode('gb18030',errors='replace').strip()
 if r.returncode:
  if 'already running' in s:raise ValueError('检测到 KSP 正在运行。请先退出该游戏，再开启下一次飞行。')
  raise RuntimeError(s[-1400:])
 return s
def logname(topic):return LOG/(topic+'_'+dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.log')
def fetch(p):
 path=logname('沿轨影像')
 with path.open('wb') as f:proc=subprocess.Popen(p.fetch_args(),cwd=ROOT,stdout=f,stderr=f,creationflags=subprocess.CREATE_NO_WINDOW)
 return path,proc
def start(p,menu=False,test=False,desk=False):
 if shutil.disk_usage(ROOT).free<4*1024**3:raise ValueError('当前磁盘不足 4 GiB，无法为游戏和遥测预留空间。')
 result=run(p.cmd(menu=menu,test=test,desk=desk))
 if 'KSP PID' not in result:raise RuntimeError(result)
 return result
def verify_plan():
 for p in [Plan(),Plan(control=LIVE),Plan(km=150,apo=300,inc=51.6,epoch=T1,down=True,aero=5,fill=-45,rod=0,detail=0,atmosphere='MSIS00'),
     Plan(region='node',inc=0,aero=1),Plan(region='custom',lat=60,lon=180,inc=105,control='自由漂移',detail=-1,seconds=100,gps=False)]:
  j=json.loads(run(p.cmd(only=True)));a=j['Arguments']
  assert ('-vleomsis21'in a)==(p.atmosphere=='MSIS21')
  assert j['Instance']==p.profile and '-vleo2u' in a and ('-vleogps'in a)==p.gps
  assert ('-vleocontroller'in a)==(p.control==LIVE)
  for k,v in dict(vleodemo=p.km,vleoapo=p.apo,vleoinc=p.inc,vleoaero=p.aero,vleophase=p.phase,vleolan=p.lan,vleout=p.epoch,vleofill=p.fill*.01,vleohmax=p.capacity*.001,vleotorque=p.torque*.001).items():
   assert abs(float(next(t for t in a if t.startswith('-'+k+'=')).split('=')[1])-v)<1e-8
  if p.detail>0:print(run(p.fetch_args(True)))
  print(j['Instance'],p.geometry(54),'checked')
 assert '-vleorocket' in json.loads(run(Plan().cmd(only=True,menu='rocket')))['Arguments']
 for d in [dict(control=LIVE,gps=False),dict(km=290,apo=280),dict(inc=1),dict(lat='nan'),dict(seed=0),dict(torque=-1),dict(region='custom',lon=181),dict(profile='..')]:
  try:Plan(**d)
  except ValueError:continue
  raise AssertionError(d)
if __name__=='__main__':
 configure();quickcheck();verify_plan()
