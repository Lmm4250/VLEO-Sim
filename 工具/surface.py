"""Cache WMS geographic rasters for a small orbital corridor. No resampling on disk."""
import os,sys,struct,time,hashlib,subprocess,concurrent.futures,threading,math,json,zlib
from pathlib import Path
root=Path(__file__).resolve().parents[1]
cache=root/'地表影像'/'S2-2021'
service='https://titiler.terrascope.be/wms'
layer='esa-worldcover-s2rgbnir-10m-2021-v2_tcc'
EMPTY='ebf4f635a17d10d6eb46ba680b70142419aa3220f228001a036d311a22ee9d2a'
def blank(p):
 return p.is_file() and p.stat().st_size==67 and hashlib.sha256(p.read_bytes()).hexdigest()==EMPTY
lock=threading.Lock()
def geographic(t):
 a,b,z=t; step=1/z
 return (a*step,b*step,(a+1)*step,(b+1)*step)
def url(t):
 bbox=','.join('%g'%v for v in geographic(t))
 return f'{service}?service=WMS&request=GetMap&version=1.3.0&layers={layer}&styles=&crs=EPSG:4326&bbox={bbox}&width=2048&height=2048&format=image/png&transparent=true&time=2021-01-01'
def name(t):
 a,b,z=t
 return cache/f'z{z}'/f'{a}_{b}.png'
def verify(p):
 if not p.exists():return False
 with p.open('rb') as f:
  if f.read(8)!=b'\x89PNG\r\n\x1a\n':return False
  while True:
   h=f.read(8)
   if len(h)!=8:return False
   n,typ=struct.unpack('>I4s',h)
   if n>80_000_000:return False
   data=f.read(n);crc=f.read(4)
   if len(data)!=n or len(crc)!=4 or struct.unpack('>I',crc)[0]!=zlib.crc32(typ+data):return False
   if typ==b'IHDR' and (data[:10]!=struct.pack('>IIBB',2048,2048,8,6)):return False
   if typ==b'IEND':return f.read(1)==b''
def fetch(t):
 dst=name(t);tmp=dst.with_suffix('.part')
 empty=dst.with_suffix('.empty')
 if blank(empty):return True
 if blank(tmp):
  tmp.rename(empty);return True
 dst.parent.mkdir(parents=True,exist_ok=True)
 if verify(dst):return True
 if dst.exists():raise ValueError('Please inspect existing file '+str(dst))
 for trial in range(4):
  if trial:time.sleep(3*trial)
  # Dynamic WMS responses require a full image, not a resumed byte range.
  c=subprocess.run(['curl.exe','--silent','--show-error','--fail','--location',*(['--proxy',os.environ['VLEO_PROXY']] if os.environ.get('VLEO_PROXY') else []),'--connect-timeout','12','--max-time','120','--ssl-revoke-best-effort','-H','Accept: image/png','-H','User-Agent: VLEO-OrbitLab/1.0 (local educational map viewer)','-o',str(tmp),url(t)],capture_output=True)
  if c.returncode==0 and verify(tmp):
   tmp.rename(dst)
   with lock:
    print(time.strftime('%H:%M:%S'),'OK',t,dst.stat().st_size,flush=True)
   time.sleep(.45)
   return True
  if c.returncode==0 and blank(tmp):
   tmp.rename(empty)
   with lock:print(time.strftime('%H:%M:%S'),'no valid land pixels',t,flush=True)
   return True
  with lock:print('retry',t,c.returncode,c.stderr[:120],tmp.read_bytes()[:55] if tmp.exists() else '',flush=True)
 return False
def corridor():
 # Western Mediterranean, Morocco and Iberia. No need to fetch Atlantic-only cells off the Iberian shelf.
 for a in range(31,44):
  centre=-5.86-.27*(a+0.5-35.23)
  for b in range(-11,0):
   if abs(b+.5-centre)<=3.95:yield (a,b,1)
def core():
 for a in range(33,38):
  for b in range(-8,-3):yield a,b,1
def fine():
 for a in range(69,76):
  for b in range(-15,-9):yield a,b,2
def equator():
 # Daylight equatorial reference scene over Lake Victoria, not connected to a project site.
 for a in range(-2,2):
  for b in range(30,36):yield a,b,1
 for a in range(-2,2):
  for b in range(63,67):yield a,b,2
def optic():
 for a in range(142,147):
  for b in range(-24,-20):yield a,b,4
def inventory():
 db=[]
 for f in sorted(cache.glob('z*/*.png')):
  a,b=map(int,f.stem.split('_'));z=int(f.parent.name[1:]); t=(a,b,z)
  if not verify(f):raise ValueError(f)
  db.append({'path':f.relative_to(cache).as_posix(),'bbox_yx':geographic(t),'url':url(t),'sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'pixels':2048})
 holes=[p.relative_to(cache).as_posix() for p in sorted(cache.glob('z*/*.empty')) if blank(p)]
 (cache/'manifest.json').write_text(json.dumps(dict(source="ESA WorldCover project 2021. Contains modified Copernicus Sentinel data (2021) processed by ESA WorldCover consortium.",license="https://creativecommons.org/licenses/by/4.0/",empty=holes,layers=db),indent=1),encoding='utf-8')
 print('verified',len(db))
def main(args):
 if not args:args=['core']
 if args==['verify']:inventory();return
 ts=[]
 for k in args:
  if k=='core':ts+=list(core())
  elif k=='corridor':ts+=list(corridor())
  elif k=='fine':ts+=list(fine())
  elif k=='equator':ts+=list(equator())
  elif k=='optic':ts+=list(optic())
  else:
   a,b,z=map(int,k.split(','));assert -90<=a/z<90 and -180<=b/z<180 and z in (1,2,4)
   ts.append((a,b,z))
 ts=list(dict.fromkeys(ts))
 ts.sort(key=lambda t:abs(t[0]/t[2]-35.5)+abs(t[1]/t[2]+6))
 with concurrent.futures.ThreadPoolExecutor(2) as pool:
  bad=[t for t,ok in zip(ts,pool.map(fetch,ts)) if not ok]
 print('requested',len(ts),'failed',bad,flush=True)
 inventory()
 if bad:raise SystemExit(1)
if __name__=='__main__':main(sys.argv[1:])
