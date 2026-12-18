"""Read-only consistency checks of a nominal 2U engineering record, v6 and later."""
import sys,json,math,re
import numpy as np
from scipy.spatial.transform import Rotation
from observations import Run,ROOT,dump,digest
from station import dataset

def rl_checks(r,spin,midpoint,raw,checkB):
 """Independent RL propagation. Integrate the current moments, not sampled V*i."""
 d,v,c=r.d,r.v,r.cfg
 dt=d['physics_dt_s'][:,None]; mask=d['drive_mask'].astype(int)
 active=d['hold']==1; direct=d['pilot_mode']==3
 kt=c['motor_Kt_Nm_A']; R=c['motor_R_ohm']; L=c['motor_L_H']; slope=c['motor_di_max_Aps']
 lag=c['motor_tau_s']; tau=L/R; limit=float(r.tags['max_torque_Nm'])
 rail=d['motor_rail_V'][:,None]; emf=kt*spin
 thermal=c['motor_max_A']*d['motor_fraction'][:,None]; cap=np.minimum(thermal,limit/kt)
 live=active[:,None]&(cap>0)&(rail>0)&(abs(emf)<=rail)
 volt=v('motor_request_*_V'); applied=v('motor_applied_*_V')
 assert np.all(volt[~direct]==0) and np.all(abs(volt)<=100) and np.all(v('request_*_Nm')[direct]==0)
 raw[direct]=kt*(np.clip(volt,-rail,rail)-emf)[direct]/R
 lo=np.maximum(-cap,(-rail-emf)/R); hi=np.minimum(cap,(rail-emf)/R)
 goal=np.where(live,np.clip(raw/kt,lo,hi),0)
 checkB('bounded_target_Nm',v('set_*_Nm')-kt*goal,2.e-12)
 saturated=np.where(direct[:,None],abs(volt)>rail,(raw>kt*(rail-emf)/R)|(raw<kt*(-rail-emf)/R))
 saturated|=(abs(emf)>rail)|(rail<=0)
 for bit,test in [(2,abs(raw)>limit),(4,abs(raw)>kt*thermal),(8,saturated)]:
  assert np.array_equal((mask[active]&bit)!=0,test[active].any(axis=1)),('drive bit',bit)
 mean=v('servo_*_Nm'); motor=v('motor_*_Nm')
 changed=(abs(motor-mean)>1.e-16)|((motor==0)&(mean!=0))
 assert np.array_equal((mask[active]&256)!=0,changed[active].any(axis=1))
 scale=np.divide(motor,mean,out=np.ones_like(mean),where=changed)
 assert scale.min()>=0 and scale.max()<=1
 start=v('motor_start_*_A'); end=v('motor_end_*_A')
 # Allow a precharged winding to decay at the new rail without prematurely
 # forcing it into the steady-state current range. Protection precedes drive.
 initial=np.divide(start,scale,out=np.zeros_like(start),where=scale>0)
 initial[1:]=np.clip(end[:-1],np.maximum(-cap,(-rail-emf-L*slope)/R)[1:],
                      np.minimum(cap,(rail-emf+L*slope)/R)[1:])
 initial[~live]=0
 checkB('winding_start_A',start-scale*initial,1.e-10)
 # The first record may be mid-command. Infer just that setpoint from its
 # average drive voltage. The command pole thereafter propagates independently.
 decay=np.exp(-dt/lag)
 command=np.zeros_like(goal)
 a0=np.divide(applied[0]-emf[0],scale[0]*R,out=np.zeros(3),where=scale[0]>0)
 command[0]=goal[0]+(a0-goal[0])*dt[0]/(lag*(1-decay[0]))
 for i in range(r.n-1):
  next_goal=goal[i]+(command[i]-goal[i])*decay[i]
  command[i+1]=np.clip(np.where(direct[i]|changed[i]|~live[i],end[i],next_goal),lo[i+1],hi[i+1])
 # Group equal time grids. Each interval has an optional slew ramp, an
 # exponential transient and a possible constant-current tail. Integrate the
 # latter two by mean plus variance (independent of the drive's raw moments).
 n=np.where(direct,1,np.maximum(1,np.ceil(dt[:,0]/.00025-1.e-5))).astype(int)
 predicted=np.zeros_like(goal); sq=predicted.copy(); peak=predicted.copy(); last=predicted.copy()
 slew_limited=np.zeros_like(live)
 for count in np.unique(n):
  ix,ax=np.where(live&(n[:,None]==count))
  if not len(ix):continue
  j=(ix,ax); h=dt[ix,0]/count; bound=cap[ix,0]; cur=initial[j]
  b=goal[j]; a=command[j]-b; x=h/lag
  for k in range(count):
   ss=b+a*np.exp(-k*x)*(-np.expm1(-x)/x)
   ss=np.where(direct[ix],(np.clip(volt[j],-rail[ix,0],rail[ix,0])-emf[j])/R,ss)
   sign=np.sign(ss-cur)
   tr=np.clip(np.minimum(abs(ss-cur)/slope-tau,(bound-sign*cur)/slope),0,h)
   slew_limited[j]|=tr>0
   u=cur+sign*slope*tr
   hit=abs(ss)>bound
   t=h-tr
   t[hit]=np.minimum(t[hit],tau*np.log1p(np.maximum(0,bound[hit]-sign[hit]*u[hit])/(abs(ss[hit])-bound[hit])))
   e=-np.expm1(-t/tau)
   f=np.divide(tau*e,t,out=np.ones_like(t),where=t>0)
   m=u+(ss-u)*(1-f); variance=np.maximum(0,f*(1-e*.5-f))*(ss-u)**2
   tail=h-tr-t; final=np.where(tail>0,sign*bound,u+(ss-u)*e)
   predicted[j]+=tr*(cur+u)*.5+t*m+tail*final
   sq[j]+=tr*((cur+u)**2/4+(cur-u)**2/12)+t*(m*m+variance)+tail*final**2
   peak[j]=np.maximum(peak[j],np.where(tr>0,slope,np.where(t>0,abs(ss-u)/tau,0)))
   cur=final
  last[j]=cur
 # A completely blocked first sample has no observable pre-stop waveform.
 known=np.ones_like(live);known[0]=scale[0]>0
 checkB('servo_mean_Nm',(mean-kt*predicted/dt)[known],1.e-12)
 checkB('winding_end_A',end-last*scale,1.e-9)
 checkB('motor_rms_A',v('motor_rms_*_A')-scale*np.sqrt(sq/dt),1.e-9)
 checkB('winding_slope_Aps',v('motor_di_*_Aps')-scale*peak,1.e-7)
 checkB('winding_voltage_V',applied-np.where(live,emf+R*motor/kt+L*(end-start)/dt,0),1.e-9)
 assert np.max(abs(applied)-rail)<1.e-9 and np.max(abs(end)-cap)<1.e-10
 assert np.max(peak)<=slope+1.e-7
 limited=slew_limited.any(axis=1)
 assert np.array_equal(((mask&512)!=0)[active],limited[active])
 # Bridge power via the integrated energy law; one non-regenerative drive per axis.
 J=.5*L*end**2; J0=.5*L*start**2; dump=d['motor_dump_W']
 assert dump.min()>=0
 checkB('motor_inductive_J',J.sum(axis=1)-d['motor_inductive_J'],1.e-12)
 checkB('motor_dump_W',dump[1:]-(J[:-1]-J0[1:]).sum(axis=1)/dt[1:,0],1.e-10)
 assert np.all((dump<=1.e-14)|((mask&1024)!=0))
 checkB('motor_inductive_W',d['motor_inductive_W']+dump-((J-J0)/dt).sum(axis=1),1.e-10)
 copper=R*v('motor_rms_*_A')**2
 terminal=copper+spin*motor+(J-J0)/dt; adjust=(midpoint-spin)*motor
 for name,value in [('copper',copper),('terminal',terminal),('mid_adjust',adjust),('brake',np.maximum(0,-terminal-adjust))]:
  key='motor_'+name+'_W'
  checkB(key,d[key]-value.sum(axis=1),1.e-10)
 return 3*c['motor_idle_W']+np.maximum(0,terminal+adjust).sum(axis=1)/c['motor_efficiency']

def drive_checks(r,M,spin,checkB):
 """Reconstruct the bounded rotor drive from archived settings and telemetry."""
 d=r.d; v=r.v; cfg=r.cfg
 dt=d['physics_dt_s']; active=d['hold']==1
 ideal=r.tags['reference']=='True'
 request=v('request_*_Nm'); goal=v('set_*_Nm'); mean=v('servo_*_Nm')
 motor=v('motor_*_Nm'); current=v('motor_*_A'); rms=v('motor_rms_*_A')
 on=active[:,None]; mask=d['drive_mask'].astype(int)
 rl=not ideal and cfg.get('motor_electrical')==1
 if 'motor_rl' in d:
  assert np.all(d['motor_rl']==int(rl))
  if not rl:
   keys=list(d)
   assert not any(d[k].any() for k in keys[keys.index('motor_rl'):keys.index('motor_copper_W')+1])
 assert np.array_equal(mask,d['drive_mask']) and np.all((mask>=0)&(mask<(2048 if rl else 512)))
 assert np.array_equal((mask&128)==0,active)
 assert np.all(active==((d['bus_power']==1)&(r.tags['drift']=='False')&((d['eps_mask'].astype(int)&2)==0)))
 # The recorder can start mid-command. Internal requests are issued on the
 # magnetometer sample grid and held until the next delayed request arrives.
 age=d['cmd_age_s']; frame=d['pilot_frame']; mode=d['pilot_mode']
 delay=0 if ideal else math.ceil(cfg['command_delay_s']/float(dt[0])-1.e-5)
 ticks=np.rint(age/dt).astype(int)
 valid=age>=0
 assert np.all((age==-1)|valid) and np.all(ticks[valid]>=delay)
 assert np.all(np.isin(mode,[0,1,2,3] if rl else [0,1,2])) and np.all(frame==np.floor(frame))
 assert np.all(request[~valid]==0) and np.all(frame[~valid]==-1)
 checkB('command_grid_s',np.where(valid,age-ticks*dt,0),1.e-9)
 if r.tags['pilot']=='False':
  assert np.all(frame==-1) and np.all(mode==0)
  phase=np.flatnonzero(d['tam_sample'])[0]
  expected=delay+(np.arange(r.n)-phase-delay)%5
  assert np.all(valid[delay:]) and np.all(ticks[valid]==expected[valid])
 else:
  # Poll follows rows 0,5,10,... . Even a zero configured delay cannot
  # change the row that generated the observation.
  row=np.arange(r.n)
  expected=np.maximum(-1,5*((row-max(1,delay))//5))
  assert np.array_equal(frame,expected) and np.array_equal(valid,expected>=0)
  assert np.array_equal(ticks[valid],(row-expected)[valid])
 same=valid[1:]&valid[:-1]&(np.diff(ticks)==1)
 if same.any():
  checkB('held_request_Nm',np.diff(request,axis=0)[same],1.e-15)
  if rl:checkB('held_voltage_V',np.diff(v('motor_request_*_V'),axis=0)[same],1.e-15)
  assert np.all(np.diff(frame)[same]==0) and np.all(np.diff(mode)[same]==0)
 # Begin() uses the last solved terminal voltage and pre-step core temperature.
 # A pre-record voltage cannot be inferred for the first sample.
 rail=d['motor_rail_V']; fraction=d['motor_fraction']
 assert np.min(rail)>=0 and np.all((fraction>=0)&(fraction<=1))
 checkB('motor_rail_V',rail[1:]-cfg['motor_bus_fraction']*d['cell_V'][:-1],1.e-10)
 soft=cfg['motor_soft_K']; stop=cfg['motor_stop_K']
 assert stop>soft
 frac=np.clip((stop-d['T_core_K'][:-1])/(stop-soft),0,1)
 checkB('motor_temperature_fraction',fraction[1:]-frac,2.e-10)
 assert np.array_equal((mask&64)!=0,fraction<1)
 kt=cfg['motor_Kt_Nm_A']; resistance=cfg['motor_R_ohm']; limit=float(r.tags['max_torque_Nm'])
 checkB('motor_current_A',current-motor/kt,1.e-10)
 assert np.min(rms-np.abs(current))>=-1.e-10
 raw=-np.linalg.solve(M,request.T).T
 changed=abs(mean-motor)>1.e-12
 if not rl:assert np.array_equal((mask&256)!=0,changed.any(axis=1))
 if ideal:
  checkB('ideal_target_Nm',goal-np.where(on,raw,0),1.e-12)
  checkB('ideal_response_Nm',mean-goal,1.e-12)
  predicted=np.abs(current)
 else:
  if cfg['wheel_friction']==1:
   raw+=.9*(cfg['viscous_Nms']*spin+1.e-6*cfg['coulomb_uNm']*np.tanh(spin/cfg['stribeck_rad_s']))
  dead=abs(raw)<1.e-6*cfg['motor_deadband_uNm']
  raw[dead]=0
  quantum=cfg['motor_step_uNm']*1.e-6
  if quantum>0:raw=quantum*np.sign(raw)*np.floor(abs(raw)/quantum+.5)
 if not ideal and not rl:
  # Back EMF limits the accelerating current. Braking is non-regenerative.
  cap=cfg['motor_max_A']*fraction[:,None]; emf=kt*spin
  upper=np.maximum(0,(rail[:,None]-emf)/resistance)
  lower=np.minimum(0,(-rail[:,None]-emf)/resistance)
  bound=np.minimum(limit,kt*cap)
  lo=np.maximum(kt*lower,-bound); hi=np.minimum(kt*upper,bound)
  for bit,test in [(2,abs(raw)>limit),(4,abs(raw)>kt*cap),(8,(raw>kt*upper)|(raw<kt*lower))]:
   assert np.array_equal(((mask&bit)!=0)[active],test.any(axis=1)[active]),('drive bit',bit)
  checkB('bounded_target_Nm',goal-np.where(on,np.clip(raw,lo,hi),0),2.e-12)
  assert np.all(mean>=lo-1.e-12) and np.all(mean<=hi+1.e-12)
  assert np.all(rms<=cap+1.e-9) and np.all(current<=upper+1.e-9) and np.all(current>=lower-1.e-9)
  # Recover the previous end state from its interval mean. A clipped motor
  # resets the integrator, and an unpowered interval starts the next at zero.
  x=dt[:,None]/cfg['motor_tau_s']; f=-np.expm1(-x)/x
  end=np.where(changed,motor,goal+(mean-goal)*np.exp(-x)/f)
  start=np.clip(end[:-1],lo[1:],hi[1:])
  checkB('servo_mean_Nm',mean[1:]-np.where(on[1:],goal[1:]+(start-goal[1:])*f[1:],0),1.e-12)
  # Exponential variance expressed through the measured mean and coth(x/2).
  variance=(mean-goal)**2*(.5*x/np.tanh(.5*x)-1)
  predicted=np.sqrt(current**2+np.where(changed,0,variance/kt**2))
 if not rl:checkB('motor_rms_A',rms-predicted,1.e-9)
 # Independent application of the 42 net-torque and momentum limits.
 capH=float(r.tags['capacity_Nms'])
 h_pre=spin*(30*capH/(cfg['rpm_at_capacity']*np.pi))
 total=np.clip(np.clip(mean,-limit,limit)+v('fric_*_Nm'),-limit,limit)
 checkB('momentum_limiter_Nms',v('h*_Nms')-np.clip(h_pre+total*dt[:,None],-capH,capH),2.e-13)
 if rl:
  delivered=-v('axis_*_Nm')-v('fric_*_Nm')
  checkB('post_limiter_Nm',motor-np.clip(delivered,np.minimum(mean,0),np.maximum(mean,0)),1.e-12)
 midpoint=.5*(spin+v('h*_Nms')*(cfg['rpm_at_capacity']*np.pi/(30*capH)))
 if rl:draw=rl_checks(r,spin,midpoint,raw,checkB)
 else:draw=(cfg['motor_idle_W']+(resistance*rms**2+np.maximum(0,motor*midpoint))/cfg['motor_efficiency']).sum(axis=1)
 checkB('wheel_power_W',d['wheel_power_W']-np.where(active,draw,0),1.e-9)
 return dict(delay_steps=delay,commands=int(np.count_nonzero(valid)-same.sum()),
     max_abs_A=float(abs(current).max()),max_rms_A=float(rms.max()),
     mask_rows={str(1<<i):int(np.count_nonzero(mask&(1<<i))) for i in range(11 if rl else 9)})

def coupled12(r,M,triad,pre_h,faces,checkB):
 """End-of-step diagnostics, their input states and discrete balances."""
 from earthref import reference
 d,v,c=r.d,r.v,r.cfg
 ideal=r.tags['reference']=='True'
 dt=d['physics_dt_s']
 for key,bits in [('limits',4),('eps_mask',3),('star_mask',7),('tam_mask',6)]:
  assert np.all((d[key]==np.floor(d[key]))&(d[key]>=0)&(d[key]<(1<<bits))),key
 T,w,values=reference(d['ut_s'])
 checkB('ITRF_rotation',np.stack([d[f'ie_{i}{j}'] for i in range(3) for j in range(3)],axis=-1).reshape(T.shape)-T,2.e-13)
 checkB('earth_rate_radps',v('earth_w*_radps')-w,1.e-16)
 for k,val in zip(('xp_arcsec','yp_arcsec','ut1_s','dx_mas','dy_mas'),values.T):
  checkB('eop_'+k,d['eop_'+k]-val,1.e-12)
 checkB('gravity_sum_mps2',sum(v('grav_'+k+'_*_mps2') for k in ('static','solid','ocean','pn'))-v('grav_add_*_mps2'),1.e-15)
 surface=v('v*i_mps')-np.cross(w,r.pos)
 checkB('surface_E_mps',r.ec.apply(surface)-v('v*e_mps'),1.e-7)
 # Project with the logged raw Unity triad, without orthogonalization.
 lat,lon=np.deg2rad(d['lat_geod_deg']),np.deg2rad(d['lon_deg'])
 east=np.stack((-np.sin(lon),np.cos(lon),lon*0),axis=-1)
 up=np.stack((np.cos(lon)*np.cos(lat),np.sin(lon)*np.cos(lat),np.sin(lat)),axis=-1)
 wind=np.cross(up,east)*d['wind_n_mps'][:,None]+east*d['wind_e_mps'][:,None]+up*d['wind_up_mps'][:,None]
 def body(x):return np.einsum('nij,ni->nj',triad,x)
 checkB('relative_wind_B_mps',body(surface-r.ec.inv().apply(wind))-v('vs_*_mps'),1.e-7)
 checkB('air_speed_mps',np.linalg.norm(v('vs_*_mps'),axis=1)-d['rel_speed_mps'],1.e-9)
 if ideal or not c['thermosphere_waves']:
  assert np.all(d['wave_rho_factor']==1) and not any(d['wave_'+k+'_mps'].any() for k in ('n','e','up'))
 if ideal or not c['vertical_wind_sigma_mps']:
  checkB('wind_up_mps',d['wind_up_mps']-d['wave_up_mps']-(0 if ideal else c['vertical_wind_bias_mps']),1.e-10)
 detail=0 if ideal or r.tags['aero']!='2' else int(c['aero_geometry']+2*c['aero_surface_response'])
 assert np.all(d['aero_detail_mask']==detail)
 if detail&1:assert np.all((d['geom_facets']>6)&(d['geom_shadow_m2']>=0)&(d['geom_wetted_m2']>0))
 # Permanent moment, motor/EPS loops and eddy currents all act on external B.
 enabled=not ideal and c['magnetic_interference']
 wheel=(v('motor_*_A')@M.T)*c['wheel_loop_m2']
 eps=d['cell_A'][:,None]*c['battery_loop_B_m2']+((d['eps_base_W']+d['adcs_W'])/d['cell_V'])[:,None]*c['load_loop_B_m2']
 checkB('wheel_moment_Am2',v('wheel_loop_*_Am2')-(wheel if enabled else 0),1.e-12)
 checkB('eps_moment_Am2',v('eps_loop_*_Am2')-(eps if enabled else 0),1.e-12)
 total=sum(v(k+'_*_Am2') for k in ('wheel_loop','eps_loop','eddy'))+(0 if ideal else np.array(c['remanence_Am2']))
 checkB('disturbance_Am2',v('disturbance_*_Am2')-total,1.e-12)
 dotB=np.diff(v('geomag_*_T'),axis=0)/dt[1:,None]
 checkB('eddy_input_W',d['eddy_input_W'][1:]+(dotB*v('eddy_*_Am2')[1:]).sum(axis=1),1.e-16)
 checkB('eddy_balance_W',d['eddy_input_W'][1:]-d['eddy_heat_W'][1:]-np.diff(d['eddy_stored_J'])/dt[1:],1.e-16)
 assert np.all(d['eddy_heat_W']>=0) and np.all(d['body_flex_heat_W']>=0)
 if c['thermal'] and not ideal:
  inertia=float(r.tags['capacity_Nms'])*30/(math.pi*c['rpm_at_capacity'])
  rotor=((v('h*_Nms')-pre_h)*(v('h*_Nms')+pre_h)).sum(axis=1)/(2*inertia*dt)
  plasma=.5*np.linalg.norm(v('ion_*_N'),axis=1)*np.linalg.norm(body(surface),axis=1)
  equipment=d['eps_base_W']+d['eps_loss_W']+np.maximum(0,d['wheel_power_W']-rotor-d['motor_inductive_W'])
  equipment+=d['rod_heat_W']+plasma+d['eddy_heat_W']+d['body_flex_heat_W']
  walls=np.stack([d['T_'+k+'_K'] for k in faces],axis=1)
  contact=(d['T_core_K'][:-1,None]-walls[:-1])@c['face_contact_W_K']
  checkB('equipment_core_W',equipment[1:]-contact-d['core_rate_Kps'][1:]*c['core_capacity_J_K'],1.e-8)
  change=(np.diff(walls,axis=0)@c['face_capacity_J_K']+np.diff(d['T_core_K'])*c['core_capacity_J_K'])/dt[1:]
  heat=equipment+d['solar_abs_W']+d['earth_abs_W']+d['aero_heat_W']-d['solar_W']-d['radiated_W']
  checkB('thermal_sum_W',change-heat[1:],1.e-5)
 # End-of-step torsional momentum contributes to the next inertial state.
 h=v('body_flex_h_*_Nms'); mean=v('body_flex_mean_h_*_Nms'); torque=v('body_flex_tau_*_Nm')
 q=d['body_flex_q_rad']; rate=d['body_flex_rate_radps']
 if c['body_flex'] and not ideal:
  axis=np.array(c['body_flex_axis_B']); axis=axis/np.linalg.norm(axis)
  mu=c['body_flex_J_kg_m2']; wn=2*math.pi*c['body_flex_Hz']
  checkB('flex_h_Nms',h-mu*rate[:,None]*axis,1.e-16)
  checkB('flex_mean_h_Nms',mean[1:]-mu*axis*(np.diff(q)/dt[1:])[:,None],1.e-16)
  checkB('flex_energy_J',d['body_flex_energy_J']-.5*mu*(rate**2+(wn*q)**2),1.e-16)
 else:assert not np.any(np.column_stack((h,mean,torque,q,rate,d['body_flex_energy_J'],d['body_flex_heat_W'])))
 prior=h+dt[:,None]*(torque+np.cross(r.omega,mean))
 checkB('flex_reaction_Nms',prior[1:]-h[:-1],1.e-16)
 return prior

def check(key):
 r=Run(key,False);v=r.v;d=r.d;cfg=r.cfg
 if 'tam_sample' not in d:raise ValueError('请选择 v6 及以后的记录')
 version=int(re.search(r'VLEOOrbitLab (\d+)',r.tags['source'])[1])
 assert (version>=10)==('drive_mask' in d)
 if version>=10:
  assert r.tags['ro']=='True' and r.key.startswith('KSP-RO.')
  assert 'control' in r.tags['objectives'].split(',')
 assert r.tags.get('fault_injection')=='False'
 save=ROOT/r.key.split('.')[0]/'saves'/r.tags['save']/'persistent.sfs'
 nominal={}
 fields=['settingsEnabled','mtbfFailures','criticalChance','safeModeChance','preLaunchFailures','dynPressurePenalties','stormFrequency','stressBreakdowns']
 if r.tags['ro']=='True':
  txt=save.read_text(encoding='utf8')
  if version>=10:
   fields+='CareerLogEnabled IsTrainingEnabled IsMissionTrainingEnabled IsRetirementEnabled IsCrewRnREnabled MakeAlarmRetirement MakeAlarmProgramComplete NoActiveContractWarning ShowToolingReminders'.split()
   for k in ['Mode','NeverShowUntrainedReminders','NeverShowHSFProgramReminders','disableCareerStrategyLayer']:
    m=re.search(r'(?m)^[ \t]*'+k+r'\s*=\s*(\S+)',txt)
    assert m is not None and m[1]==('SANDBOX' if k=='Mode' else 'True'),k
    nominal[k]=m[1]
  for k in fields:
   m=re.search(r'(?m)^[ \t]*'+k+r'\s*=\s*(\S+)',txt)
   assert m is not None and m[1] in ('False','0','0.0'),k
   nominal[k]=m[1]
 assert np.max(np.abs(d['mass_kg']-3.2))<1.e-5
 factor=d['wave_rho_factor'] if version>=12 else 1.
 if version>=13 and r.tags['reference']!='True':factor=factor*cfg['density_multiplier']
 assert np.all(np.asarray(factor)>0) and np.max(np.abs(d['rho_multiplier']-factor))<1.e-10
 assert np.max(np.abs(d['rho_kgm3']/d['rho_base_kgm3']-d['rho_multiplier']))<1.e-10
 assert np.all(d['bus_power']==1) and np.all(d['field_ok']==1)
 assert np.max(np.abs(d['step_s'][1:]-.02))<3e-6
 assert np.all(d['iri_ok']==1) and np.all(d['ne_m3']>0)
 assert np.min(d['T_core_K'])>0 and np.min(d['ec'])>=0
 assert np.all(d['ec']<=d['ec_cap']+.00001)
 if 'objectives' in r.tags:
  assert not any(k.startswith(('comm_','ao_','aeap_','e05','p10','space_live','neutral_NO','hot_O')) for k in d)
  assert r.tags['objectives'].startswith('attitude,orbit,earth_observation')
 assert np.all(d['af_valid']==1)
 assert np.max(abs(d['heat_residual_W']))<1.e-5
 def err(x):return float(np.max(np.abs(x)))
 def norm(x):return np.linalg.norm(x,axis=1)
 def checkB(name,combo,tol):
  z=err(combo)
  assert z<tol,(name,z,tol)
  errors[name]=z
 errors={}
 if version>=11:
  from physics_spec import header
  names=header()
  assert list(d)==(names if version>=12 else names[:names.index('aberr_z_rad')+1])
  raw=np.stack([v('b'+a+'_i_*') for a in 'xyz'],-1)
  # Compare the observer velocity and rotation against a catalogue ray
  # extrapolated from the independent Horizons table, in the declared I axes.
  if cfg['star_aberration']:
   ephem=np.loadtxt(ROOT/'数据/天体星历/sun_moon.csv',delimiter=',',skiprows=1)
   annual=np.column_stack([np.interp(d['ut_s']-2314872000.,ephem[:,0],-ephem[:,j]) for j in [4,5,6]])
   vel=Rotation.from_euler('z',-99.950408751145,degrees=True).apply(annual)+v('v*i_mps')
   checkB('stellar_velocity_mps',v('star_beta_i*')*299792458.-vel,2.e-6)
   n=Rotation.from_rotvec(np.array(cfg['star_mount_urad'])*1.e-6).apply(cfg['star_axis_B'])
   n=n/np.linalg.norm(n)
   if version>=12:n=Rotation.from_rotvec(v('star_bend_*_rad')+v('star_flex_*_rad')).apply(n)
   true_ray=Rotation.from_rotvec(v('aberr_*_rad')).apply(n)
   # Raw Unity triads have single precision roundoff. Att.From uses the trace
   # (else largest diagonal) quaternion. SciPy's nearest orthogonal matrix
   # differs slightly. Preserve the original comparison and propagate this
   # measured frame difference separately, without relaxing the law's limit.
   trace=raw.trace(axis1=1,axis2=2)
   M=raw+raw.transpose(0,2,1)+(1-trace)[:,None,None]*np.eye(3)
   z=raw[:,[2,0,1],[1,2,0]]-raw[:,[1,2,0],[2,0,1]]
   K=np.zeros((len(trace),4,4));K[:,:3,:3]=M;K[:,3,3]=trace+1
   K[:,:3,3]=K[:,3,:3]=z
   idx=np.where(trace>0,3,np.argmax(M.diagonal(axis1=1,axis2=2),axis=1))
   att=Rotation.from_quat(K[np.arange(len(trace)),idx])
   def apparent_error(rot):
    b=rot.inv().apply(vel/299792458.)
    g=1./np.sqrt(1.-norm(b)[:,None]**2)
    k=-true_ray
    ray=k+((g-1.)*np.sum(k*b,axis=1)[:,None]/norm(b)[:,None]**2-g)*b
    return ray/norm(ray)[:,None]+n
   nearest,actual=apparent_error(r.R),apparent_error(att)
   errors['stellar_nearest_orthogonal_raw']=err(nearest)
   errors['stellar_original_limit']=1.e-11
   errors['stellar_nearest_within_original_limit']=err(nearest)<1.e-11
   angle=(r.R.inv()*att).magnitude()
   checkB('triad_projection_difference_rad',angle,1.e-6)
   checkB('stellar_direction',actual,1.e-11)
   # A delta-rotation moves beta by at most |beta|*angle. For |beta|<1.5e-4
   # the Lorentz transform's factor is bounded by 1.001.
   checkB('stellar_excess_over_projection_bound',np.maximum(0,norm(nearest-actual)-1.001*angle*norm(vel)/299792458.),1.e-14)
  else:assert np.all(v('star_beta_i*')==0) and np.all(v('aberr_*_rad')==0)
 faces='px py pz mx my mz'.split()
 if 'msis21' in d:
  assert np.all(d['msis21']==int(r.tags['neutral_model']=='NRLMSIS-2.1'))
  assert np.all(d['T_K']>0)
  if r.tags['neutral_model']=='NRLMSIS-2.1':
   assert np.all(d['Texo_K']>0)
  else:
   assert np.all(d['Texo_K']==-1)
  assert r.tags['testflight']==('disabled' if r.tags['ro']=='True' else 'absent')
  if r.tags['gas_energy']=='True':
   area=[.01,.02,.02]*2
   checkB('sum_face_heat_W',sum(d['gas_'+k+'_Wm2']*a for k,a in zip(faces,area))-d['aero_heat_W'],1.e-10)
 if 'cell_V' in d:
  dt=d['physics_dt_s'][1:]
  amp=d['cell_A']
  assert np.all(d['cell_V']>=cfg['battery_min_V']-1.e-7)
  assert np.all(d['cell_V']<=cfg['battery_max_V']+1.e-7)
  assert np.min(amp)>=-cfg['battery_charge_A']-1.e-7 and np.max(amp)<=cfg['battery_discharge_A']+1.e-7
  assert np.min(d['cell_heat_W'])>=-1.e-9
  added=np.zeros(r.n)
  if version>=11:
   for name in ('camera','star','gnss'):
    p=name+'_extra_W'
    frac=np.clip(50*cfg[name+'_busy_s']-np.arange(r.n)%round(50*cfg[name+'_period_s']),0,1)
    checkB('duty_'+p,d[p]-cfg[p]*frac,1.e-10);added+=d[p]
  checkB('base_load_W',d['eps_base_W']-np.maximum(cfg['electronics_W'],d['eps_native_W'])-added,1.e-8)
  checkB('battery_IV_W',d['cell_V']*amp-d['cell_W'],1.e-10)
  checkB('chemical_IV_W',d['cell_oc_V']*amp-d['cell_chemical_W'],1.e-10)
  checkB('cell_heat_W',d['cell_chemical_W']-d['cell_W']-d['cell_heat_W']-d['cell_rc_W'],1.e-10)
  checkB('polarization_rate_W',np.diff(d['cell_rc_J'])/dt-d['cell_rc_W'][1:],1.e-9)
  checkB('chemical_energy_W',np.diff(d['ec'])*1000/dt+d['cell_chemical_W'][1:],1.e-5)
  budget=(d['solar_W']-d['eps_base_W']-d['adcs_W']-d['eps_loss_W'])[1:]
  checkB('battery_budget_W',budget-(1000*np.diff(d['ec'])+np.diff(d['cell_rc_J']))/dt,1.e-5)
  checkB('eps_step_W',d['eps_error_W'],1e-8)
  assert np.all(d['unmet_W']<1.e-8)
 elif r.tags['ro']=='True' and r.tags['reference']=='False':
  # 1 EC = 1 kJ. Exclude full and empty battery endpoints, where power may be clipped.
  ok=(d['ec']>1.e-6)&(d['ec']<d['ec_cap']-1.e-6)
  ok=ok[1:]&ok[:-1]
  if ok.any():
   budget=(d['solar_W']-d['adcs_W'])[1:]-np.diff(d['ec'])*1000/d['physics_dt_s'][1:]
   checkB('battery_budget_W',budget[ok]-cfg['electronics_W'],1.e-5)
 checkB('sum_faces_N',sum(v('af_'+k+'_f*_N') for k in faces)-v('fa_*_N'),3e-16)
 checkB('sum_faces_Nm',sum(v('af_'+k+'_t*_Nm') for k in faces)-v('aero_*_Nm'),2e-17)
 checkB('force_B_to_I_N',r.R.apply(v('fa_*_N')+v('photon_*_N')+v('ion_*_N')+v('lorentz_*_N'))-v('f*_i_N'),1.e-8)
 terms=['aero','srp','gg','mag','residual','plasma','wheel','gyro']
 if version>=12:terms.append('body_flex_tau')
 checkB('net_B_Nm',sum(v(k+'_*_Nm')for k in terms)-v('net_*_Nm'),1.e-15)
 checkB('m_cross_B_Nm',np.cross(v('dipole_*_Am2'),v('geomag_*_T'))-v('mag_*_Nm'),1.e-15)
 dipole=v('disturbance_*_Am2') if version>=12 else np.zeros(3) if r.tags['reference']=='True' else cfg['remanence_Am2']
 checkB('residual_dipole_Nm',np.cross(dipole,v('geomag_*_T'))-v('residual_*_Nm'),1.e-15)
 checkB('power_dot_N',np.sum(v('fa_*_N')*v('vs_*_mps'),axis=1)/d['rel_speed_mps']+d['drag_N'],1.e-15)
 # Archived v6–9 records used B-aligned wheels and principal axes.
 M=np.eye(3); Q=np.eye(3); axis=v('wheel_*_Nm'); drive=None
 moments=v('i*_kgm2')
 if version>=10:
  axis=v('axis_*_Nm')
  M=np.column_stack([cfg['wheel_'+k+'_axis_B'] for k in 'xyz'])
  lengths=np.linalg.norm(M,axis=0)
  assert np.max(abs(lengths-1))<=.02
  M=M/lengths
  assert np.linalg.det(M)>=.5
  Q=Rotation.from_rotvec(1.e-6*np.array(cfg['principal_to_B_urad'])).as_matrix()
  j=np.array(cfg['principal_kg_m2'])
  assert min(j)>0 and 2*max(j)<sum(j)
  checkB('principal_kgm2',moments-j,1.e-8)
  checkB('center_mass_m',v('com_*_m')-cfg['center_mass_B_m'],1.e-8)
  checkB('wheel_axes_to_B_Nm',axis@M.T-v('wheel_*_Nm'),1.e-14)
 capH=float(r.tags['capacity_Nms'])
 checkB('wheel_H_step_Nms',np.diff(v('h*_Nms'),axis=0)+axis[1:]*d['physics_dt_s'][1:,None],2.e-14)
 checkB('wheel_peak_ratio',d['wheel_peak_ratio']-np.max(np.abs(v('h*_Nms')),axis=1)/capH,1.e-12)
 reaction=v('stop_*_Nm') if version>=11 else 0
 checkB('motor_bearing_Nm',axis+v('motor_*_Nm')+v('fric_*_Nm')+reaction,1.e-12)
 if version>=11:assert np.array_equal(np.max(abs(reaction),axis=1)>1.e-14,(d['limits'].astype(int)&8)!=0)
 checkB('adcs_power_W',d['adcs_W']-d['mtq_W']-d['wheel_power_W'],1.e-10)
 R=r.R
 # Independent state-response check. Body rate and R are at the start of the
 # physics step; wheel momentum is at the end. Undo this step's rotor impulse.
 step=d['physics_dt_s'][:,None]
 pre_h=v('h*_Nms')+axis*step
 spin=v('spin_*_radps')
 checkB('wheel_spin_rad_s',spin-pre_h*(cfg['rpm_at_capacity']*math.pi/(30*capH)),1.e-8)
 if version>=10:drive=drive_checks(r,M,spin,checkB)
 body_h=pre_h@M.T
 checkB('wheel_gyro_Nm',v('gyro_*_Nm')+np.cross(r.omega,body_h),1.e-14)
 # J_B = Q diag(J) Q^T. Unity logs the principal moments in single precision.
 def inertia(a):return ((a@Q)*moments)@Q.T
 radius=norm(r.pos)
 radial=R.inv().apply(r.pos/radius[:,None])
 gg=(3*d['mu_m3s2']/radius**3)[:,None]*np.cross(radial,inertia(radial))
 if version>=12:
  n=np.einsum('nij,ni->nj',raw,r.pos/radius[:,None])
  gg=(3*398600441500000./radius**3)[:,None]*np.cross(n,((n@Q)*j)@Q.T)+v('gg_extra_*_Nm')
  body_h=body_h+coupled12(r,M,raw,pre_h,faces,checkB)
 checkB('gravity_gradient_Nm',v('gg_*_Nm')-gg,3.e-13)
 H=R.apply(inertia(r.omega)+body_h)
 ext=R.apply(sum(v(k+'_*_Nm')for k in ('aero','srp','gg','mag','residual','plasma')))
 impulse=np.cumsum((step*ext)[:-1],axis=0)
 angular_error=float(max(norm(H[1:]-H[0]-impulse)))
 angular_scale=float(max(norm(impulse)))
 errors.update(inertial_H_residual_Nms=angular_error,external_impulse_peak_Nms=angular_scale)
 # Regression bound for these short game builds, not a physical accuracy estimate.
 assert angular_error<1.e-7+.001*angular_scale,(angular_error,angular_scale)
 checkB('ECEF_position_m',r.ec.apply(r.pos)-r.rxe,1.e-5)
 earth=v('earth_w*_radps') if version>=12 else [0,0,2*math.pi/d['rotation_s'][0]]
 checkB('body_relative_spin_rad_s',r.omega-R.inv().apply(earth)-v('af_w*_radps'),1.e-9)
 assert float(d['wheel_peak_ratio'].max())<=1.000001
 assert err(v('motor_*_Nm'))<=float(r.tags['max_torque_Nm'])+.000000001
 assert norm(v('dipole_*_Am2')).max()<=float(r.tags['dipole_limit_Am2'])+1e-10
 sample=np.flatnonzero(d['tam_sample'])
 assert np.all(np.diff(sample)==5)
 valid=sample[d['tam_mask'][sample]==0]
 assert len(valid)>0
 if r.tags.get('mag_feedback')=='True':
  # Fresh feedback must come from a prior delivered, unmasked sample. Holding is in inertial axes.
  i=np.flatnonzero((d['tam_fresh']==1)&(r.t>2))
  if i.size:
   source=i-np.rint(50*d['tam_age_s'][i]).astype(int)
   assert np.all(np.isin(source,valid))
   assert np.all(d['tam_age_s'][i]>=cfg['tam_delay_s']-.0001)
   checkB('norm_delivered_T',norm(v('tam_ctrl_*_T')[i])-norm(v('tam_*_T')[source]),1e-12)
  assert np.all(norm(v('tam_ctrl_*_T'))[d['tam_fresh']==0]==0)
 if float(r.tags['initial_hy_fraction'])>=.6 and float(r.tags['dipole_limit_Am2'])>0 and r.tags['drift']=='False':
  assert np.any(d['tam_mask'][sample].astype(int)&8)
  assert np.any(norm(v('rod_cmd_*_Am2'))>.01)
  assert np.max(norm(v('tam_self_*_T')))>1e-6
 ds=dataset(r.key,0)
 assert ds['rows']==r.n
 assert not any(k.startswith(('comm_','ao_','aeap_','e05','p10')) for k,*_ in ds['fields'])
 metrics={k:[float(np.min(d[k])),float(np.max(d[k]))]for k in ('h_rss_m','h_ell_m','inc_deg','nadir_deg','drag_N','aero_y_Nm','af_spin_y_Nm','wheel_peak_ratio','ec','rho_kgm3','aeap_mask','ne_m3','T_core_K','bus_power','tam_age_s','heat_residual_W','sun_fraction','solar_W','cell_A','cell_V','cell_heat_W','eps_loss_W','eps_base_W','eps_native_W','eps_mask') if k in d}
 result=dict(run=r.key,rows=r.n,columns=len(d),span_s=float(r.t[-1]),sha256=digest(r.p),save_settings=nominal,manager_tag=r.tags['testflight'],checks=errors,limits=metrics,
    wheel_first_last=[float(d['wheel_peak_ratio'][i])for i in [0,-1]],mag_samples=len(sample),mag_usable=len(valid),
    rod_contaminated=int(np.count_nonzero(d['tam_mask'][sample].astype(int)&8)),max_interference_T=norm(v('tam_self_*_T')).max(),station_fields=len(ds['fields']))
 result.update(version=version,config_sha256=digest(r.p.with_suffix('.ini')),
     inertia_B_kgm2=(Q@np.diag(moments[0])@Q.T).tolist(),wheel_axes_B=M.tolist())
 if drive is not None:result['drive']=drive
 dump(ROOT/'记录'/('2U_一致性_'+r.key+'.json'),result)
 print(json.dumps(result,ensure_ascii=False))
if __name__=='__main__':check(sys.argv[1] if len(sys.argv)>1 else 'latest')

