"""Isolated checks on generated inputs. Never starts the game or any research process."""
from pathlib import Path
import json,subprocess,os,sys,datetime,hashlib,time
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
TESTS={'verify_tracking13.py':[],'verify_channels.py':['--no-report'],'verify_scene13.py':['--one-frame'],
 'verify_uncertain13.py':['--aero-dll',str(HERE.parent/'KSP-RO/VLEOVleo_x64.dll')],'verify_lap13_unit.py':[],
 'orbit13.py':['--self-test'],'verify_desk13.py':[]}
def check():
 env=dict(os.environ,PYTHONUTF8='1',TEMP=str(ROOT/'下载'),TMP=str(ROOT/'下载'),OPENBLAS_NUM_THREADS='1',OMP_NUM_THREADS='1',PYTHONDONTWRITEBYTECODE='1')
 records={}
 for script,args in TESTS.items():
  t=time.perf_counter()
  p=subprocess.run([sys.executable,'-B','-X','utf8',str(HERE/script),*args],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,encoding='utf8',errors='replace',timeout=300)
  print(script,p.returncode,round(time.perf_counter()-t,2),p.stdout[-125:].strip(),flush=True)
  if p.returncode:raise RuntimeError(p.stdout[-1600:])
  records[script]=dict(code=p.returncode,stdout=p.stdout,sha256=hashlib.sha256((HERE/script).read_bytes()).hexdigest())
 report=dict(utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),tests=records,isolated=True)
 p=ROOT/'记录/版本13单项验收.json'
 p.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
if __name__=='__main__':check()
