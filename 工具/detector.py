"""Monochrome raw detector simulation using actual KSP pose history in SI.
No image from the KSP viewer, truth pose, cloud flags or land labels enters the observation files.
The source mosaics are display products. Simulated DN are not radiometrically calibrated.
"""
from pathlib import Path
import csv,math,base64,hashlib,json,zlib
import numpy as np
from scipy.ndimage import gaussian_filter,map_coordinates
from scipy.spatial.transform import Rotation as Rot
from mission import ROOT,HERE
from geography import Earth,HEIGHT,GEOID,CMAP,cloudfile
import scene13
def data_files(r):
 epoch=int(float(r.tags['epoch_ut_s']))
 files=[Path(__file__),HERE/'geography.py',HERE/'detector.html',getattr(r,'camera_settings',ROOT/'配置/camera.ini'),CMAP,cloudfile(epoch)]
 if scene13.enabled(r.cfg):files.append(HERE/'scene13.py')
 if r.cfg['terrain']:files.extend([HEIGHT,GEOID])
 return files
def sha(p):
 with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
def tiles():
 return {p.relative_to(ROOT).as_posix():p.stat().st_size for p in sorted((ROOT/'地表影像/S2-2021').glob('z*/*.png'))}
def validate(c):
 def check(k,lo,hi,integer=False):
  v=c[k]
  if not lo<=v<=hi or integer and v!=int(v):raise ValueError(k+' 超出相机设置范围')
 for k,lo,hi in [('sensor_height_px',64,2160),('sensor_width_px',64,3840),('camera_bits',1,16),('cloud_obscuration',0,1),('terrain',0,1)]:
  check(k,lo,hi,True)
 for k,lo,hi in [('camera_period_s',.02,3600),('camera_exposure_ms',.01,20),('camera_readout_ms',0,100),
   ('camera_read_e',0,1e5),('camera_dark_e_s',0,1e7),('camera_full_well_e',50,1e7),('camera_peak_e_per_ms',0,1e8),
   ('optical_psf_px',0,20),('vertical_fov_deg',2,60),('pixel_gain_sigma',0,.5),('pixel_dark_sigma_e',0,100),
   ('vertical_optical_depth',0,5),('path_radiance',0,1),('radial_k1',-.1,.1),('radial_k2',-.01,.01),
   ('principal_x_px',-100,100),('principal_y_px',-100,100)]:check(k,lo,hi)
 if abs(c['camera_period_s']*50-round(c['camera_period_s']*50))>1e-6:raise ValueError('相机周期必须是 0.02 秒的整数倍')
 if (c['camera_exposure_ms']+c['camera_readout_ms'])/1000>min(c['camera_delay_s']*2,c['camera_period_s']):raise ValueError('相机读出时序冲突')
 if 'vignetting_power' in c:check('vignetting_power',0,8)
 scene13.validate(c)

def integrate(flux,motion,seconds):
 # Midpoint quadrature along the local image velocity; extend edge samples.
 dx,dy=(v*seconds for v in motion)
 n=max(2,min(41,int(np.ceil(np.hypot(dx,dy).max()*3))))
 y,x=np.ogrid[:len(flux),:flux.shape[1]]
 x=x.astype('f');y=y.astype('f');out=np.zeros_like(flux)
 for t in ((np.arange(n)+.5)/n-.5).astype('f'):
  out+=map_coordinates(flux,(y+dy*t,x+dx*t),order=1,mode='nearest',prefilter=False)
 return out/n

class Detector:
 def __init__(self,r):
  self._scene=self._sensor=None
  self.r=r
 @property
 def r(self):return self._run
 @r.setter
 def r(self,r):
  # Online mode replaces the pose record. Keep terrain and fixed-pattern
  # response while refreshing every quantity tied to this telemetry block.
  c=r.cfg;validate(c)
  scene=(c['terrain'],int(float(r.tags['epoch_ut_s'])))
  if self._scene!=scene:
   self.earth=Earth(*scene);self._scene=scene
  dims=(int(c['sensor_height_px']),int(c['sensor_width_px']))
  sensor=(getattr(r,'seed',None),dims,c['pixel_gain_sigma'],c['pixel_dark_sigma_e'])
  if self._sensor!=sensor:
   self.gain=np.maximum(0,1+r.rng(51).standard_normal(size=dims,dtype='f')*c['pixel_gain_sigma'])
   self.dark=r.rng(52).standard_normal(size=dims,dtype='f')*c['pixel_dark_sigma_e']
   self._sensor=sensor
  self.sun=r.v('sun_i_*_m')-r.pos
  self.bend=r.v('bend_*_rad')
  self.jitter=r.v('jitter_*_rad')
  self.full=int(2**c['camera_bits']-1)
  self._run=r
 def simulate(self,k):
  r=self.r;c=r.cfg;e=self.earth
  modern=scene13.enabled(c);self.scene_info=[]
  # q_IB * q_BC, where mount displacement includes the 42 support mean over the exposure.
  R=r.R[k]*Rot.from_rotvec(r.gear+self.bend[k]+r.exposure[k])
  sun=r.ec[k].apply(self.sun[k]/np.linalg.norm(self.sun[k]))
  grid=e.pixel_grid(r,k,R,c,sun)
  if grid is None:return None,None
  lat,lon,z,s,f,rate,field=grid
  clat,clon,mu0,cosv,vx,vy=field['centre']
  gsd=s/f
  dark_rate=c['camera_dark_e_s']
  if modern:
   flux,lev,clouds,self.scene_info=scene13.scene(r,k,e,lat,lon,gsd,sun,field)
   dark_rate=scene13.dark_rate(c,float(r.d['T_sample_K'][k]))
   self.scene_info.extend((dark_rate,c['imager_edge_sigma_px']))
  else:
   # Historical sensor transfer, retained for archived records.
   signal,lev=e.albedo(lat,lon,gsd)
   clouds=e.cloud_amount(lat,lon)
   daylight=np.maximum(0.,field['mu'])
   tau=c['vertical_optical_depth']
   trans=np.exp(-tau*(1/np.maximum(.05,daylight)+1/np.maximum(.05,field['view'])))
   direct=np.maximum(0.,field['incident'])*(daylight>0.)
   flux=signal*trans*direct+c['path_radiance']*(1-trans)*daylight
   if c['cloud_obscuration']:flux+=(.72*daylight-flux)*np.maximum(0,clouds)
  ok=clouds>=0;cover=float(np.mean(clouds[ok])) if ok.any() else ''
  flux*=field['falloff']
  vel=np.array([vx,vy])
  integration=c['camera_exposure_ms']*.001;trail=vel*integration
  jitter=np.abs(self.jitter[k,:2][::-1])*f
  sigma=np.hypot(c['optical_psf_px'],jitter)
  if field['motion'] is not None:flux=integrate(flux,field['motion'],integration)
  # Short trails (< 0.15 pixel across the field) use a matched central variance.
  else:sigma=np.hypot(sigma,trail/math.sqrt(12))
  if max(sigma)>50:raise ValueError('支架抖动超出模拟相机的点扩散范围')
  flux=scene13.optics(flux,sigma,c) if modern else gaussian_filter(flux,sigma[::-1])
  mean=np.maximum(0,flux*self.gain*(c['camera_peak_e_per_ms']*c['camera_exposure_ms'])+integration*dark_rate)
  rng=r.rng(10000+k+getattr(r,'frame_offset',0))
  photo=rng.poisson(mean).astype('f')
  full=c['camera_full_well_e']
  measured=np.minimum(full,photo)+rng.standard_normal(photo.shape,dtype='f')*c['camera_read_e']+self.dark
  if modern:measured=scene13.readout(r,k,measured,full,self.full)
  dn=np.rint(np.clip(measured/full,0,1)*self.full).astype('<u2')
  ref=[*np.roll(R.as_quat(canonical=True),1),clat,clon,z,s,gsd,mu0,cosv,*vel,*trail,*jitter,*sigma,
    float(ok.mean()),cover,*[float(np.mean(lev==i))for i in [0,1,2,4]],float(np.mean(dn==self.full)),float(dn.mean())]
  return dn,ref
def render(r,obs,truth):
 c=r.cfg;period=int(round(c['camera_period_s']*50))
 validate(c)
 if r.contract and period!=100:raise ValueError('标准相机要求 2 s 间隔，或选择通用导出')
 # Preserve cadence and bound disk use for long records. Include exposure centre t=56.
 stop=r.zero+56*50+1 if r.contract else r.n
 nmax=min(120,256*1024**2//(2*int(c['sensor_width_px']*c['sensor_height_px'])))
 times=range(r.zero,stop,period)[:nmax]
 if r.contract and len(times)!=29:raise ValueError('分辨率超过标准相机导出预算，请降低分辨率')
 model=Detector(r)
 raw=obs/'相机';raw.mkdir()
 frame_crc={};nh=0;example=None;labels='q_IC_w,q_IC_x,q_IC_y,q_IC_z,centre_lat_deg,centre_lon_deg,surface_h_m,slant_m,nadir_equiv_m_px,cos_sun,cos_view,vx_px_s,vy_px_s,smear_x_px,smear_y_px,jitter_x_px,jitter_y_px,sigma_x_px,sigma_y_px,cloud_known_frac,cloud_mean_known,BMNG_frac,S2_z1_frac,S2_z2_frac,S2_z4_frac,saturated_frac,mean_dn'.split(',')
 if scene13.enabled(c):labels.extend(scene13.LABELS)
 with (obs/'camera.csv').open('w',encoding='utf-8-sig',newline='')as o,(truth/'camera_reference.csv').open('w',encoding='utf-8-sig',newline='')as t:
  out=csv.writer(o);ref=csv.writer(t)
  out.writerow('frame_id,device_s,arrival_s,valid,status,exposure_ms,readout_ms,width_px,height_px,bits,file'.split(','))
  ref.writerow(['frame_id','t_s','ut_s','terrain','cloud_model',*labels])
  for j,k in enumerate(times):
   stamp,arrival=r.stamp(k,'camera');name='';status='no_power';metadata=['']*len(labels)
   if r.d['bus_power'][k]:
    dn,row=model.simulate(k)
    if dn is not None:
     metadata=[*row,*model.scene_info]
     assert len(metadata)==len(labels)
     status='ok';nh+=1;name=f'相机/f{j:04d}.npz'
     np.savez_compressed(obs/name,dn=dn)
     frame_crc[Path(name).name]=zlib.crc32(dn.tobytes())
     if example is None:example=(name,dn)
    else:status='outside_surface'
   out.writerow([j,stamp,arrival,int(status=='ok'),status,c['camera_exposure_ms'],c['camera_readout_ms'],int(c['sensor_width_px']),int(c['sensor_height_px']),model.full.bit_length(),name])
   ref.writerow([j,r.t[k],r.d['ut_s'][k],int(c['terrain']),int(c['cloud_obscuration']),*metadata])
 if example is not None:
  name,dn=example
  html=(HERE/'detector.html').read_text(encoding='utf8')
  html=html.replace('__FRAMES__',json.dumps(frame_crc)).replace('__DN__',base64.b64encode(dn.tobytes()).decode()).replace('__H__',str(dn.shape[0])).replace('__W__',str(dn.shape[1])).replace('__TOP__',str(model.full)).replace('__FILE__',name)
  (obs.parent/'相机读数.html').write_text(html,encoding='utf8')
 with (truth/'tiles.csv').open('w',encoding='utf-8-sig',newline='')as f:
  w=csv.writer(f);w.writerow(['path','sha256'])
  for p in sorted(model.earth.sources):w.writerow([p.relative_to(ROOT).as_posix(),sha(p)])
 return dict(camera_frames=len(times),camera_valid=nh,camera_last_s=float(r.t[times[-1]]),camera_limited=len(times)<len(range(r.zero,stop,period)))

