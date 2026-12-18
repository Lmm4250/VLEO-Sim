"""Verification of a local contract export. Uses scoring data for QA only."""
from observations import Run,ROOT,HERE,OUT,digest,CHANNELS
from observation_stream import HEADERS,SOLVED,RAW,events,pixels
from scipy.spatial.transform import Rotation
from detector import Detector
from receiver import simulate,REF_FIELDS,nav_files,pvt,precise,antennas,antenna,LAM
from sp3 import Broadcast,GFZ,GPS_UTC,OMEGA,rot,C
from startracker import read_spots
import numpy as np,csv,json,math,argparse,datetime
from collections import Counter
from pathlib import Path
def table(p):
 with p.open(encoding='utf-8-sig',newline='')as f:return list(csv.DictReader(f))
def close(x,y,tol=1e-10):
 assert np.allclose(x,y,atol=tol,rtol=0),(np.max(np.abs(np.array(x)-y)),tol)
def quat(q):close(np.linalg.norm(q),1,2e-7)
def read_run(key,contract=True):
 if not key or key=='latest':raise ValueError('须显式提供 v12 或 v13 航次 key')
 r=Run(key,contract)
 if not (r.v12 and r.synchronised and 'star_count' in r.d and 'osc_bias_s' in r.d and r.p.with_suffix('.spots').is_file()):
  raise ValueError('该航次不是带实际星点和物理时钟的 v12 记录')
 return r
def write_report(label,report,version=12):
 target=ROOT/'记录'/(label+f'_v{version}_'+report['run']+'.json')
 if target.exists():target=target.with_name(target.stem+'_'+datetime.datetime.now().strftime('%Y%m%d_%H%M%S_%f')+'.json')
 text=json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False)
 with target.open('x',encoding='utf8') as file:file.write(text+'\n')
 print(target)
def verify_clock(r):
 c=r.cfg;d=r.d;dt=d['physics_dt_s']
 close(dt,.02,1e-6)
 close(d['osc_bias_s'][0],r.offset)
 close(np.diff(d['osc_bias_s']),d['osc_rate'][:-1]*dt[1:])
 close(d['osc_rate'],r.drift+r.tc*(d['T_sample_K']-293.15)+d['osc_err'],1e-14)
 assert np.all((d['bus_work_s']>=0)&(d['bus_work_s']<=1.5))
 length=8*np.asarray(c['bus_packet_B'])/(c['bus_Mbps']*1.e6)
 for i,name in enumerate(CHANNELS):
  bus=d[name+'_bus_s']
  assert np.all((bus>=0)&(bus<=1.5))
  assert np.all(bus[bus>0]+1e-12>=length[i]),name
  assert np.max(np.abs(d[name+'_tag_s']-r.channel_bias[name]))<max(1e-12,8*r.sigma)
 # Recover background occupancy from the first packet's completion, then
 # independently check the other five bookings and end-of-tick backlog.
 k=np.arange(r.n);on=d['bus_power'].astype(bool)
 busy=np.where(on,d['gyro_bus_s']-length[0],d['bus_work_s']).copy()
 carry=np.maximum(0.,np.r_[0.,d['bus_work_s'][:-1]]-dt)
 assert np.all((busy>=carry-2e-9)&(busy<=carry+.92*dt+2e-9))
 if c['bus_background_load']==0:close(busy,carry,2e-9)
 for i,active in ((0,on),(4,d['tam_sample']),(1,d['star_sample']),
                  (3,k%round(c['gnss_period_s']*50)==0),(2,k%round(c['camera_period_s']*50)==0),(5,k%5==0)):
  used=on&np.asarray(active,bool)
  if i==5:busy[used]=np.maximum(busy[used],dt[used])
  busy[used]+=length[i]
  close(d[CHANNELS[i]+'_bus_s'],np.where(used,busy-(dt if i==5 else 0),0.),2e-9)
 close(busy,d['bus_work_s'],2e-9)
 return {name:float(d[name+'_bus_s'].max()) for name in CHANNELS}
def timing(r,k,name):
 # End-of-step housekeeping is sampled one tick after the row's start.
 shift=.02 if name=='hk' else 0.
 t=float(r.t[k])+shift;d=r.d
 label=t+(d['osc_bias_s'][k]+shift*d['osc_rate'][k])+d[name+'_tag_s'][k]
 delay=r.cfg['housekeeping_delay_s' if name=='hk' else name+'_delay_s']
 at=round(t+delay+float(d[name+'_bus_s'][k]),12)
 assert at>=t-1e-12 and d[name+'_bus_s'][k]>=0
 return label,at
def actual_spots(r):
 frames={}
 with r.p.with_suffix('.spots').open(encoding='ascii') as f:
  for k in np.flatnonzero(r.d['star_sample']):
   n=int(r.d['star_count'][k]);m=int(r.d['star_matched'][k])
   assert n==r.d['star_count'][k] and m==r.d['star_matched'][k] and 0<=m<=n
   points=read_spots(f,k,n)
   assert np.all((points[:,:2]>=0)&(points[:,:2]<r.cfg['star_pixels']))
   mask=int(r.d['star_mask'][k]);valid=r.d['star_valid'][k]
   assert valid==int(mask==0)
   if valid:
    assert m>=max(5,math.ceil(.4*n)) and 0<=r.d['star_residual_px'][k]<=.18
    frames[k]=points
   else:
    assert m==0 and r.d['star_residual_px'][k]==-1 and (n==0 or mask&64)
    frames[k]=points[:0]
  # The contract export deliberately reads only the first 100 seconds.
  if not r.contract:assert not f.read()
 return frames
def verify_fix(nav,stamp,raw,fix):
 # Re-solve only from delivered codes, rates, GPS time and BRDC.
 answer=pvt(nav,stamp,raw)
 assert (answer is not None)==bool(fix)
 if answer is not None:
  close(answer[:3],fix[:3],1e-5);close(answer[3:6],fix[3:6],1e-6);close(answer[6:],fix[6:],1e-5)
def verify_signals(r,nav,raw,signals,times):
 cfg=r.cfg
 # Scoring-only checks. Recreate both L1 observables from the precise
 # product and confirm the broadcast diagnostics refer to a sent message.
 gfz=GFZ(r.time0);cal=antennas(gfz.ut)
 for z in signals:
  assert list(z)==REF_FIELDS.split(',')
  t=times[int(z['epoch_id'])];k=r.zero+50*t
  close([float(z['t_s']),float(z['receiver_clock_s']),float(z['rate_s_s'])],[t,r.clock[k],r.rates[k]],1e-14)
  prn=z['prn'];ut=r.d['ut_s'][k];rx,vx,axis=r.gnss(k)
  rho,tx,clk,rel,_,offset=precise(gfz,prn,ut,rx,cal)
  sec=ut-nav.base+GPS_UTC-rho/C
  message=nav.message(prn,sec)
  assert message is not None and sec>=message[0] and float(z['brdc_iode'])==message[-1][0]
  position,bclk,tgd=nav.position(message,sec)
  delta=np.linalg.norm(np.asarray(rot(-OMEGA*rho/C,position))-tx)
  close([float(z[s]) for s in ('geometric_m','sv_phase_offset_m','brdc_orbit_delta_m','brdc_clock_delta_m')],
        [rho,offset,delta,C*(bclk-clk)],1e-6)
  close([float(z[s]) for s in ('sat_clock_s','relativity_s','tgd_s')],[clk,rel,tgd],1e-14)
  close(float(z['brdc_age_s']),sec-message[0],1e-9)
  cosine=float(np.clip((tx-rx)@axis/rho,-1,1))
  close([float(z[s]) for s in ('rx_pcv_m','rx_group_m','echo_code_m','echo_phase_m')],antenna(cfg,cosine))
  side1,side2=[precise(gfz,prn,ut+dt,rx+dt*vx,cal) for dt in (.05,-.05)]
  rate=(side1[0]-side2[0]-C*(side1[2]-side2[2])+side1[4]-side2[4])/.10
  rate+=C*r.rates[k]-float(z['iono_rate_m_s'])+float(z['phase_rate_m_s'])+float(z['rate_noise_m_s'])
  close(-rate/LAM,float(raw[z['epoch_id'],prn]['doppler_Hz']),1e-6)
  code=float(z['geometric_m'])+C*(float(z['receiver_clock_s'])-float(z['sat_clock_s'])+float(z['tgd_s']))
  code+=sum(float(z[c]) for c in ('L1_code_delay_m','l1_bias_m','rx_group_m','echo_code_m','code_noise_m'))
  close(code,float(raw[z['epoch_id'],z['prn']]['code_m']),1e-6)
  assert float(z['elevation_deg'])>=cfg['gnss_mask_deg']
  angle=float(z['off_axis_deg']);assert 0<=angle<=cfg['gnss_beam_deg']
  close(float(z['relative_gain_dB']),10*math.log10(max(1e-5,math.cos(math.radians(angle))**cfg['gnss_cosine_power'])))
  assert float(z['partial_slant_TECU'])>=0 and float(z['L1_code_delay_m'])>=0
def validate(folder,key):
 p=Path(folder).resolve()
 m=json.loads((p/'manifest.json').read_text(encoding='utf8'))
 assert m['request']['mode']=='contract' and m['request']['camera']
 obs=p/m['allowed_inputs'];ref=p/m['scoring_only'];counts=m['counts']
 assert obs==p/'观测' and ref==p/'仅评分参考'
 assert {f.relative_to(p).as_posix() for f in p.rglob('*')if f.is_file()and f!=p/'manifest.json'}==set(m['sha256'])
 for base,lut in [(p,m['sha256']),(ROOT,m['request']['inputs'])]:
  for s,h in lut.items():
   f=(base/s).resolve(strict=True)
   assert f.is_relative_to(base) and digest(f)==h,s
 sources=table(ref/'tiles.csv')
 for z in sources:assert digest(ROOT/z['path'])==z['sha256']
 r=read_run(key);cfg=r.cfg
 assert m['run']==r.key
 for filename in (r.p,r.p.with_suffix('.spots'),HERE/'startracker.py',HERE/'VLEOStarTracker.exe',*nav_files(r.time0)):
  assert filename.relative_to(ROOT).as_posix() in m['request']['inputs']
 transport=verify_clock(r)
 rows={n:table(obs/(n+'.csv'))for n in HEADERS}
 assert len(list(obs.glob('*.csv')))==len(rows)
 all_events=list(events(obs,channels=HEADERS))
 assert len(all_events)==sum(map(len,rows.values()))
 assert all(b[0]>=a[0]for a,b in zip(all_events,all_events[1:]))
 before=list(events(obs,58))
 assert all(t<=58 for t,_,_ in before)
 assert all(int(a['epoch_id'])<=4 for _,n,a in before if n.startswith('gnss'))
 assert all(int(a['frame_id'])<=28 for _,n,a in before if n in ('camera','star'))
 assert all(int(a['interval_end_id'])<=57 for _,n,a in before if n=='gyro_1s')
 assert before==[e for e in all_events if e[0]<=58 and e[1] in SOLVED]
 # Exercise inclusive delivery at a real (non-grid-aligned) transport boundary.
 raw_gyro=rows['gyro_50Hz']
 if raw_gyro:
  arr=np.array([float(row['arrival_s']) for row in raw_gyro])
  edge=float(arr[np.argmin(abs(arr-58.))])
  for cutoff in (58.,np.nextafter(edge,-np.inf),edge,58.02):
   assert len(list(events(obs,cutoff,('gyro_50Hz',))))==int(np.count_nonzero(arr<=cutoff))
 assert not list(events(obs,-21))
 try:list(events(ref,channels=RAW));raise AssertionError('scoring folder accepted')
 except ValueError:pass
 times=[-20,-15,-10,-5,0,60,65,70]
 tags={'star':{},'gnss':{},'gyro':{},'camera':{}}
 for arrival,name,line in all_events:
  family=name.split('_')[0]
  sample=int(next(iter(line.values())))
  time={'gyro':lambda:sample*(.02 if name=='gyro_50Hz' else 1),'gnss':lambda:times[sample],
    'camera':lambda:sample*2,'star':lambda:sample*2}[family]()
  expected,at=timing(r,round(50*(time+r.origin)),family)
  close(arrival,at,1e-12)
  close(float(line['device_s']),expected,1e-12)
  tag=(float(line['device_s']),arrival)
  assert tags[family].setdefault(time,tag)==tag
 assert [len(rows[n])for n in ('gyro_1s','star','camera')]==[70,36,29]
 assert len(rows['gyro_50Hz'])==counts['gyro_raw']
 rates={int(a['id']):[float(a['w'+k+'_rad_s'])for k in 'xyz']for a in rows['gyro_50Hz']}
 assert list(rates)==[int(i-r.zero)for i in range(r.zero+1,r.n) if r.d['bus_power'][i]] and len(rates)==len(raw_gyro)
 if rates:close(list(rates.values()),r.v('imu_*_radps')[r.zero+np.array(list(rates))],1e-14)
 for line in rows['gyro_1s']:
  j=int(line['interval_end_id'])*50
  assert int(line['valid'])==int(all(i in rates for i in range(j-49,j+1)))
  if line['valid']=='1':
   # Independent ordered matrix product of the raw increments.
   total=np.eye(3)
   for i in range(j-49,j+1):total=total@Rotation.from_rotvec(.02*np.array(rates[i])).as_matrix()
   close(Rotation.from_matrix(total).as_rotvec(),[float(line['dtheta_'+k+'_rad'])for k in 'xyz'])
  else:assert not any(line['dtheta_'+k+'_rad']for k in 'xyz')
 valid=set();frames=actual_spots(r)
 assert [k for k in frames if k>=r.zero]==list(range(r.zero,r.n,100))
 for tag,item in enumerate(rows['star']):
  k=r.zero+tag*100
  assert int(item['frame_id'])==tag and int(item['mask'])==r.d['star_mask'][k] and int(item['valid'])==r.d['star_valid'][k]
  q=[item['q_IB_'+k]for k in 'wxyz']
  if item['valid']=='1':
   assert int(item['mask'])==0
   quat(list(map(float,q)));valid.add(item['frame_id'])
   close(list(map(float,q)),[r.d['star_q'+axis][k]for axis in 'wxyz'],1e-14)
  else:assert int(item['mask'])>0 and all(v==''for v in q)
 assert len(valid)==counts['star_valid']
 stars=table(ref/'star_catalog_match.csv')
 assert len(stars)==len(rows['star_spots'])==counts['spots']
 assert all(a['frame_id'] in valid and a['frame_id']==b['frame_id'] and a['spot']==b['spot']for a,b in zip(rows['star_spots'],stars))
 delivered=[(i,j,*pt) for i in range(36) for j,pt in enumerate(frames[r.zero+100*i])]
 assert len(delivered)==len(stars)
 for (i,j,*pt),a,match in zip(delivered,rows['star_spots'],stars):
  assert (int(a['frame_id']),int(a['spot']))==(i,j)
  close([float(a[c]) for c in ('u_px','v_px','count_e')],pt,1e-9)
  if int(match['skymap_row0'])==-1:assert all(match[c]=='' for c in ('sx_i','sy_i','sz_i','mag'))
  else:close(np.linalg.norm([float(match['s'+c+'_i']) for c in 'xyz']),1.,1e-10)
 signals=table(ref/'gnss_channel.csv')
 pairs={(z['epoch_id'],z['prn'])for z in signals}
 assert pairs=={(z['epoch_id'],z['prn'])for z in rows['gnss_L1']} and len(pairs)==len(signals)==len(rows['gnss_L1'])==counts['code_doppler_pairs']
 assert len(rows['gnss_PVT'])==counts['gnss_epochs']
 expected_ids=[i for i,t in enumerate(times) if r.d['bus_power'][r.zero+50*t]]
 assert [int(a['epoch_id']) for a in rows['gnss_PVT']]==expected_ids
 assert sum(int(a['valid']) for a in rows['gnss_PVT'])==counts['gnss_valid']
 nav=Broadcast(r.time0)
 raw={(a['epoch_id'],a['prn']):a for a in rows['gnss_L1']}
 fields=HEADERS['gnss_PVT'].split(',')[5:]
 for a in rows['gnss_PVT']:
  n=int(a['n_sv']);assert n==sum(i==a['epoch_id']for i,_ in pairs)
  assert (a['valid']=='1' and n>=4 and a['x_e_m'])or(a['valid']=='0' and not a['x_e_m'])
  ident=a['epoch_id'];t=times[int(ident)];k=r.zero+50*t
  obs_codes=[(sv,float(x['code_m']),float(x['doppler_Hz'])) for (idx,sv),x in raw.items() if idx==ident]
  if not int(a['valid']):assert not any(a[c] for c in fields)
  verify_fix(nav,(r.d['ut_s'][k]-t)+float(a['device_s']),obs_codes,[float(a[c])for c in fields] if int(a['valid']) else None)
 verify_signals(r,nav,raw,signals,times)
 # Deterministic geometric exclusion: Earth-facing antenna cannot see the above-horizon GPS sky.
 k=r.zero
 test=[(0,r.time0,0,r.rxe[k],r.vxe[k],0,.18,0,0,-r.rxe[k]/np.linalg.norm(r.rxe[k]))]
 code,fix,truth=simulate(test,{**cfg,'gnss_mask_deg':5,'gnss_beam_deg':80},r.seed)
 assert not code and not truth and len(fix)==1 and fix[0][3:5]==[0,0]
 v=table(ref/'参考载荷.csv')
 # Pin the public 54-field adapter contract without reading a research workspace.
 cols=['t_s','rho_kg_m3','T_K']
 for stem in ('v_rel_I_m_s','a_aero_I_m_s2','a_aero_RTN_m_s2','F_B_N','tau_B_Nm','delta_r_RTN_m','delta_v_RTN_m_s','r_I_m','v_I_m_s','r0_I_m','v0_I_m_s','q_IB','omega_BI_B_rad_s','body_rotvec_rad'):
  axes='wxyz' if stem=='q_IB' else 'RTN' if '_RTN_' in stem else 'xyz'
  cols.extend(stem+'_'+a for a in axes)
 cols+=['q_Pa','area_proj_m2','Cd_proj','Kn_proxy','drag_N']+['wind_I_m_s_'+axis for axis in 'xyz']
 assert list(v[0])==cols
 blanks=[s for s in v[0]if s.startswith(('delta_','r0_','v0_'))]
 assert len(blanks)==12 and len(v[0])==54 and len(v)==71
 for t,a in enumerate(v):
  assert int(a['t_s'])==t and {s for s in a if a[s]==''}==set(blanks)
  quat([float(a['q_IB_'+k])for k in 'wxyz'])
  k=r.zero+t*50
  close([float(a['F_B_N_'+j])for j in 'xyz'],r.v('fa_*_N')[k],1e-14)
  close([float(a['tau_B_Nm_'+j])for j in 'xyz'],r.v('aero_*_Nm')[k],1e-14)
 # Validate literal DN, not the display transfer function or an illustrative screenshot.
 camera=table(ref/'camera_reference.csv');flags=[];stats=[];example=None
 assert len(camera)==29 and counts['camera_frames']==29
 for a,b in zip(rows['camera'],camera):
  assert a['frame_id']==b['frame_id'] and int(a['frame_id'])*2==float(b['t_s'])
  if a['valid']=='0':
   assert not a['file'];continue
  img=pixels(obs,a)
  assert img.shape==(cfg['sensor_height_px'],cfg['sensor_width_px']) and int(a['bits'])==cfg['camera_bits']
  close(float(b['mean_dn']),img.mean())
  close(float(b['saturated_frac']),(img==2**int(a['bits'])-1).mean())
  fractions=[float(b[k+'_frac'])for k in ('BMNG','S2_z1','S2_z2','S2_z4')]
  close(sum(fractions),1);assert min(fractions)>=0
  flags.append(fractions);stats.append([float(b[q])for q in ('nadir_equiv_m_px','cloud_known_frac','saturated_frac')])
  if example is None:example=(r.zero+int(float(b['t_s'])*50),img.copy())
 assert len(flags)==counts['camera_valid']
 if example:
  det=Detector(r);k,first=example
  assert np.array_equal(det.simulate(k)[0],first)
  assert np.array_equal(det.simulate(k)[0],first)
  # Global fallback at caps and antimeridian. The same meridian maps to the same texel.
  lat=np.array([90.,-90.,0.,0.,89.95,-89.95]);lon=np.array([-10.,100.,-180.,180.,179.99,-179.99])
  rgb,lvl=det.earth.albedo(lat,lon);assert np.isfinite(rgb).all()and min(lvl)>=0 and rgb[2]==rgb[3]
  dirs=np.array([[1.,0.,0.],[-1.,0.,0.],[0.,0.,1.],[0.,0.,-1.]])
  la,lo,h,s=det.earth.intercept(dirs*6596000,-dirs)
  assert np.isfinite(s).all();close(la,[0,0,90,-90],1e-6);assert np.all((s>200e3)&(s<250e3))
 out=dict(run=r.key,files=len(m['sha256']),sources=len(sources),reference_header_matches=True,reference_empty=blanks,
   after_filter_58s=Counter(n for _,n,_ in before),channels={n:len(z)for n,z in rows.items()},no_fix_mask=True,valid_frames=len(flags),
   all_hashes_match=True,first_image_recomputed=bool(example),manifest_sha256=digest(p/'manifest.json'))
 if stats:out.update(mean_fraction_BM_z1_z2_z4=np.mean(flags,axis=0).tolist(),gsd_cloud_known_saturation_mean=np.mean(stats,axis=0).tolist())
 out.update(transport_peak_s=transport,spots_verified=len(delivered),broadcast_pvt_epochs=len(expected_ids))
 if r.v13:
  assert m['tracking']['contract_gap'] and m['tracking']['output_origin_record_s']==30 and len(expected_ids)==8
  out['tracking']=m['tracking']
  if flags:
   from scene13 import LABELS
   extra=[row for row,z in zip(camera,rows['camera'],strict=True) if z['valid']=='1']
   assert list(extra[0])[-9:]==list(LABELS) and np.isfinite([[float(x[k]) for k in LABELS] for x in extra]).all()
   assert all(0<=float(x['cloud_los_mean'])<=1 and 0<=float(x['cloud_shadow_mean'])<=1 for x in extra)
   assert len(extra)==len(flags)
   out['camera_extensions']=list(extra[0])[-9:]
 write_report('2U_接口核验',out,13 if r.v13 else 12)
 print(json.dumps(out,ensure_ascii=False))
if __name__=='__main__':
 ap=argparse.ArgumentParser();ap.add_argument('key');ap.add_argument('--folder',type=Path)
 a=ap.parse_args();validate(a.folder or OUT/(a.key+'_标准'),a.key)

