"""Finite, shared, size-bounded Sentinel-2 WMS prefetch for the 2U launch path."""
from pathlib import Path
from mission import *
from surface import cache,url,blank,geographic,name,verify
import os,json,time,argparse,hashlib,subprocess,shutil,msvcrt,contextlib
MiB=1024**2
# No deletion. Existing material counts towards the cap, including manual prefetch.
def usage():return sum(p.stat().st_size for p in cache.glob('z*/*') if p.is_file())
def candidates(args):
 pos=(args.km,args.apo,args.inclination,args.lan,args.phase,args.ut)
 height=max(pos[0],pos[1])
 validate(*pos[:3])
 assert args.detail in (1,2,4) and 5<=args.seconds<=7200 and args.ut in (T0,T1)
 # Prioritize projected first scene and centres of subsequent footprints.
 score={}
 def add(t,z,radius,priority):
  x,y,h=track(*pos,t)
  cs=max(.06,math.cos(rad(x)))
  for i in range(max(-90*z,math.floor((x-radius)*z)),min(90*z,math.floor((x+radius)*z)+1)):
   for j in range(math.floor((y-radius/cs)*z),math.floor((y+radius/cs)*z)+1):
    lat,lon=(i+.5)/z,(j+.5)/z
    dist=math.hypot(x-lat,(y-lon)*cs)
    dx=max(0,abs(x-lat)-.5/z);dy=max(0,abs(y-lon)-.5/z)*cs
    if math.hypot(dx,dy)>radius:continue
    cell=(i,(j+180*z)%(360*z)-180*z,z)
    val=priority+dist*z
    score[cell]=min(score.get(cell,1e6),val)
 def strip(t):
  offset=abs(t-54)*.13
  add(t,1,max(.35,height/475),1+offset)
  if args.detail>=2:add(t,2,.12,1.3+offset)
  if args.detail>=4:add(t,4,.04,2+offset)
 strip(54)
 for t in range(38,41+min(7200,args.seconds),5):strip(t)
 add(54,1,height*.0065,.75)
 if args.detail>=2:add(54,2,height*.0036,1)
 if args.detail>=4:add(54,4,height*.00195,1.3)
 for c in sorted(score,key=score.get):yield c
def state(c):
 dst=name(c)
 if dst.is_file() and dst.stat().st_size>67:return 'available'
 if blank(dst.with_suffix('.empty')):return 'ocean'
 return 'pending'
def download(c,limit):
 p=name(c);p.parent.mkdir(exist_ok=True,parents=True)
 tmp=p.with_suffix('.fetch')
 if state(c)!='pending':return state(c)
 if p.exists():return 'inspect'
 cmd=['curl.exe','--fail','--silent','--show-error','--location',*(['--proxy',os.environ['VLEO_PROXY']] if os.environ.get('VLEO_PROXY') else []),'--ssl-revoke-best-effort',
      '--connect-timeout','10','--max-time','75','--retry','1','--retry-delay','2','--max-filesize',str(int(limit)),
      '-H','Accept: image/png','-H','User-Agent: VLEO-OrbitLab/1.1 (local educational WMS viewer)','--output',str(tmp),url(c)]
 # WMS is generated on request, no ranged resume. Only the selected public bounding box is sent.
 r=subprocess.run(cmd,capture_output=True,creationflags=subprocess.CREATE_NO_WINDOW)
 if r.returncode!=0:return 'network'
 if blank(tmp):p=tmp.with_suffix('.empty');result='ocean'
 elif verify(tmp):result='available'
 else:return 'invalid'
 if p.exists():return 'inspect'
 tmp.rename(p)
 record={'file':p.relative_to(cache).as_posix(),'url':url(c),'box':geographic(c),'size':p.stat().st_size,
         'sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'result':result}
 with (cache/'沿轨索引.jsonl').open('a',encoding='utf-8')as f:f.write(json.dumps(record,separators=(',',':'))+'\n')
 return result
def prepare(a,log=print):
 cells=list(candidates(a))
 if a.dry:
  return dict(total=len(cells),existing=sum(state(c)=='available'for c in cells),pending=sum(state(c)=='pending'for c in cells),used_bytes=usage())
 cache.mkdir(exist_ok=True,parents=True)
 with (cache/'prefetch.lock').open('a+b')as lock:
  lock.seek(0)
  try:msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
  except OSError:return dict(reason='已有预取任务在运行')
  start=used=usage()
  maximum=min(int(a.limit*1024*MiB),used+a.batch*MiB)
  n=ocean=errors=skipped=0;reason='航段完成'
  for c in cells:
   if state(c)!='pending':skipped+=1;continue
   if used+18*MiB>maximum or n+ocean>=a.tiles:reason='达到本次图块或空间限额';break
   if shutil.disk_usage(cache).free<max(20*1024**3,18*MiB):reason='磁盘空间保护';break
   if errors>=3:reason='服务暂不可用，保留离线底图';break
   result=download(c,min(18*MiB,maximum-used))
   if result=='available':n+=1
   elif result=='ocean':ocean+=1
   else:errors+=1
   used=usage()
   log(f'{result} {c}  +{(used-start)/MiB:.1f} MiB')
   time.sleep(.35)
  return dict(reason=reason,images=n,empty=ocean,errors=errors,hit=skipped,added_MiB=round((used-start)/MiB,2),cache_GiB=round(used/MiB/1024,3))
def main():
 p=argparse.ArgumentParser()
 for key,default in dict(km=225.,apo=225.,inclination=90.,lan=42.04,phase=32.4,ut=T0,seconds=180,detail=4,limit=6.,batch=256,tiles=36).items():
  p.add_argument('--'+key,type=type(default),default=default)
 p.add_argument('--dry',action='store_true')
 a=p.parse_args()
 if not (.1<=a.limit<=200 and 1<=a.batch<=4096 and 1<=a.tiles<=400):raise ValueError('缓存限额超出范围')
 print(prepare(a,lambda s:print(s,flush=True)))
if __name__=='__main__':main()
