"""UTC to ITRF adapter shared by setup, sensors and independent replay. SI."""
from pathlib import Path
from functools import lru_cache
import math
import numpy as np
from scipy.spatial.transform import Rotation
ROOT=Path(__file__).resolve().parent.parent
HOME=ROOT/'数据/地球定向'
EPOCH=2314872000.
PERIOD=86164.09622750532
ANGLE=math.radians(99.950408751145)
@lru_cache(maxsize=1)
def grid():
 a=np.loadtxt(HOME/'earth.csv',delimiter=',')
 if a.shape!=(610,24)or not np.isfinite(a).all():raise ValueError("地球定向表无效")
 return a.reshape(2,305,24)
def locate(t,delta,offset):
 s=np.asarray(t,dtype=float)-EPOCH
 day=(s>86400).astype(int);sec=s-172800*day
 if np.any((sec< -1e-5)|(sec>8500)):raise ValueError('时间在仿真历元附近的地球定向有效窗口外')
 x=np.maximum(sec,0)/delta+offset
 j=np.floor(x).astype(int)
 return day,j,x-j
def cubic(T,t,delta,offset):
 day,j,u=locate(t,delta,offset)
 u=u[...,None]
 return T[day,j-1]*(-u*(u-1)*(u-2)/6)+T[day,j]*((u+1)*(u-1)*(u-2)/2)-T[day,j+1]*((u+1)*u*(u-2)/2)+T[day,j+2]*((u+1)*u*(u-1)/6)
def reference(t):
 t=np.asarray(t,dtype=float)
 a=cubic(grid(),t,30.,4)
 delta=a[...,1:10].reshape(t.shape+(3,3))
 theta=2*np.pi*(t%PERIOD)/PERIOD
 z=Rotation.from_rotvec(np.stack((theta*0,theta*0,-theta),axis=-1)).as_matrix()
 return delta@z,a[...,10:13],a[...,13:18]
def ground(lat,lon,t,to_game):
 p,l=np.radians((lat,lon))
 v=np.array([math.cos(p)*math.cos(l),math.cos(p)*math.sin(l),math.sin(p)])
 d=cubic(grid(),t,30.,4)[1:10].reshape(3,3)
 x,y,z=(d.T if to_game else d)@v
 return math.degrees(math.atan2(z,math.hypot(x,y))),math.degrees(math.atan2(y,x))
def rates(r,k):
 if 'earth_wx_radps' in r.d:return np.array([r.d['earth_w'+x+'_radps'][k] for x in 'xyz'])
 return np.array([0.,0.,2*math.pi/r.d['rotation_s'][k]])
def position_frames(r):
 if 'ie_00' in r.d:
  T=np.stack([r.d['ie_'+str(i)+str(j)]for i in range(3)for j in range(3)],axis=1).reshape(-1,3,3)
  r.ec=Rotation.from_matrix(T)
  w=r.v('earth_w*_radps')
  r.vxe=r.ec.apply(r.vel-np.cross(w,r.pos))
 else:
  d=r.d
  r.ec=Rotation.from_rotvec(np.column_stack([np.zeros(r.n),np.zeros(r.n),-2*np.pi*(d['ut_s']%d['rotation_s'])/d['rotation_s']]))
  r.vxe=r.ec.apply(r.vel)-np.cross(np.array([0.,0.,2*np.pi/d['rotation_s'][0]]),r.rxe)

