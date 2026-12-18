"""Verify immutable global image tiles and local high-resolution cache against their recorded digests."""
from pathlib import Path
import json,hashlib,sys
from collections import Counter
from mission import ROOT
from PIL import Image
def read(p):return json.loads(p.read_text(encoding="utf8"))
def sha(p):
 with p.open("rb")as f:return hashlib.file_digest(f,"sha256").hexdigest()
def check():
 parent=ROOT/'地表影像'
 b,s=parent/'BMNG-200405',parent/'S2-2021'
 bi=read(b/'index.json')
 assert bi['dimensions']==[86400,43200] and bi['crc_valid'] and bi['samples_checked']==5184
 base=bi['sha256']
 assert set(base)=={f'{i}_{j}.png'for i in range(-18,18)for j in range(-36,36)}
 assert len(list(b.glob('*.png')))==len(base)
 d={v['path']:v['sha256']for v in read(s/'manifest.json')['layers']}
 for v in map(json.loads,(s/'沿轨索引.jsonl').read_text(encoding='utf8').splitlines()):
  if v['result']=='available':d[v['file']]=v['sha256']
 local={f.relative_to(s).as_posix()for f in s.glob('z*/*.png')}
 assert local and local<=set(d)
 totals={};levels=Counter()
 for folder,paths,expected,size in [(b,base,base,1200),(s,local,d,2048)]:
  n=0
  for k in paths:
   file=folder/k
   assert file.resolve()==file and sha(file)==expected[k].lower(),file
   with Image.open(file)as im:assert im.size==(size,size)
   n+=file.stat().st_size
   if folder==s:levels[k.split('/')[0]]+=1
  totals[folder.name]=dict(count=len(paths),GiB=n/2**30)
 report=dict(tiles=totals,coverage_deg=bi['bounds_lon_lat'],crc_checked=True,parity_pixels=bi['samples_checked'],
   max_rgb_error=bi['max_rgb_decoder_difference'],levels=levels,index_sha256={p.name:sha(p) for p in [b/'index.json',s/'manifest.json',s/'沿轨索引.jsonl']})
 target=ROOT/'记录'/('版本13地表影像核验.json' if '--v13' in sys.argv else '版本12地表影像核验.json' if '--v12' in sys.argv else '地表影像覆盖与校验.json')
 target.write_text(json.dumps(report,indent=2,ensure_ascii=False),encoding='utf8')
 print(totals,levels)
if __name__=='__main__':check()
