"""Read-only, arrival-ordered adapter. No scoring files, propagation, estimation or research jobs."""
from pathlib import Path
from collections import Counter
import argparse,csv,heapq,math,re
HEADERS={
 'gyro_50Hz':'id,device_s,arrival_s,wx_rad_s,wy_rad_s,wz_rad_s',
 'gyro_1s':'interval_end_id,device_s,arrival_s,valid,dtheta_x_rad,dtheta_y_rad,dtheta_z_rad',
 'star':'frame_id,device_s,arrival_s,valid,mask,q_IB_w,q_IB_x,q_IB_y,q_IB_z',
 'star_spots':'frame_id,device_s,arrival_s,spot,u_px,v_px,count_e',
 'gnss_L1':'epoch_id,device_s,arrival_s,prn,code_m,doppler_Hz',
 'gnss_PVT':'epoch_id,device_s,arrival_s,n_sv,valid,x_e_m,y_e_m,z_e_m,vx_e_m_s,vy_e_m_s,vz_e_m_s,clock_m,drift_m_s,postfit_m',
 'camera':'frame_id,device_s,arrival_s,valid,status,exposure_ms,readout_ms,width_px,height_px,bits,file'}
SOLVED=('gyro_1s','star','gnss_PVT','camera')
RAW=('gyro_50Hz','star_spots','gnss_L1','camera')
def source(path):
 d=Path(path).resolve(strict=True)
 if d.name!='观测' or not d.is_dir():raise ValueError('只允许把观测目录作为输入')
 return d
def rows(d,name,stop):
 p=d/(name+'.csv')
 if not p.exists() and name=='camera':return
 if p.resolve()!=p:raise ValueError('不允许目录外的观测文件')
 with p.open(encoding='utf-8-sig',newline='') as f:
  rdr=csv.DictReader(f)
  if rdr.fieldnames!=HEADERS[name].split(','):raise ValueError('列名或列序不匹配 '+name)
  last=-math.inf
  for row in rdr:
   if None in row or None in row.values():raise ValueError('列数不匹配 '+name)
   arrival=float(row['arrival_s'])
   if not math.isfinite(arrival) or arrival<last:raise ValueError('到达时刻异常 '+name)
   if arrival>stop:return
   last=arrival
   if name=='camera' and row['file'] and not re.fullmatch(r'相机/f[0-9]{4}\.npz',row['file']):raise ValueError('相机文件名异常')
   yield arrival,name,row
def events(folder,until=math.inf,channels=SOLVED):
 """Yield (arrival_s, channel, raw string dict) through until, inclusive. Check valid before use."""
 d=source(folder);names=tuple(channels);until=float(until)
 if math.isnan(until) or len(set(names))!=len(names) or any(k not in HEADERS for k in names):raise ValueError('参数错误')
 return heapq.merge(*(rows(d,k,until) for k in names),key=lambda e:e[0])
def pixels(folder,row):
 """Call with a delivered camera event. Only a relative DN frame path is accepted."""
 import numpy as np
 d=source(folder)
 if row.get('valid')!='1':raise ValueError('无效相机帧')
 path=row['file']
 if not re.fullmatch(r'相机/f[0-9]{4}\.npz',path) or (d/path).resolve()!=d/path:raise ValueError('相机文件名异常')
 with np.load(d/path,allow_pickle=False)as a:
  if a.files!=['dn']:raise ValueError('相机文件仅允许 dn 数组')
  img=a['dn']
 if img.dtype!=np.dtype('<u2') or img.shape!=(int(row['height_px']),int(row['width_px'])) or img.max()>=2**int(row['bits']):
  raise ValueError('相机读数格式错误')
 return img
if __name__=='__main__':
 ap=argparse.ArgumentParser(description='只读点数示例，按到达时刻过滤')
 ap.add_argument('folder',type=Path);ap.add_argument('--until',type=float,default=58);ap.add_argument('--raw',action='store_true')
 a=ap.parse_args()
 print(dict(Counter(name for _,name,row in events(a.folder,a.until,RAW if a.raw else SOLVED))))

