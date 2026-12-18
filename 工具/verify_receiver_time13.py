"""Re-evaluate the archived GPS receiver at the two velocity time references.
Same simulation state at each observation. Only swap the centre velocity.
No game, guidance, estimator from the project, or trajectory integration is run.
"""
from pathlib import Path
import json, csv
import numpy as np
from observations import ROOT,Run,digest,simulate12
from receiver import LAM

report=ROOT/'记录'
def load(p): return json.loads(p.read_text(encoding='utf8'))
def replay(name,diag):
    r=Run(diag['run'],False)
    assert r.v13 and r.synchronised and digest(r.p)==diag['sha256']
    mu=r.d['mu_m3s2'];p=r.pos;dt=r.d['physics_dt_s']
    dv=r.v('v*i_mps')+p*(.5*dt*mu/np.linalg.norm(p,axis=1)**3)[:,None]-r.vel
    bound=max(np.linalg.norm(dv,axis=1))
    assert abs(bound-diag['maximum_receiver_velocity_change_mps'])<1e-10
    samples=[];ctrl={};test={}; offset=round(r.cfg['gnss_period_s']*50)
    for i,k in enumerate(range(0,r.n,offset)):
        if not r.tracking.permits(k) or not r.d['bus_power'][k]: continue
        t=r.t[k];stamp,arr=r.stamp(k,'gnss')
        xyz,vel,axis=r.gnss(k)
        def observe(session,v):
            pt=(i,r.d['ut_s'][k],t,xyz,v,stamp,arr,r.clock[k],r.rates[k],axis)
            raw,pvt,_=simulate12([pt],r.cfg,r.seed,session)
            assert len(pvt)==1
            return raw,pvt[0]
        signals,fix=observe(ctrl,vel)
        alt,alt_fix=observe(test,vel+r.ec[k].apply(dv[k]))
        assert len(signals)==len(alt) and fix[:5]==alt_fix[:5]
        assert all(a[:4]==b[:4] for a,b in zip(signals,alt))
        num=max((abs(a[4]-b[4]) for a,b in zip(signals,alt)),default=0.)
        dop=max((abs(a[5]-b[5]) for a,b in zip(signals,alt)),default=0.)
        # Input differencing uses a centred 0.1 s range interval. Allow
        # microhertz for subtracting ranges of order 2e7 m in float64.
        assert dop<=np.linalg.norm(dv[k])/LAM+5.e-6
        result=dict(k=k,t_s=float(t),pairs=len(signals),max_code_m=num,max_doppler_Hz=dop,valid=bool(fix[4]))
        if fix[4]:
            diff=np.asarray(fix[5:11],float)-np.asarray(alt_fix[5:11],float)
            result.update(pvt_position_m=np.linalg.norm(diff[:3]),pvt_velocity_mps=np.linalg.norm(diff[3:]))
        samples.append(result)
    assert samples and all(x['valid'] for x in samples)
    out={k:max(x[k] for x in samples) for k in ('max_code_m','max_doppler_Hz','pvt_position_m','pvt_velocity_mps')}
    out.update(run=r.key,sha256=diag['sha256'],epochs=len(samples),channels=sum(x['pairs'] for x in samples),
               all_rows_velocity_change_bound_mps=bound,epochs_data=samples)
    print(name,'epochs',len(samples),'channels',out['channels'],'code_m',out['max_code_m'],'dop_Hz',out['max_doppler_Hz'],'pos_m',out['pvt_position_m'],'speed_mps',out['pvt_velocity_mps'])
    return out
if __name__=='__main__':
    timing=report/'版本13时步复核.json'
    report_data={'scope':'Time-reference sensitivity on the archived epochs only. All receiver epochs in the record, including those arriving after recording. No other force or state changed. No absolute accuracy inference.',
                 'source_sha256':digest(Path(__file__)),'timing_sha256':digest(timing),
                 'runs':{name:replay(name,diag) for name,diag in load(timing)['runs'].items()}}
    (report/'版本13导航时标复算.json').write_text(json.dumps(report_data,indent=2,ensure_ascii=False,allow_nan=False),encoding='utf8')

