"""Prepare or validate the local interface for the fixed v13 engineering test."""
import csv, json, os, sys
from physics_spec import ROOT, BASE, sha, need

out=ROOT/'数据/环境接口'
record=ROOT/'记录'
entry=out/'标准入口.json'

link=record/'版本13标准列核对.json'
def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def line(p):
    with p.open(encoding='utf-8-sig', newline='') as f: return next(csv.reader(f))
def save(p,doc):
    payload=(json.dumps(doc,indent=2,ensure_ascii=False)+'\n').encode('utf8')
    if p.exists() and p.read_bytes()==payload: return
    tmp=p.with_suffix('.json.new')
    with tmp.open('xb') as f: f.write(payload)
    os.replace(tmp,p)

def verify(update=False,preview=False):
    prev=dict(interface='VLEO2U-interface/1.1',status='simulation_only',reference_columns=54,
              no_random_faults=True,paired_reference=False,allowed_reader='observation_stream.py',
              clock_rule='Time zero is record t=30 seconds. Use arrival_s to enforce deadlines.')
    key=load(record/'v13_polar/来源.json')['key']
    d=key+'_标准/'
    m=out/d/'manifest.json'
    mm=load(m)
    proof=record/('2U_接口核验_v13_'+key+'.json')
    local=record/('2U_闭环核验_v13_'+key+'.json')
    q,l=load(proof),load(local)
    need(mm['run']==q['run']==l['run']==key and prev['interface']==mm['schema'],'run')
    need(q['manifest_sha256']==sha(m) and all(sha(m.parent/k)==s for k,s in mm['sha256'].items()),'manifest')
    need(q['valid_frames']==l['contract']['identical_image_hashes']==29 and l['callbacks']==1201,'live')
    need(q['all_hashes_match'] and len(q['reference_empty'])==12 and q['reference_header_matches'],'payload')
    header=line(m.parent/'仅评分参考/参考载荷.csv')
    need(len(header)==len(set(header))==54,'column count')
    need([k for k in header if k.startswith(('r0_', 'v0_', 'delta_'))]==q['reference_empty'],'missing paired reference')
    check=dict(run=key,comparison='reference adapter header names and order only',
               matched_columns=len(header),header=header,unavailable=q['reference_empty'])
    expected=dict(prev,environment_version=13,run=key,manifest=d+m.name,manifest_sha256=sha(m),
        allowed_observations=d+'观测/',scoring_only=d+'仅评分参考/',counts=q['channels'],
        evidence='../../记录/'+proof.name,live_check='../../记录/'+local.name,baseline='../../记录/'+BASE.name)
    need((preview or load(BASE)['version']==13) and not expected['paired_reference'],'scope')
    need(mm['tracking']['contract_gap'] and l['tracking']['absent_acquisitions']==11 and l['tracking']['new_updates_inside']==0,'closed-loop gap')
    if preview:return expected
    if update:
        save(link,check)
        save(entry,expected)
    need(load(link)==check and load(entry)==expected,'interface index')
    print('Matched',key,len(header),'columns,',len(q['reference_empty']),'unavailable, images',q['valid_frames'])
if __name__=='__main__': verify(sys.argv[1:]==['--publish-local'])

