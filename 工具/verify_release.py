"""Read-only release audit. Validates recorded flights without running KSP or starting a research task."""
import csv,hashlib,json,math,sys,re
from pathlib import Path
from release_index import verify as verify_index
from physics_spec import CANDIDATE,BASE,ROOT,RO,HERE,config,snapshot,sha,need,catalog,deployed,Counter
REPORT=ROOT/'记录'
def load(f):return json.loads(f.read_text(encoding='utf-8-sig'))
def verify(preview=False):
 from check_components13 import TESTS
 from verify_desk13 import flight as desk
 from orbit13 import LIMITS
 from verify_lap13 import TOL
 base=load(CANDIDATE if preview else BASE)
 if not preview:need(base['state']=='frozen' and sha(CANDIDATE)==base['candidate'] and sha(REPORT/'版本13环境验收.json')==base['evidence'],'freeze seals')
 units=load(REPORT/'版本13单项验收.json')['tests']
 need(set(units)==set(TESTS) and all(v['code']==0 and v['sha256']==sha(HERE/k) for k,v in units.items()),'isolated tests')
 deployed();files=snapshot();counts=Counter(x[0]for x in catalog())
 need(files==base['files'] and hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==base['sha256'],'physics differs')
 need(counts==base['counts'],'catalog')
 need([p.name for p in ROOT.iterdir() if p.is_dir() and (p/'KSP_x64.exe').exists()]==['KSP-RO'],'active profiles')
 master=load(REPORT/'版本13验收工况.json')
 timing=load(REPORT/'版本13时步复核.json')
 nav=load(REPORT/'版本13导航时标复算.json')
 need(nav['source_sha256']==sha(HERE/'verify_receiver_time13.py') and nav['timing_sha256']==sha(REPORT/'版本13时步复核.json'),'GNSS time source')
 index=verify_index(preview=True) if preview else None
 if not preview:verify_index()
 need(master['version']==base['version']==13,'version')
 need(set(timing['runs'])==set(master['satellite'])=={'polar','low','night'},'flight set')
 need(all(sha(HERE/k)==timing['source_sha256'][k] for k in ('verify_loads.py','verify_timing.py'))
      and sha(HERE/'longarc/reference.dat')==timing['reference_sha256'],'timing diagnostic sources')
 result={'physics_sha256':base['sha256'],'files':len(files),'fields':counts,'flights':{},
    'timing_sha256':sha(REPORT/'版本13时步复核.json'),'navigation_timing_sha256':sha(REPORT/'版本13导航时标复算.json'),
    'status_note':'timing_screen uses the predeclared discrete integrator checks. The alternative continuous screen is retained for diagnosis.',
    'unit_tests':list(units),'localization':load(REPORT/'版本13模组汉化.json')['statistics']}
 need(master['checks']['independent_brahe']==LIMITS and master['checks']['lap']==TOL,'independent limits')
 def provenance(name,key,archived):
  evidence=REPORT/('v13_'+name)
  need(archived['key']==key and archived['candidate']==base['sha256'] and all(sha(evidence/k)==h for k,h in archived['sha256'].items()),name+' candidate or logs')
  log=(evidence/'KSP.log').read_text(encoding='utf-8-sig',errors='replace')
  statuses=re.findall(r'\[VLEOChinese13\] zh-cn [^\n]+',log)
  need('zh-cn' in '\n'.join(log.splitlines()[:5]) and len(statuses)==1 and 'menuSites=0 ' not in statuses[0],name+' localization')
  session=(evidence/'session.log').read_text(encoding='utf-8-sig',errors='replace').rsplit('RSS sandbox initialization requested.',1)[-1]
  need('Desk active ' in session and 'fields=318 channels=539' in session and 'Test ended normally' in session and 'Desk rejected' not in session,name+' desk')
  need('Monitor reverted' not in session and 'Unified monitor folded KER=2 KAC=1 ' in session and 'Illegal byte sequence' not in log,name+' unified monitor')
  if name=='polar':need('Desk preset roundtrip PASS' in session,'in-game preset roundtrip')
  check=load(REPORT/('2U_独立传播_v13_'+key+'.json'))
  p=RO/'OrbitData'/(key.split('.')[1]+'.csv');case=master['lap'] if name=='lap' else master['satellite'][name]
  need(check['passed'] and check['run']==key and check['flight_sha256']==sha(p) and len(check['checkpoints'])>1 and all(sha(ROOT/k)==h for k,h in check['sha256'].items()),name+' Brahe provenance')
  limits=LIMITS['lap' if name=='lap' else 'short']
  need(check['limits']==limits and all(0<=max(x[k]for x in check['checkpoints'])==check['maxima'][k]<limit for k,limit in limits.items()),name+' propagation')
  return dict(localization=statuses[0].strip(),independent=check['maxima'],desk=desk(key,case['uncertainty']))
 for name,case in master['satellite'].items():
  plan=case['plan']
  evidence=REPORT/('v13_'+name)
  archived=load(evidence/'来源.json')
  need(all(sha(evidence/k)==h for k,h in archived['sha256'].items()),name+' recorded logs')
  arc=load(REPORT/('载荷交叉核验_v13_'+name+'.json'))['records'][0]
  key=arc['run']
  need(archived['key']==key and nav['runs'][name]['run']==key and nav['runs'][name]['sha256']==arc['hashes']['.csv'],name+' source identity')
  need(arc['internal']['max_error_W']<master['checks']['independent_limits']['energy_account_W_lt'],name+' electrical accounting')
  audit=load(REPORT/('2U_一致性_'+key+'.json'))
  path=RO/'OrbitData'/(key.split('.')[1]+'.csv')
  tags=dict(l.split('=',1) for l in path.with_suffix('.txt').read_text(encoding='utf-8-sig').splitlines() if '='in l)
  need(audit['run']==key and audit['version']==base['version'] and audit['rows']==plan['seconds']*50+1 and audit['columns']==counts['原始遥测'] and audit['station_fields']==counts['地面站'],name+' dimensions')
  need(audit['sha256']==sha(path) and all(sha(path.with_suffix(ext))==h for ext,h in arc['hashes'].items()),name+' files')
  more=provenance(name,key,archived)
  need(more['desk']['changes']==(14 if name=='low' else 0),name+' uncertainty')
  for k,n in [('ro',True),('stop_reason','complete'),('gps',True),('gps_start_registered',True),('fault_injection',False),('pilot',name=='polar'),('testflight','disabled'),('neutral_model','NRLMSIS-2.1'),('handoff_stable',True)]:
   need(tags[k]==str(n),name+' '+k)
  for k,v in [('lan',case['lan']),('phase',case['phase']),('demo_km',plan['km']),('apo_km',plan['apo']),('inc',plan['inc']),('epoch_ut_s',plan['epoch']),('seed',plan['seed']),('aero',plan['aero']),('initial_hy_fraction',plan['fill']*.01),('max_torque_Nm',plan['torque']*.001),('capacity_Nms',plan['capacity']*.001),('dipole_limit_Am2',plan['rod'])]:
   need(math.isclose(float(tags[k]),v,rel_tol=1e-12,abs_tol=1e-12),name+' '+k)
  if name=='low':need(audit['rod_contaminated']>0 and audit['mag_usable']>0 and audit['wheel_first_last'][0]>audit['wheel_first_last'][1],name+' unloading')
  if name=='night':need(audit['limits']['solar_W']==[0,0] and audit['limits']['sun_fraction']==[0,0] and audit['limits']['cell_A'][0]>0,name+' eclipse')
  need(audit['save_settings']['Mode']=='SANDBOX',name+' game')
  result['flights'][name]=dict(run=key,rows=audit['rows'],sim_seconds=audit['span_s'],wall_seconds=float(tags['wall_s']),
    sha256=sha(path),rss_m=audit['limits']['h_rss_m'],ellipsoid_m=audit['limits']['h_ell_m'],wheel=audit['wheel_first_last'],
    drag_mean_mN=arc['means_and_limits']['drag_N']*1e3,torque_y_uNm=arc['means_and_limits']['torque_Nm'][1]*1e6,
    energy_W_error=arc['internal']['max_error_W'],screen=arc['short_arc_screen'],
    closure_ratios=[arc['orbit']['peak_over_abs_neutral_work'],arc['orbit']['peak_h_ratio'],arc['attitude']['peak_over_peak_aero_impulse']],
    apparent_ray_residual=audit['checks']['stellar_direction'],raw_svd_residual=audit['checks']['stellar_nearest_orthogonal_raw'],
    discarded_frame_rad=audit['checks']['triad_projection_difference_rad'])
  flight=result['flights'][name];diag=timing['runs'][name]
  need((diag['run'],diag['sha256'],diag['original_screen'])==(key,flight['sha256'],flight['screen']),name+' diagnostic provenance')
  initial=diag['orbital']['full_average']
  need(all(math.isclose(a,b,rel_tol=1e-7,abs_tol=1e-11)for a,b in zip(flight['closure_ratios'],
       [initial['peak_over_abs_neutral_work'],initial['peak_h_ratio'],diag['original_attitude_ratio']])),name+' original metrics')
  center=diag['orbital']['central_half'];spin=diag['neutral_multiplier_checks']['1']['orientation']['end']
  ratios=[center['peak_over_abs_neutral_work'],center['peak_h_ratio'],spin['ratio']]
  ok=all(0<=diag['orbital'][v][k]<.005 for v in ('central_half','radial_average')
      for k in ('peak_h_ratio','peak_over_abs_neutral_work')) and 0<=spin['ratio']<.002
  need(ok and ok==diag['discrete_check'],name+' diagnostic result')
  flight.update(more)
  flight['gnss_time_sensitivity']={k:v for k,v in nav['runs'][name].items()if k not in ('epochs_data','run','sha256')}
  flight.update(timing_screen=ok,supplementary_ratios=ratios,max_receiver_difference_mps=diag['maximum_receiver_velocity_change_mps'])
 lapmeta=load(REPORT/'v13_lap/来源.json');key=lapmeta['key'];lap=load(REPORT/('2U_整轨核验_v13_'+key+'.json'));case=master['lap']
 more=provenance('lap',key,lapmeta);p=RO/'OrbitData'/(key.split('.')[1]+'.csv')
 need(lap['passed'] and lap['run']==key and lap['hashes']['csv']==sha(p) and lap['hashes']['settings']==sha(p.with_suffix('.ini')) and lap['hashes']['metadata']==sha(p.with_suffix('.txt')),'lap capture')
 need(lap['hashes']['verifier']==sha(HERE/'verify_lap13.py') and lap['hashes']['load_checks']==sha(HERE/'verify_loads.py') and lap['hashes']['gravity']==sha(HERE/'longarc/reference.dat'),'lap source')
 need(lap['thresholds']==TOL and all(0<=v<TOL[k] for k,v in lap['ratios'].items()) and lap['angle_deg']>=360 and lap['rows']>245000,'lap balance')
 result['lap']=dict({k:v for k,v in lap.items() if k not in ('checks','cumulative')},**more)
 idx=ROOT/'数据/环境接口';entry=index if preview else load(idx/'标准入口.json');m=idx/entry['manifest'];mm=load(m);run=result['flights']['polar']['run']
 qa=load(idx/entry['evidence']);live=load(idx/entry['live_check'])
 need(mm['schema']==entry['interface'] and qa['run']==live['run']==run==entry['run'] and qa['manifest_sha256']==sha(m)==entry['manifest_sha256'],'interface')
 need(qa['channels']==entry['counts'] and live['contract']['identical_image_hashes']==qa['valid_frames']==29 and qa['all_hashes_match'],'matched observations')
 need(all(sha(m.parent/k)==v for k,v in mm['sha256'].items()),'export content')
 need(live['counts']['gnss']==13 and live['tracking']['absent_acquisitions']==11 and live['tracking']['new_updates_inside']==0 and live['tracking']['ticks_using_propagated_reference']>=2250,'outage')
 need(len(qa['camera_extensions'])==9 and qa['broadcast_pvt_epochs']==8 and len(live['contract']['common_epochs'])>=4,'camera and GNSS')
 result['controller']=dict(tracking=live['tracking'],calls=live['callbacks'],pending=live['pending'],rows=live['counts'],images=qa['valid_frames'],last_deadline_58s=qa['after_filter_58s'])
 meta=load(REPORT/'v13_polar/来源.json')
 need(meta['key']==run,'memory source')
 mem=list(csv.DictReader((REPORT/f"KSP_memory_{meta['pid']}.csv").open(encoding='utf-8-sig')))
 result['memory_MiB']={k:op(int(r[k])for r in mem)for k,op in [('Peak_RAM_MiB',max),('host_total_MiB',max),('host_free_MiB',min),('GPU0_free_MiB',min),('controller_MiB',max)]}
 result['imagery']=load(REPORT/'版本13地表影像核验.json')['tiles']
 return result
def rocket():
 data=REPORT/'v13_rocket'
 logs=load(data/'来源.json')
 need(logs['candidate']==load(CANDIDATE)['sha256'],'rocket input')
 need(all(sha(data/k)==h for k,h in logs['sha256'].items()),'rocket logs')
 extras=load(REPORT/'版本13火箭与画面.json')
 need(len(extras['files'])==1380 and len({x['target'].casefold() for x in extras['files']})==1380,'installed count')
 need(sha(REPORT/'版本13火箭与画面.json')==load(CANDIDATE)['files']['记录/版本13火箭与画面.json'],'release manifest')
 need(all(sha(RO/x['target'])==x['sha256'] for x in extras['files']),'visual and rocket files')
 fixes=extras['fixes']
 need({p.name:sha(p).upper() for p in (RO/'GameData/VLEOKIUSandbox').iterdir()}==fixes['all_files'],'KIU fixes')
 ksp=(data/'KSP.log').read_text(encoding='utf-8-sig',errors='replace')
 need(ksp.count('[VLEOChinese13] zh-cn ')==1 and 'menuSites=0 ' not in ksp,'rocket Chinese display')
 need('Module ModuleEnginesRF threw during OnLoad' not in ksp and 'KCHS.Tianhe.FWC: Fallback' not in ksp and "cannot find texture 'Tianwen1_P'" not in ksp,'engine and chute')
 lines=(data/'session.log').read_text(encoding='utf-8-sig',errors='replace').splitlines()
 row=next(l for l in reversed(lines)if 'Rocket sandbox reached' in l)
 tags=dict(x.split('=',1)for x in row.split()if '=' in x)
 need(tags['mode']=='SANDBOX'and tags['scene']=='SPACECENTER' and 'Rocket sandbox check ended.' in '\n'.join(lines[-40:]),'rocket sandbox')
 for k in ('parts','engines','chutes' if 'chutes'in tags else 'parachutes','fairings','crew'):need(int(tags[k])>0,k)
 save=RO/'saves'/tags['save']/'persistent.sfs';s=save.read_text(encoding='utf-8-sig')
 for k in ('settingsEnabled','mtbfFailures','preLaunchFailures','CareerLogEnabled','IsTrainingEnabled','IsRetirementEnabled'):
  m=re.search(r'(?m)^[ \t]*'+k+r'\s*=\s*(\S+)',s)
  need(m and m[1]=='False','save setting '+k)
 more=lines[next(i for i in range(len(lines)-1,-1,-1) if 'Rocket sandbox reached' in lines[i]):]
 def fields(s):return dict(v.split('=',1) for v in s.split() if '=' in v)
 parts=[fields(x) for x in more if 'KIU pack=' in x]
 examples=fields(next(x for x in more if 'KIU samples=' in x))
 plugins=fields(next(x for x in more if 'Extras assemblies ' in x))
 need(len(parts)==3 and {a['pack']:int(a['selectable']) for a in parts}=={'KCLV':125,'KCHS':58,'KCDE':19} and all(p['selectable']==p['prefabs'] for p in parts),'KIU parts')
 tags.update(checked_files=len(extras['files']),fixes=len(fixes['all_files']))
 need(all(int(examples[k])==v for k,v in dict(samples=27,refs=706,missingRefs=0,hiddenRefs=0,invalidSamples=0).items()),'sample craft references')
 need(all(plugins.get(k)=='1' for k in ('KIU','DeployableAeroSurfaces','TUFX','Firefly','FireflyAPI','TextureReplacer')),'visual assemblies')
 tags.update(KIU=parts,examples=examples,plugins=plugins)
 tags['present']=[]
 for mod in ('RealismOverhaul','RealFuels','ROEngines','RealChute','ROCapsules','ProceduralFairings','FerramAerospaceResearch','RealPlume','Waterfall','SmokeScreen','CanaveralPads','RSS-CanaveralHD','Parallax','EnvironmentalVisualEnhancements','Scatterer','KIU','Firefly','FireflyAPI','TUFX','RSSOrigin','VLEOFlightVisuals','VLEOKIUSandbox'):
  need((RO/'GameData'/mod).is_dir(),mod);tags['present'].append(mod)
 return tags
if __name__=='__main__':
 report=verify(preview='--preview' in sys.argv)
 if '--flight-only' not in sys.argv:
  report['rocket']=rocket()
  if '--preview' not in sys.argv:need(load(REPORT/'版本13环境验收.json')==report,'release summary differs')
 print('Matched baseline',report['physics_sha256'],'flights (rows, original, supplementary)',[(k,v['rows'],v['screen'],v['timing_screen'])for k,v in report['flights'].items()])
 if 'rocket'in report:print(report['rocket'])

