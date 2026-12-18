"""2U launch geometry. These are osculating setup elements, not a replacement orbit integrator."""
from pathlib import Path
import math,sys,datetime as dt
HERE=Path(__file__).resolve().parent;ROOT=HERE.parent
MU=398600435436096.0;R=6371000.;OMEGA=360/86164.09622750532
T0=2314872000;T1=2315044800
rad=math.radians;deg=math.degrees
def wrap(lon):return (lon+180)%360-180
def greenwich(t):return (99.950408751145+OMEGA*t)%360
from functools import lru_cache
@lru_cache(maxsize=1)
def _grid():
 # Setup tools also run on stock Python, without NumPy.
 rows=(ROOT/'数据/地球定向/earth.csv').read_text(encoding='ascii').splitlines()
 return [tuple(map(float,line.split(',')[1:10])) for line in rows]
def ground(lat,lon,epoch,t,to_game):
 if epoch not in (T0,T1) or not -89<=t<=8500:raise ValueError('缺少该历元的地球定向数据')
 tab=_grid();x=t/30+4;j=math.floor(x);u=x-j
 k=j+305*(epoch==T1)
 w=[-u*(u-1)*(u-2)/6,(u+1)*(u-1)*(u-2)/2,-(u+1)*u*(u-2)/2,(u+1)*u*(u-1)/6]
 v=math.cos(rad(lat))*math.cos(rad(lon)),math.cos(rad(lat))*math.sin(rad(lon)),math.sin(rad(lat))
 def axis(a):
  return sum(w[l]*sum(v[b]*tab[k+l-1][3*b+a if to_game else 3*a+b]for b in range(3))for l in range(4))
 x,y,z=map(axis,range(3))
 return deg(math.atan2(z,math.hypot(x,y))),wrap(deg(math.atan2(y,x)))
def validate(h,a,i):
 if not (150<=h<=a<=300 and 0<=i<=180):raise ValueError('RSS 近地点和远地点须在 150 至 300 km 内，近地点不高于远地点。倾角取 0 至 180 度。')
def elements(h,a,i,lat,lon,epoch=T0,delay=54,descending=False):
 validate(h,a,i)
 if not (-90<=lat<=90 and -180<=lon<=180):raise ValueError('纬度须在 ±90°，经度须在 ±180°。')
 if abs(lat)>min(i,180-i)+1e-8:raise ValueError('此倾角到不了所选纬度。可提高轨道倾角，或改用赤道交点。')
 # Preserve the requested plane. Near a limiting inclination, display the
 # actual nearest reachable latitude instead of silently changing inclination.
 lat,lon=ground(lat,lon,epoch,delay,True)
 inc=rad(i);u=0 if abs(math.sin(inc))<1e-10 else math.asin(max(-1,min(1,math.sin(rad(lat))/math.sin(inc))))
 if descending:u=math.pi-u
 angle=math.atan2(math.cos(inc)*math.sin(u),math.cos(u))
 lan=(greenwich(epoch+delay)+lon-deg(angle))%360
 sma=R+500*(a+h);e=500*(a-h)/sma
 eccentric=2*math.atan2(math.sqrt(1-e)*math.sin(u/2),math.sqrt(1+e)*math.cos(u/2))
 M=eccentric-e*math.sin(eccentric)-delay*math.sqrt(MU/sma**3)
 return lan,deg(M)%360
def track(h,a,i,lan,phase,epoch,t):
 sma=R+500*(a+h);e=500*(a-h)/sma
 M=rad(phase)+t*math.sqrt(MU/sma**3)
 E=M
 for _ in range(4):E-=(E-e*math.sin(E)-M)/(1-e*math.cos(E))
 u=math.atan2(math.sqrt(1-e*e)*math.sin(E),math.cos(E)-e)
 lat=deg(math.asin(math.sin(u)*math.sin(rad(i))))
 lon=wrap(lan+deg(math.atan2(math.cos(rad(i))*math.sin(u),math.cos(u)))-greenwich(epoch+t))
 lat,lon=ground(lat,lon,epoch,t,False)
 return lat,lon,(sma*(1-e*math.cos(E))-R)*.001
def to_rss(height,lat):
 # Equivalent radius at a given WGS84 geodetic latitude and point height in km.
 a=6378137.;f=1/298.257223563;e2=f*(2-f);p=rad(lat)
 N=a/math.sqrt(1-e2*math.sin(p)**2);h=height*1000
 return (math.hypot((N+h)*math.cos(p),(N*(1-e2)+h)*math.sin(p))-R)/1000
def plan(h,a,i,reg,lat,lon,epoch,descending=False):
 if reg=='node':lat,lon=0.,0.
 if reg=='strait':lat,lon=36.05,-5.45
 if reg=='lake':lat,lon=0.,32.5
 if reg=='equator':lat=0.
 return elements(h,a,i,lat,lon,epoch,54,descending)
def quickcheck():
 for a,h,i,lat,lon in [(225,225,90,36.05,-5.45),(300,150,51.6,-25,-40),(225,225,180,0,179.9),(300,225,0,0,-179.9),(300,300,96.5,29,18)]:
  for down in [True,False]:
   l,m=elements(h,a,i,lat,lon,T1,descending=down)
   la,lo,z=track(h,a,i,l,m,T1,54)
   assert abs(la-lat)+abs(wrap(lo-lon))<(.18 if i in (0,180) else 1e-6) and h-1e-6<=z<=a+1e-6
 assert abs(to_rss(150,0)-157.137)<1e-7
 for angle in [51.6,90,96.7]:
  for down in [False,True]:
   lan,phase=plan(150,300,angle,'node',32,27,T0,down)
   around=[track(150,300,angle,lan,phase,T0,s) for s in (53,54,55)]
   assert abs(around[1][0])+abs(around[1][1])<1e-6
   assert (around[2][0]<around[0][0])==down
 print('16 geometry checks, ascending/descending node and WGS84 equator OK')
if __name__=='__main__':quickcheck()

