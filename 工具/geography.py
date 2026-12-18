"""Numerical surface inputs for a forward detector. Public rasters are read unchanged."""
from pathlib import Path
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from PIL import Image
from mission import ROOT,T0,T1
from receiver import geodetic
from scipy.ndimage import map_coordinates, gaussian_filter
from scipy.interpolate import RectBivariateSpline
from scipy.spatial.transform import Rotation as Rot
import numpy as np, math, xml.etree.ElementTree as ET
D=ROOT/'下载'
HEIGHT=D/'ETOPO_2022_v1_60s_N90W180_surface.tif'
GEOID=D/'us_nga_egm08_25.tif'
CMAP=D/'GIBS-MODIS-CloudFraction.xml'
FOLDER=ROOT/'地表影像'
# A 12-degree frame from 225 km can cover more than twelve 0.25° tiles.
# A bounded cache avoids decoding the entire footprint on every frame.
# Four concurrent decoders, shared by all Earth objects in this process.
DECODERS=ThreadPoolExecutor(max_workers=4,thread_name_prefix='tiles')
def cloudfile(t):
 return D/('GIBS-CloudDay-'+('2024-05-09'if t==T0 else'2024-05-11')+'.png')
def readgrid(path,size):
 old=Image.MAX_IMAGE_PIXELS
 try:
  Image.MAX_IMAGE_PIXELS=size[0]*size[1]+1
  with Image.open(path)as im:
   if im.size!=size or im.mode!='F':raise ValueError('Unexpected grid '+str(path))
   return np.asarray(im)
 finally:Image.MAX_IMAGE_PIXELS=old
def lookup(a,v,u,global_map=False):
 v,u=np.broadcast_arrays(v,u)
 # Global longitude is periodic. Latitude and individual tile edges are bounded.
 if global_map:v=np.clip(v,0,a.shape[0]-1)
 return map_coordinates(a,[v.ravel(),u.ravel()],order=1,mode='grid-wrap' if global_map else 'nearest',prefilter=False).reshape(v.shape)
def code(x):
 return (x[...,0].astype(np.uint32)<<16)+(x[...,1].astype(np.uint32)<<8)+x[...,2]
@lru_cache(maxsize=2)
def clouds(epoch):
 xml=ET.parse(CMAP)
 with Image.open(cloudfile(epoch))as im:rgba=np.asarray(im)
 rgb=code(rgba)
 table={}
 for a in xml.getroot():
  if a.get('transparent')=='false' and a.get('value','').isdigit():
   k=code(np.array([int(x)for x in a.get('rgb').split(',')]))
   table[int(k)]=.01*float(a.get('value'))
 unique,ix=np.unique(rgb,return_inverse=True)
 vals=np.array([table.get(int(k),-1)for k in unique],dtype='f')[ix].reshape(rgb.shape)
 vals[rgba[...,3]==0]=-1
 if not (vals>=0).any():raise ValueError('Cloud map invalid')
 return vals
LIGHT=299792458.
def apparent(n,beta):
 # Direction from the receiver towards the source. Inverse is beta -> -beta.
 root=np.sqrt(1-np.sum(beta*beta,axis=-1,keepdims=True))
 dot=np.sum(n*beta,axis=-1,keepdims=True)
 return (root*n+(1+dot/(1+root))*beta)/(1+dot)
def ground_rays(p,relative,bore,omega,terrain):
 # Work in inertial axes coinciding with E at reception. Annual velocity cancels
 # for a nearby source. Undo observer aberration before rotating the emitting
 # point forward to its Earth-fixed longitude. Avoid applying v*dt twice.
 spin=np.array([0.,0.,omega]) if np.isscalar(omega) else np.asarray(omega)
 v=relative+np.cross(spin,p)
 d=apparent(bore,-v/LIGHT)
 a,b=(6378137.,6356752.314245) if terrain else (6371000.,6371000.)
 s=distance_to_surface(p,d,a,b)
 if not np.isfinite(s).all():return None
 speed=np.linalg.norm(spin)
 axis=spin/max(speed,1e-30)
 angle=s[...,None]*(speed/LIGHT)
 x=p+s[...,None]*d
 ca,sa=np.cos(angle),np.sin(angle)
 q=ca*x+sa*np.cross(axis,x)+(1-ca)*np.sum(axis*x,axis=-1,keepdims=True)*axis-p
 return q/np.linalg.norm(q,axis=-1,keepdims=True)
def distance_to_surface(p,d,a,b):
 inv=np.array([1/a,1/a,1/b])
 v=d*inv;x=p*inv
 A=np.sum(v*v,axis=-1);B=np.sum(x*v,axis=-1);C=np.sum(x*x,axis=-1)-1
 disc=B*B-A*C
 return np.where((disc>=0)&(B<0),(-B-np.sqrt(np.maximum(0,disc)))/A,np.nan)

def undistort(x,y,k1,k2):
 # Invert rd = r(1 + k1 r² + k2 r⁴) on the central monotone branch.
 rd=np.hypot(x,y);r=rd
 for _ in range(8):
  rr=r*r;derivative=1+3*k1*rr+5*k2*rr**2
  if np.any(derivative<=0):raise ValueError('视场超过径向畸变的单调区间')
  delta=(r*(1+k1*rr+k2*rr**2)-rd)/derivative
  r=r-delta
  if np.max(np.abs(delta))<1e-12:break
 else:raise ValueError('相机径向畸变求逆未收敛')
 scale=np.divide(r,rd,out=np.ones_like(r),where=rd>0)
 return x*scale,y*scale

def pixel_velocity(u,v,depth,velocity,rate,focal,k1,k2):
 # qdot_C = -V_C - omega_C x q_C for a fixed point in rotating Earth axes.
 # Differentiate both perspective division and the radial distortion.
 vx,vy,vz=np.moveaxis(velocity,-1,0);wx,wy,wz=rate
 du=(u*vz-vx)/depth+u*v*wx-(1+u*u)*wy+v*wz
 dv=(v*vz-vy)/depth+(1+v*v)*wx-u*v*wy-u*wz
 rr=u*u+v*v;scale=1+k1*rr+k2*rr**2
 ds=2*(k1+2*k2*rr)*(u*du+v*dv)
 return focal*(scale*du+u*ds),focal*(scale*dv+v*ds)

class Earth:
 def __init__(self,terrain,epoch):
  self.terrain=bool(terrain)
  if self.terrain:
   self.dem=readgrid(HEIGHT,(21600,10800));self.geoid=readgrid(GEOID,(8640,4321))
  self.cloud=clouds(epoch)
  self.weights=(self.cloud>=0).astype('f')
  self.values=np.maximum(self.cloud,0)
  self.sources=set()
 def surface(self,lat,lon):
  # ETOPO cell centres and EGM08 vertical grid *nodes* differ by half a cell.
  dem=lookup(self.dem,(90-lat)*60-.5,((180+lon)%360)*60-.5,True)
  undulation=lookup(self.geoid,(90-lat)*24,((180+lon)%360)*24,True)
  return np.maximum(0,dem)+undulation
 def illumination(self,la,lo,normal,sun):
  # Derivatives over one ETOPO cell. Smooth the east gradient near the poles
  # by spanning more longitudes. Self-shading only, no cast shadow search.
  if not self.terrain:return normal@sun
  a,b=np.radians(la),np.radians(lo)
  da=1/120;db=da/np.maximum(.05,np.cos(a))
  m=6378137.*np.pi/180;g=1-.00669437999014*np.sin(a)**2
  east=(self.surface(la,lo+db)-self.surface(la,lo-db))/(2*db*m*np.maximum(1e-5,np.cos(a))/np.sqrt(g))
  north=(self.surface(la+da,lo)-self.surface(la-da,lo))/(2*da*m*(1-.00669437999014)/g**1.5)
  se=-np.sin(b)*sun[0]+np.cos(b)*sun[1]
  sn=-np.sin(a)*(np.cos(b)*sun[0]+np.sin(b)*sun[1])+np.cos(a)*sun[2]
  return (normal@sun-east*se-north*sn)/np.sqrt(1+east**2+north**2)
 def intercept(self,position,directions):
  d=directions.reshape(-1,3);p=position.reshape(-1,3)
  if self.terrain:
   t=distance_to_surface(p,d,6378137.,6356752.314245)
   for i in range(9):
    llh=geodetic(p+d*t[:,None])
    la,lo=np.nan_to_num(llh[:,0]),np.nan_to_num(llh[:,1])
    lat,lon=np.radians(la),np.radians(lo)
    n=np.stack([np.cos(lat)*np.cos(lon),np.cos(lat)*np.sin(lon),np.sin(lat)],1)
    dh=self.surface(la,lo)-llh[:,2]*1000
    if not np.any(np.abs(dh)>.05):break
    if i==8:
     t[np.abs(dh)>.05]=np.nan
     break
    t+=dh/np.minimum(-.05,np.sum(n*d,axis=1))
   latitude=llh[:,0];longitude=llh[:,1];altitude=llh[:,2]*1000
   latitude[~np.isfinite(t)]=np.nan;longitude[~np.isfinite(t)]=np.nan;altitude[~np.isfinite(t)]=np.nan
  else:
   t=distance_to_surface(p,d,6371000.,6371000.)
   g=p+d*t[:,None]
   latitude=np.degrees(np.arctan2(g[:,2],np.hypot(g[:,0],g[:,1])))
   longitude=np.degrees(np.arctan2(g[:,1],g[:,0]));altitude=t*0
  return latitude,longitude,altitude,t
 def pixel_grid(self,r,k,R,conf,sun=None):
  # Always include the true detector centre, even with even row or column counts.
  W,H=int(conf['sensor_width_px']),int(conf['sensor_height_px'])
  focal=.5*H/math.tan(math.radians(conf['vertical_fov_deg']*.5))
  temp=(float(r.d['T_sample_K'][k])-293.15) if 'T_sample_K' in r.d else 0.
  focal*=1+temp*float(conf.get('camera_focal_ppm_K',0))*1.e-6
  drift=temp*np.asarray(conf.get('camera_center_drift_px_K',[0.,0.]),float)
  if not focal>0 or drift.shape!=(2,) or not np.isfinite(drift).all():raise ValueError('相机热漂移参数无效')
  h=np.linspace(0,H-1,2*((H+7)//8)+1);w=np.linspace(0,W-1,2*((W+7)//8)+1)
  x,y=np.meshgrid((w-(W-1)/2-conf['principal_x_px']-drift[0])/focal,(h-(H-1)/2-conf['principal_y_px']-drift[1])/focal)
  k1,k2=conf['radial_k1'],conf['radial_k2']
  u,v=undistort(x,y,k1,k2)
  ray=np.stack([u,v,np.ones_like(x)],-1)
  ray/=np.linalg.norm(ray,axis=2)[:,:,None]
  C=r.ec[k]*R
  from earthref import rates
  spin=rates(r,k)
  rate=R.inv().apply(r.R[k].apply(r.omega[k])-spin)
  readout=(h/(H-1)-.5)*conf['camera_readout_ms']*.001
  # Frozen local angular rate, exact finite rotation for each row.
  row_rot=Rot.from_rotvec(readout[:,None]*rate)
  directions=(ray@row_rot.as_matrix().transpose(0,2,1))@C.as_matrix().T
  center,velocity=r.mounted(k,conf['camera_center_B_m'],'camera') if 'camera_shift_x_m' in r.d else r.mounted(k,conf['camera_center_B_m'])
  pos=center+readout[:,None,None]*velocity
  if conf.get('camera_light_time',0):
   directions=ground_rays(pos,velocity,directions,r.ec[k].apply(spin),self.terrain)
   if directions is None:return None
  la,lo,z,slant=self.intercept(np.broadcast_to(pos,ray.shape),directions)
  visible=np.isfinite(slant)
  if not visible.all():return None
  # Interpolate unit vectors through the antimeridian and polar cap, not angles.
  def up(q):
   return RectBivariateSpline(h,w,q.reshape(len(h),len(w)))(np.arange(H),np.arange(W))
  a,b=np.radians(la),np.radians(lo)
  xx=up(np.cos(a)*np.cos(b));yy=up(np.cos(a)*np.sin(b));zz=up(np.sin(a))
  latitude=np.degrees(np.arctan2(zz,np.hypot(xx,yy)));longitude=np.degrees(np.arctan2(yy,xx))
  centre=len(slant)//2
  base=latitude,longitude,float(z[centre]),float(slant[centre]),focal,rate
  if sun is None:return base
  n=np.column_stack((np.cos(a)*np.cos(b),np.cos(a)*np.sin(b),np.sin(a)))
  mu=n@sun
  view=-np.sum(n*directions.reshape(-1,3),axis=1)
  incident=self.illumination(la,lo,n,sun)
  vc=row_rot.inv().apply(C.inv().apply(velocity))[:,None,:]
  depth=slant.reshape(u.shape)*ray[...,2]
  vx,vy=pixel_velocity(u,v,depth,vc,rate,focal,k1,k2)
  # The reference velocity is instantaneous. Resampling an already rolling
  # image also requires the row-time derivative (implicit image motion).
  denom=1-vy*(conf['camera_readout_ms']*.001/(H-1))
  if np.min(denom)<=.05:raise ValueError('像点运动与逐行扫描接近同步，当前快门模型无效')
  sx,sy=vx/denom,vy/denom
  def field(q):return up(q).astype('f')
  def cosine(q):return np.clip(field(q),-1,1)
  centre_ray=(la[centre],lo[centre],mu[centre],view[centre],vx.flat[centre],vy.flat[centre])
  peak=np.hypot(sx,sy).max()*conf['camera_exposure_ms']*.001
  motion=(field(sx),field(sy)) if peak>.15 else None
  return (*base,dict(centre=centre_ray,mu=cosine(mu),view=cosine(view),incident=cosine(incident),
                     falloff=cosine(ray[...,2])**conf.get('vignetting_power',4.),motion=motion))
 def cloud_amount(self,la,lo):
  # Keep the original missing-cell mask. Interpolate over valid neighbours only.
  y=np.minimum(self.cloud.shape[0]-1,np.maximum(0,np.int32((90-la)*10)))
  x=np.int32((180+lo)*10)%self.cloud.shape[1]
  v=(90-la)*10-.5;u=((180+lo)%360)*10-.5
  num=lookup(self.values,v,u,True);den=lookup(self.weights,v,u,True)
  return np.where(self.cloud[y,x]>=0,num/np.maximum(den,.0001),-1)
 def albedo(self,lat,lon,gsd=0):
  # Asset RGB is only a relative radiometric proxy; these display mosaics are not calibrated radiance.
  shape=lat.shape;lat=lat.ravel();lon=(lon.ravel()+180)%360-180
  values=np.empty(len(lat),dtype='f');level=np.full(len(lat),-1,dtype=np.int8)
  for z in (4,2,1,0):
   left=np.where(level<0)[0]
   if not len(left):break
   scale=z if z else .2;size=2048 if z else 1200
   a=np.minimum(90*scale-1,np.floor(lat[left]*scale)).astype(int)
   b=np.floor(lon[left]*scale).astype(int)
   key=a*2048+b
   jobs=[]
   for tag,i in zip(*np.unique(key,return_index=True)):
    iy=int(a[i]);ix=int(b[i])
    path=FOLDER/(f'S2-2021/z{z}'if z else'BMNG-200405')/f'{iy}_{ix}.png'
    if not path.is_file():continue
    self.sources.add(path)
    pitch=111200/(size*scale)
    sy=round(min(5,.30*gsd/pitch),1)
    sx=round(min(8,.30*gsd/pitch/max(.06,math.cos(math.radians((iy+.5)/scale)))),1)
    jobs.append((tag,ix,iy,DECODERS.submit(loadtile,path,sy,sx)))
    if len(jobs)>=16:
     self.sample_tiles(jobs,values,level,z,left,key,lat,lon,scale,size);jobs=[]
   self.sample_tiles(jobs,values,level,z,left,key,lat,lon,scale,size)
  if (level<0).any():raise RuntimeError('全球底图存在空缺，停止输出该帧')
  return values.reshape(shape),level.reshape(shape)
 @staticmethod
 def sample_tiles(jobs,values,level,z,left,key,lat,lon,scale,size):
   for tag,ix,iy,task in jobs:
    sel=left[key==tag]
    lum,valid=task.result()
    U=(lon[sel]*scale-ix)*size-.5;V=(1-lat[sel]*scale+iy)*size-.5
    if valid is not None:
     ok=lookup(valid,V,U)>.98;sel=sel[ok];V=V[ok];U=U[ok]
    values[sel]=lookup(lum,V,U);level[sel]=z
@lru_cache(maxsize=40)
def loadtile(p,sy=0,sx=0):
 with Image.open(p)as im:
  a=np.asarray(im)
  y=a[...,0].astype('f')*.2126+a[...,1]*np.float32(.7152)+a[...,2]*np.float32(.0722)
  valid=a[...,3].astype('f')/255 if a.shape[-1]==4 else None
  if max(sy,sx)>.35:
   y=gaussian_filter(y if valid is None else y*valid,(sy,sx))
   if valid is not None:y/=np.maximum(gaussian_filter(valid,(sy,sx)),.001)
  return (y/255).astype('f'),valid

