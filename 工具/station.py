"""Local-only Open MCT source. No outbound network, remote commands, third-party assets or writes."""
from pathlib import Path
from http.server import ThreadingHTTPServer,BaseHTTPRequestHandler
from urllib.parse import parse_qs,urlsplit,unquote
import os,json,math,re,csv,argparse,datetime as dt,time,threading,webbrowser,socket,collections
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
DIST=(HERE/'OpenMCT'/'dist').resolve()
OFFSET=(dt.datetime(1951,1,1)-dt.datetime(1970,1,1)).total_seconds()
DIRS=['KSP-RO']
FIELDS=[
 ('h_rss_m','球面高度','km',.001),('h_ell_m','椭球高度','km',.001),
 ('nadir_deg','对地偏角','°',1), ('speed','惯性速度','km/s',.001), ('rel_speed_mps','相对大气速度','km/s',.001),
 ('rho_kgm3','中性大气密度','10⁻¹⁰ kg/m³',1e10), ('T_K','中性温度','K',1), ('drag_N','附加阻力','mN',1e3),
 ('srp_N','辐射作用力合量','μN',1e6), ('area_drag_m2','迎风投影','m²',1), ('sun_fraction','太阳可见比例','%',100),
 ('pressure','动压','mPa',1), ('angular','星体角速率','°/s',1), ('rate_error_radps','跟踪角速率偏差','mrad/s',1e3),
 ('wheel_x_Nm','X 轴轮力矩','mN·m',1e3), ('wheel_y_Nm','Y 轴轮力矩','mN·m',1e3), ('wheel_z_Nm','Z 轴轮力矩','mN·m',1e3),
 ('hx_Nms','X 轴轮动量','mN·m·s',1000), ('hy_Nms','Y 轴轮动量','mN·m·s',1000), ('hz_Nms','Z 轴轮动量','mN·m·s',1000),
 ('wheel_peak_ratio','最大单轴动量占用','%',100), ('unloading','卸载请求','0 / 1',1), ('limits','限幅标志','位掩码',1),
 ('aero_y_Nm','Y 轴气动力矩','μN·m',1e6),('mag_y_Nm','Y 轴磁力矩','μN·m',1e6),
 ('mag','地磁场强','μT',1e6),('dipole','磁偶极矩','A·m²',1),
 ('solar_W','光伏发电','W',1),('wheel_power_W','飞轮用电','W',1),('mtq_W','磁力矩器用电','W',1),
 ('cd','等效阻力系数','1',1),('Kn','克努森数','1',1),('dv_drag_cum_mps','累计阻力速度损失','mm/s',1e3),
 ('energy','电量','%',1), ('lat_geoc_deg','地心纬度','°',1), ('lon_deg','经度','°',1),
 ('sma_m','密切半长轴','km',.001), ('incl','轨道倾角','°',1), ('t_s','记录时长','s',1)]
BASE=len(FIELDS)
FIELDS+=[
 ('wind_n_mps','HWM14 北向风','m/s',1), ('wind_e_mps','HWM14 东向风','m/s',1),
 ('rho_base_kgm3','MSIS 原始密度','10⁻¹⁰ kg/m³',1e10),('rho_multiplier','情景密度倍率','倍',1),
 ('T_core_K','内部温度','K',1),('T_px_K','+X 面温','K',1),('T_mx_K','−X 面温','K',1),
 ('T_py_K','+Y 面温','K',1),('T_my_K','−Y 面温','K',1),('T_pz_K','对地面温','K',1),('T_mz_K','背地面温','K',1),
 ('aero_heat_W','气动吸热','W',1),('earth_abs_W','地球辐射吸热','W',1),('solar_abs_W','直接太阳吸热','W',1),
 ('radiated_W','热辐射散热','W',1),('residual_y_Nm','Y 轴剩磁力矩','nN·m',1e9),
 ('spin_y_radps','Y 轮转速','rpm',30/math.pi),('fric_y_Nm','Y 轮轴承摩擦','μN·m',1e6),
 ('bend_y_rad','热变形 Y','μrad',1e6),('flex_y_rad','采样支架转角 Y','μrad',1e6),
 ('jitter_y_rad','曝光内支架抖动 RMS Y','μrad',1e6),('imu_y_radps','42 陀螺 Y 读数','mrad/s',1000),
 ('star_valid','星敏最近一帧有效','0 / 1',1),('star_mask','星敏不可用原因','位掩码',1),
 ('star_age_s','上次星敏更新距今','s',1),('sun_angle_deg','星敏离日角','°',1),
 ('earth_margin_deg','星敏距地球边缘','°',1),('moon_margin_deg','星敏距月球边缘','°',1),
 ('control_err_rad','控制器姿态估计误差','μrad',1e6),('bus_power','供电有效','0 / 1',1)]
THERMAL=len(FIELDS)
FIELDS+=[
 ('wind_up_mps','垂直情景风','m/s',1),('q_Pa','动压核对','mPa',1e3),
 ('aero_x_Nm','X 轴气动力矩','μN·m',1e6),('aero_z_Nm','Z 轴气动力矩','μN·m',1e6),
 ('aero_norm','气动力矩模长','μN·m',1e6),('cp_drag_m','气动力等效垂臂','mm',1e3),
 ('fa_x_N','星体系 X 气动力','μN',1e6),('fa_y_N','星体系 Y 气动力','μN',1e6),('fa_z_N','星体系 Z 气动力','μN',1e6),
 ('gg_norm','重力梯度力矩','nN·m',1e9),('srp_norm','辐射与热反冲力矩','nN·m',1e9),
 ('plasma_norm','等离子体力矩','nN·m',1e9),('direct_N','直接太阳光压','μN',1e6),
 ('earthlight_N','地球辐射压力','μN',1e6),('recoil_N','热反冲','μN',1e6),
 ('f107_prev','前日 F10.7','sfu',1),('ap_3h','三小时 ap','指数',1),
 ('iri_ok','IRI 输出有效','0 / 1',1),
 ('ne_m3','电子数密度','10¹¹ m⁻³',1e-11),('Te_K','电子温度','K',1),
 ('Oplus_pct','O⁺ 离子占比','%',1),('tec_1500_TECU','至 1500 km 部分垂直 TEC','TECU',1),
 ('float_V','浮动电位估计','V',1),('charge_C','电荷估计','pC',1e12),
 ('debye_m','德拜长度','mm',1e3),('ion_norm','离子碰撞力','nN',1e9),
 ('lorentz_norm','洛伦兹力','pN',1e12)]
SPACE=len(FIELDS)
FIELDS+=[
 ('af_valid','分面模型有效','0 / 1',1),('af_spin_y_Nm','转动引起的 Y 轴气动力矩变化','pN·m',1e12),
 ('tam_mask','磁强计最近一次采样标记','位掩码',1),('tam_fresh','磁强计有未过时读数','0 / 1',1),
 ('tam_age_s','磁强计可用读数年龄','s',1),('tam_read','磁强计读数模长','μT',1e6),
 ('tam_ctrl','控制所用磁场模长','μT',1e6),('tam_self','磁力矩器在磁强计处的场强','μT',1e6),
 ('rod_demand','指令磁偶极矩模长','A·m²',1),('rod_heat_W','磁力矩器焦耳热','W',1)]
for side in ['px','py','pz','mx','my','mz']:
 label=('+'if side[0]=='p'else'−')+side[1].upper()
 FIELDS+=[('af_'+side+'_fx_N',label+' 面 X 向力','μN',1e6),('af_'+side+'_ty_Nm',label+' 面 Y 轴气动力矩','nN·m',1e9)]
TAM=len(FIELDS)
FIELDS+=[('earth_sw_in_W','地球反射短波入射功率','W',1),('earth_lw_in_W','地球长波入射功率','W',1),
 ('gas_px_Wm2','+X 面稀薄气体净热流','W/m²',1),('gas_mx_Wm2','−X 面稀薄气体净热流','W/m²',1),
 ('Texo_K','外逸层温度','K',1)]
V7=len(FIELDS)
FIELDS+=[('cell_V','电池端电压','V',1),('cell_A','电池电流 · 正值放电','A',1),('cell_oc_V','开路电压','V',1),
 ('cell_R_ohm','串联内阻','mΩ',1000),('cell_polar_V','极化电压','mV',1000),('cell_rc_J','极化储能','mJ',1000),
 ('cell_chemical_W','储能释放功率','W',1),('cell_W','电池端输出','W',1),('cell_heat_W','电池发热','mW',1000),
 ('eps_loss_W','电源总耗散','W',1),('eps_shunt_W','分流功率','W',1),('eps_base_W','常开电子设备','W',1),
 ('eps_native_W','游戏组件已扣电','W',1),('eps_available_W','负载可用功率上限','W',1),('eps_mask','供电限制标志','位掩码',1)]
V9=len(FIELDS)
FIELDS+=[('cmd_age_s','生效指令年龄','ms',1000),('drive_mask','驱动器限制','位掩码',1),('pilot_mode','本机指令模式','编号',1),
 ('motor_rail_V','驱动可用电压','V',1),('motor_fraction','热降额后电流比例','%',100)]
for what,name,unit,scale in [('request','星体轮力矩请求','μN·m',1e6),('axis','轮轴实际反作用','μN·m',1e6),('set','电机限幅目标','μN·m',1e6),
 ('servo','电机响应均值','μN·m',1e6),('motor','电机实际力矩','μN·m',1e6),('current','电机电流','mA',1e3)]:
 for axis in 'xyz':
  key=f'motor_{axis}_A' if what=='current' else f'{what}_{axis}_Nm'
  FIELDS.append((key,axis.upper()+' '+name,unit,scale))
V10=len(FIELDS)
FIELDS+=[('camera_extra_W','相机附加负载','W',1),('star_extra_W','星敏附加负载','W',1),('gnss_extra_W','GNSS 附加负载','W',1)]
for a in 'xyz':
 FIELDS+=[('stop_'+a+'_Nm',a.upper()+' 轴限位等效力矩','μN·m',1e6),('star_rms_'+a+'_rad','星敏曝光支架抖动 '+a.upper(),'μrad',1e6)]
QUARANTINE=set()
def metadata_ok(t):
 # A partial flight is valid for live display, a partial finalization is not exportable.
 try:
  fields=('demo_km','apo_km','inc','aero','initial_hy_fraction')
  h,a,i,model,fill=(float(t[k]) for k in fields)
  if not (150<=h<=a<=300 and 0<=i<=180 and model in range(6) and -1<=fill<=1):return False
  if t.get('stop_reason') or 'span_s' in t:
   if not 0<=float(t['span_s'])<=10000:return False
  elif not 0<float(t.get('seconds_requested','180'))<=10000:return False
  return True
 except (ValueError,TypeError,KeyError,OverflowError):return False
def complete_sidecars(path,t):
 required=['.ini']
 if t.get('environment_version')=='13':required+=['.camera.ini','.spots','.desk.json','.uncertainty.json']
 try:
  for ext in required:
   file=path.with_suffix(ext)
   if not file.is_file() or file.resolve()!=file or (ext!='.spots' and file.stat().st_size==0):return False
  return True
 except (OSError,ValueError,RuntimeError):return False
def files():
 out={}
 for inst in DIRS:
  d=ROOT/inst/'OrbitData'
  if not d.is_dir():continue
  for path in d.glob('VLEO_*.csv'):
   if not re.fullmatch(r'VLEO_(?:Principia|SWAOD)_\d{8}_\d{6}_\d{3}\.csv',path.name) or path.resolve()!=path:continue
   info=path.with_suffix('.txt')
   try:
    if not info.is_file() or info.resolve()!=info or path.stat().st_size<2500:continue
    tags=dict(line.split('=',1) for line in info.read_text(encoding='utf-8-sig').splitlines() if '=' in line)
    if not metadata_ok(tags) or tags.get('bus')!='VLEO2U' or tags.get('pulse')=='True':continue
    # KSP flushes the CSV header before the first batch. Keep the previous run
    # available until there is at least one complete sample to plot.
    with path.open('rb') as stream:
     header=stream.readline(131072);sample=stream.readline(131072)
     if not sample.endswith(b'\n') or sample.count(b',')!=header.count(b','):continue
    key=inst+'.'+path.stem
    out[key]=(path,tags,path.stat().st_mtime)
   except (OSError,ValueError):continue
 return out
def eligible(contract=True):
 out=[]
 for key,(p,t,m) in files().items():
  if not metadata_ok(t) or 'nasa42' not in t or not complete_sidecars(p,t) or t.get('gps')!='True' or t.get('gps_start_registered')!='True':continue
  if t.get('stop_reason')not in {'complete','manual stop','lap'}:continue
  if contract and (float(t.get('span_s','0'))<99.998 or t.get('fault_injection')!='False'):continue
  if contract and t.get('environment_version')=='13' and (t.get('contract_gap')!='True' or t.get('contract_cadence','True')!='True'):continue
  if contract and t.get('ro')=='True' and t.get('testflight')!='disabled':continue
  out.append((m,key,p,t))
 return sorted(out,reverse=True)
def runs():
 entries=[]
 for key,(p,t,modified) in files().items():
  if not metadata_ok(t):continue
  try:d=dt.datetime.fromtimestamp(modified)
  except (OSError,ValueError,OverflowError):continue
  acc=t.get('handoff_stable','')
  height=t['demo_km']+('×'+t['apo_km'] if t['demo_km']!=t['apo_km'] else '')
  mode='无中性气动' if t['aero']=='0' else ('自由漂移' if t.get('drift')=='True' else
       ('初始轮占用 '+str(round(100*float(t['initial_hy_fraction'])))+'% '+('无磁卸载' if t.get('dipole_limit_Am2')=='0' else '磁卸载')) if float(t['initial_hy_fraction'])!=0 else
       '捕获' if t.get('acquire')=='True' else {'1':'投影面积','3':'固定面积','4':'Storch','5':'平均气体'}.get(t.get('aero'),'七组分'))
  if t.get('stop_at_lap')=='True':mode=('边界停算 ' if t.get('stop_reason')=='RSS boundary' else '整圈试验 ')+mode
  if t.get('pilot')=='True':mode='本机闭环 · '+mode
  elif p.stem in QUARANTINE:mode='旧版 · GPS 隔离 · '+mode
  elif 'nasa42' not in t:mode='历史 · '+mode
  else:mode=('刚体对照 · ' if t.get('reference')=='True' else ('MSIS 2.1 · ' if t.get('neutral_model')=='NRLMSIS-2.1' else 'MSISE-00 · '))+mode
  label=' / '.join([key.split('.')[0]+' 2U',height+' km',t.get('inc','—')+'°',{'2315044800':'磁暴','2314872000':'平静'}.get(t.get('epoch_ut_s'),'联调'),
       mode,d.strftime('%m-%d %H:%M:%S')])
  entries.append({'id':key,'label':label,'modified':modified,'handoff':acc,'profile':key.split('.')[0],'trial':t.get('save','')})
 return sorted(entries,key=lambda item:-item['modified'])
def point(row):
 t=(float(row['ut_s'])+OFFSET)*1000
 x={k:float(v) for k,v in row.items()}
 x['speed']=math.hypot(*(x['v'+a+'i_mps'] for a in 'xyz'))
 x['pressure']=.5*x['rho_kgm3']*x['rel_speed_mps']**2*1000
 x['angular']=math.degrees(math.hypot(*(x['w'+a+'_b_radps'] for a in 'xyz')))
 x['energy']=100*x['ec']/x['ec_cap'] if x['ec_cap']>0 else 0
 x['incl']=x['inc_deg']
 x['mag']=math.hypot(*(x['geomag_'+a+'_T'] for a in 'xyz'))
 x['dipole']=math.hypot(*(x['dipole_'+a+'_Am2'] for a in 'xyz'))
 size=THERMAL if 'T_core_K'in x else BASE
 if 'iri_ok'in x:
  size=SPACE
  for k in ['aero','gg','srp','plasma','ion','lorentz']:
   x[k+'_norm']=math.hypot(*(x[k+'_'+j+('_N'if k in ['ion','lorentz']else'_Nm')] for j in 'xyz'))
  if x['iri_ok']!=1:
   for k in ('ne_m3','Te_K','Oplus_pct','tec_1500_TECU','float_V','charge_C','debye_m','ion_norm','lorentz_norm','plasma_norm'):x.pop(k,None)
 if 'tam_mask'in x:
  size=TAM
  for k,tag,unit in [('tam','tam_read','T'),('tam_ctrl','tam_ctrl','T'),('tam_self','tam_self','T'),('rod_cmd','rod_demand','Am2')]:
   x[tag]=math.hypot(*(x[k+'_'+j+'_'+unit] for j in 'xyz'))
  if x['tam_age_s']<0:x.pop('tam_age_s')
  if x['af_valid']==0:
   for k in list(x):
    if k.startswith('af_') and k!='af_valid':x.pop(k)
 if 'msis21'in x:
  size=len(FIELDS) if 'camera_extra_W' in x else V10 if 'drive_mask' in x else V9 if 'cell_V' in x else V7
  if x['msis21']==0:
   x.pop('Texo_K',None)
 return [round(t),*[x[k]*s if k in x and math.isfinite(x[k]) else None for k,n,u,s in FIELDS[:size]]]
class Buffer:
 def __init__(self):
  self.seek=0;self.seq=0;self.points=[];self.head=None;self.partial=b''
 def update(self,p):
  if p.stat().st_size<self.seek:self.__init__()
  with p.open('rb') as f:
   f.seek(self.seek)
   while data:=f.read(1024*1024):
    chunk=self.partial+data;self.seek=f.tell()
    *lines,self.partial=chunk.split(b'\n')
    for b in lines:
     if not b.strip():continue
     if self.head is None:self.head=b.decode('utf-8-sig').strip().split(',');continue
     if b.count(b',')+1!=len(self.head):continue
     if self.seq%10==0:
      try:
       a=b.decode('ascii').strip().split(',')
       self.points.append(point(dict(zip(self.head,a))))
      except (UnicodeError,ValueError,KeyError,OverflowError) as problem:
       self.__init__();raise ValueError('invalid telemetry row') from problem
     self.seq+=1
cache=collections.OrderedDict()
mutex=threading.Lock()
def dataset(key,after):
 p,info,_=files()[key]
 with mutex:
  obj=cache.get(key) or Buffer()
  obj.update(p);cache[key]=obj;cache.move_to_end(key)
  while len(cache)>3:cache.popitem(last=False)
  a=obj.points
  if not a:raise ValueError('empty')
  begin=a[0][0];end=a[-1][0]
  expect=begin+round(float(info.get('span_s') or info.get('seconds_requested','180'))*1000)
  vals=a if not after else [r for r in a if r[0]>after]
  return dict(first=begin,last=end,planned=expect,rows=obj.seq,complete=bool(info.get('stop_reason')) or end>=expect-30,
     reason=info.get('stop_reason',''),fields=[x[:3] for x in FIELDS[:len(a[0])-1]],data=vals)
TYPES={'.js':'text/javascript; charset=utf-8','.css':'text/css; charset=utf-8','.png':'image/png','.svg':'image/svg+xml','.jpg':'image/jpeg','.jpeg':'image/jpeg','.woff':'font/woff','.woff2':'font/woff2','.ttf':'font/ttf','.ico':'image/x-icon','.gif':'image/gif','.json':'application/json'}
class Handler(BaseHTTPRequestHandler):
 server_version="VLEOReplay/1"
 def log_message(self,*args):pass
 def deliver(self,content,mime,status=200,cache=False):
  self.send_response(status)
  self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(content)))
  self.send_header('Cache-Control','private, max-age=3600' if cache else 'no-store')
  self.send_header('X-Content-Type-Options','nosniff')
  self.send_header('Referrer-Policy','no-referrer')
  self.send_header('Content-Security-Policy',"default-src 'self' blob: data:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; style-src 'self' 'unsafe-inline'; connect-src 'self' blob: data:; frame-ancestors 'none'; object-src 'none'; base-uri 'self'")
  self.end_headers();self.wfile.write(content)
 def response(self,x):
  self.deliver(json.dumps(x,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode(),'application/json; charset=utf-8')
 def do_GET(self):
  try:
   if self.headers.get('Host') not in ('127.0.0.1:'+str(self.server.server_port),'localhost:'+str(self.server.server_port)):return self.send_error(403)
   u=urlsplit(self.path);p=unquote(u.path);args=parse_qs(u.query)
   if p=='/':return self.deliver((HERE/'station.html').read_bytes(),'text/html; charset=utf-8')
   if p=='/api/runs':return self.response(runs())
   if p=='/api/status':return self.response({'server':'vleo-openmct-v1'})
   if p=='/api/data':return self.response(dataset(args['id'][0],int(args.get('after',['0'])[0])))
   if p.startswith('/dist/') and re.fullmatch(r'/dist/[-A-Za-z0-9_./@ ]+',p):
    f=(DIST/p[6:]).resolve()
    if f.is_relative_to(DIST) and f.suffix.lower() in TYPES and f.is_file():
     return self.deliver(f.read_bytes(),TYPES[f.suffix.lower()],cache=True)
   self.send_error(404)
  except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
  except (KeyError,IndexError,ValueError,OSError,TypeError):self.send_error(400)
class LocalServer(ThreadingHTTPServer):
 allow_reuse_address=False
 def server_bind(self):
  if os.name=='nt':self.socket.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
  super().server_bind()
def main():
 a=argparse.ArgumentParser();a.add_argument('--port',type=int,default=5096);a.add_argument('--ttl',type=int,default=0);a.add_argument('--open',action='store_true')
 args=a.parse_args()
 with LocalServer(('127.0.0.1',args.port),Handler) as server:
  address='http://127.0.0.1:%d/'%args.port
  print('Open MCT 地面站仅监听本机',address,'  关闭本窗口即可停止。',flush=True)
  if args.open:webbrowser.open(address)
  if args.ttl:threading.Timer(args.ttl,server.shutdown).start()
  try:server.serve_forever()
  except KeyboardInterrupt:pass
if __name__=='__main__':main()
