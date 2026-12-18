"""Shared image-to-attitude kernel for live rows and replay.

Only the renderer receives the simulated pose. Raw spot counts and detections
are used by the blind solver. No on-board quaternion or star identity is read.
"""
from pathlib import Path
import atexit,subprocess,weakref
import numpy as np
HERE=Path(__file__).resolve().parent
_active=weakref.WeakSet()

def _settings(r):
 values=[]
 for key,value in sorted(r.cfg.items()):
  if key.startswith('star_'):
   values.append(key+'='+','.join(str(float(v)) for v in np.atleast_1d(value)))
 return str(int(r.seed))+'\n'+'\n'.join(values)+'\n\n'

class Tracker:
 def __init__(self,settings):
  self.settings=settings
  self.process=subprocess.Popen([str(HERE/'VLEOStarTracker.exe')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,
   stderr=subprocess.PIPE,text=True,encoding='ascii',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
  _active.add(self)
  self.process.stdin.write(settings)
 def close(self):
  p=self.process
  if p is None:return
  self.process=None
  try:p.stdin.close()
  except BrokenPipeError:pass
  try:p.wait(timeout=2)
  except subprocess.TimeoutExpired:p.kill();p.wait()
  p.stdout.close();p.stderr.close()
 def __del__(self):
  if getattr(self,'process',None) is not None:self.close()
 def observe(self,values):
  p=self.process
  if not np.isfinite(values).all():raise ValueError('星敏输入包含无效数值')
  try:
   p.stdin.write(' '.join(repr(float(v)) for v in values)+'\n');p.stdin.flush()
   header=p.stdout.readline().split()
  except BrokenPipeError:header=[]
  if len(header)!=8:raise RuntimeError('星敏内核未返回完整帧 '+p.stderr.read(1024))
  valid,count,matches=map(int,header[:3]);rms=float(header[3])
  q=list(map(float,header[4:]))
  stars=[]
  for _ in range(count):
   entry=p.stdout.readline().split()
   if len(entry) not in (4,8):raise RuntimeError('星敏输出截断')
   stars.append((*map(float,entry[:3]),int(entry[3]),*map(float,entry[4:])))
  return valid,q,stars,matches,rms

@atexit.register
def _stop():
 for item in list(_active):item.close()

def close(state):
 if state and 'tracker' in state:state.pop('tracker').close()

def _input(r,k):
 d=r.d
 def vec(key):return np.array([d[key.replace('*',axis)][k] for axis in 'xyz'])
 if 'star_bend_x_rad' in d:
  tilt=vec('star_bend_*_rad')+vec('star_mount_*_rad')
  rms=vec('star_rms_*_rad')
 else:
  # Historical v11 telemetry stores pre-transfer structural coordinates.
  tilt=.15*vec('bend_*_rad')+.2*vec('star_mount_*_rad')
  rms=.2*vec('star_rms_*_rad')
 beta=vec('star_beta_i*') if r.cfg['star_aberration'] else np.zeros(3)
 q=np.array([d['optical_q'+axis][k] for axis in 'wxyz']) if 'optical_qw' in d else np.roll(r.R[k].as_quat(),1)
 return np.r_[d['ut_s'][k],q,r.omega[k],tilt,rms,beta]

def read_spots(stream,k,count):
 line=stream.readline()
 a=np.fromstring(line.strip(),sep=',')
 if not line.endswith('\n') or len(a)!=2+3*count or a[0]!=k or a[1]!=count or not np.isfinite(a).all():
  raise ValueError('星敏星点帧与遥测不符 '+str(k))
 pts=a[2:].reshape(count,3)
 if (pts[:,2]<0).any():raise ValueError('无效星点电荷')
 return pts

def flight_spots(r,idx):
 # Use actual in-game detections. Re-render only to assign AFTER-THE-FACT
 # identities in the scoring directory, never to replace the flight solution.
 rows,spots,scoring=measure(r,idx)
 by_id={(a[0],a[3]):a[4:] for a in spots}
 ids={(a[0],a[1]):a[2:] for a in scoring}
 actual=[];references=[];lookup={k:(tag,stamp,arrival) for tag,k,stamp,arrival in idx}
 with r.p.with_suffix('.spots').open(encoding='ascii') as stream:
  for k in np.flatnonzero(r.d['star_sample']):
   pts=read_spots(stream,k,int(r.d['star_count'][k]))
   if k not in lookup or not r.d['star_valid'][k]:continue
   tag,stamp,arrival=lookup[k]
   for seq,(u,v,e) in enumerate(pts):
    actual.append([tag,stamp,arrival,seq,u,v,e])
    modeled=by_id.get((tag,seq))
    match=ids.get((tag,seq)) if modeled is not None and np.hypot(u-modeled[0],v-modeled[1])<.02 else None
    references.append([tag,seq,*(match or [-1,'','','',''])])
 return actual,references

def measure(r,idx,state=None):
 """Return star.csv, star_spots.csv, star_catalog_match.csv rows, in that order."""
 owned=state is None
 if owned:state={}
 settings=_settings(r)
 rows=[];spots=[];scoring=[]
 try:
  if 'tracker' in state and state['tracker'].settings!=settings:close(state)
  for tag,k,stamp,arrival in idx:
   # Recompute identification failure. Physical exclusions retain precedence.
   mask=int(r.d['star_mask'][k])&~64
   if mask:valid,q=0,None;state['last']=(0,0,-1.)
   else:
    if 'tracker' not in state:state['tracker']=Tracker(settings)
    valid,q,points,matches,rms=state['tracker'].observe(_input(r,k))
    state['last']=(len(points),matches,rms)
    if not valid:mask|=64
    else:
     for seq,(u,v,e,sid,*identity) in enumerate(points):
      spots.append([tag,stamp,arrival,seq,u,v,e])
      scoring.append([tag,seq,sid,*(identity if sid>=0 else ['']*4)])
   rows.append([tag,stamp,arrival,valid,mask,*(q if valid else ['']*4)])
  return rows,spots,scoring
 finally:
  if owned:close(state)
