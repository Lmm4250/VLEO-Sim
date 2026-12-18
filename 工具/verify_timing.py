"""Independent time-grid diagnostics for frozen records, without rewriting original checks or velocity fields."""
import numpy as np
import json, math
from scipy.spatial.transform import Rotation
from observations import Run,ROOT,HERE,dump,digest,unit
from verify_loads import orbit,norm,dot,REF,flexible_momentum
OUT=ROOT/'记录'
def load(path):return json.loads(path.read_text(encoding='utf-8-sig'))
def peak(v):return float(np.max(norm(v)))
def assess(name):
 original=load(OUT/f'载荷交叉核验_v13_{name}.json')['records'][0]
 key=original['run']
 r=Run(key,False);v=r.v;d=r.d
 assert digest(r.p)==original['hashes']['.csv'] and (d['applied']==1).all()
 p=v('*i_m');radial=unit(p);raw=v('v*i_mps');dt=d['physics_dt_s'][:,None]
 reference_velocity=v('v*_center_mps')
 # KSP exposes an osculating velocity in the core body's field. Check the
 # radial half impulse hypothesis against position differences and compare
 # the transverse change independently by r x v; no parameter is fitted.
 central=-d['mu_m3s2'][:,None]*p/norm(p)[:,None]**3
 radial_half=raw-.5*dt*central
 radial_avg=raw-radial*dot(radial,raw-reference_velocity)[:,None]
 delta_pos=(p[2:]-p[:-2])/(d['ut_s'][2:]-d['ut_s'][:-2])[:,None]
 def radial_bias(u):
  q=dot(delta_pos-u[1:-1],radial[1:-1])
  return dict(median_mps=float(np.median(q)),rms_mps=float(np.mean(q*q)**.5))
 diag={};A=np.stack([v('b'+j+'_i_*') for j in 'xyz'],-1)
 air=np.einsum('nij,nj->ni',A,v('fa_*_N'))
 force=v('f*_i_N')
 for label,velocity in [('full_average',reference_velocity),('native',raw),('central_half',radial_half),('radial_average',radial_avg)]:
  def state(pattern):return velocity if pattern=='v*_center_mps' else v(pattern)
  calc=orbit(d,state,force,air)
  diag[label]={**radial_bias(velocity),**{k:calc[k]for k in ('neutral_work_J_kg','peak_residual_J_kg','peak_over_abs_neutral_work','peak_h_ratio','final_residual_omit_neutral_J_kg','final_residual_double_neutral_J_kg')}}
 for k in ('peak_over_abs_neutral_work','peak_h_ratio'):
  assert abs(original['orbit'][k]-diag['full_average'][k])<1.e-9
 assert abs(diag['central_half']['median_mps'])<2.e-5 and abs(diag['native']['median_mps'])>.08
 # Estimate only the direct change in translational range rate, holding the
 # signal geometry, receiver clock and all other terms fixed.
 delta_v=peak(radial_half-reference_velocity)
 assert delta_v<.0002
 # Use Euler's equation in body axes. Wheel momentum and temperature are
 # post-step quantities. Reconstruct each start from the previous endpoint.
 cfg=r.cfg;R=r.R;omega=r.omega
 J0=Rotation.from_rotvec(np.asarray(cfg['principal_to_B_urad'])*1e-6).as_matrix()
 actual=v('i*_kgm2')
 assert np.ptp(actual,axis=0).max()<1.e-12 and np.max(np.abs(actual[0]-cfg['principal_kg_m2']))<3.e-9
 J=J0@np.diag(actual[0])@J0.T
 W=unit(np.array([cfg['wheel_'+j+'_axis_B']for j in 'xyz']))
 wheel_end=v('h*_Nms')@W
 wheel_start=np.vstack((wheel_end[0]+dt[0]*v('wheel_*_Nm')[0],wheel_end[:-1]))
 start_flex,mean_flex,end_flex=flexible_momentum(d,v)
 h=omega@J.T+wheel_start+start_flex
 transported=omega@J.T+wheel_start+mean_flex
 aero=v('aero_*_Nm')
 other=sum(v(k+'_*_Nm') for k in ['srp','gg','mag','residual','plasma'])
 impulse=np.cumsum(dt[:-1]*R[:-1].apply(aero[:-1]),axis=0)
 signal=peak(impulse);H=R.apply(h);step=dt[:-1]
 def check(factor):
  ext=other+factor*aero
  # Predict momentum in the body frame before rotating the carrier.
  body_increment=step*(ext-np.cross(omega,transported))[:-1]
  predicted=h[:-1]+body_increment
  euler=h[1:]-h[0]-np.cumsum(body_increment,axis=0)
  # Kinematic check of semi-implicit integration. Use predicted end rate
  # and the actual rotor endpoint. Never use the measured next attitude.
  rate_next=(predicted-wheel_end[:-1]-end_flex[:-1])@np.linalg.inv(J).T
  output={}
  for k,w in [('old',omega[:-1]),('mid',.5*(omega[:-1]+rate_next)),('end',rate_next)]:
   dq=Rotation.from_rotvec(w*step)
   delta_i=R[:-1].apply(dq.apply(predicted)-h[:-1])
   residual=H[1:]-H[0]-np.cumsum(delta_i,axis=0)
   predicted_r=R[0];q=[]
   for inc in dq:
    predicted_r=predicted_r*inc;q.append(predicted_r.as_quat())
   gap=float(np.max((R[1:].inv()*Rotation.from_quat(q)).magnitude()))
   output[k]=dict(accumulated_orientation_gap_rad=gap,inertial_residual_Nms=peak(residual),ratio=peak(residual)/signal)
  return dict(body_residual_Nms=peak(euler),body_ratio=peak(euler)/signal,rate_step_error_radps=peak(rate_next-omega[1:]),orientation=output)
 checks={str(k):check(k)for k in (0,1,2)}
 good=checks['1'];ends=good['orientation']['end']
 raw_discrete=H[1:]-H[0]-np.cumsum(step*R[:-1].apply((other+aero)[:-1]),axis=0)
 assert abs(peak(raw_discrete)/signal-original['attitude']['peak_over_peak_aero_impulse'])<1.e-8
 assert ends['accumulated_orientation_gap_rad']<5.e-7
 assert ends['accumulated_orientation_gap_rad']<min(good['orientation'][k]['accumulated_orientation_gap_rad'] for k in ('old','mid'))
 assert good['rate_step_error_radps']<1.e-9 and good['body_ratio']<.002
 for k in ['0','2']:assert checks[k]['body_ratio']>.95 and checks[k]['orientation']['end']['ratio']>.95
 # Report both tests. The first test remains failed when the original
 # continuous-time screen breaches its tolerance. Never rewrite that result.
 passed=all(diag[v][k]<.005 for v in ['central_half','radial_average'] for k in ('peak_h_ratio','peak_over_abs_neutral_work')) and ends['ratio']<.002
 print(name,'continuous',original['short_arc_screen'],'timing',passed,'ratios',*[round(x,8) for x in [diag['central_half']['peak_over_abs_neutral_work'],diag['central_half']['peak_h_ratio'],ends['ratio']]])
 return dict(run=key,original_screen=original['short_arc_screen'],original_attitude_ratio=peak(raw_discrete)/signal,sha256=digest(r.p),
   orbital=diag,maximum_receiver_velocity_change_mps=delta_v,maximum_direct_Doppler_component_Hz=delta_v*1575.42e6/299792458.,
   attitude_Nms=signal,neutral_multiplier_checks=checks,discrete_check=passed)
if __name__=='__main__':
 result=dict(scope='Independent diagnostic on archived rows only. The v13 engineering gate uses the discrete step. The continuous diagnostic is also retained. No trajectory or export is modified.',
    source_sha256={k:digest(HERE/k)for k in ['verify_loads.py','verify_timing.py']},reference_sha256=digest(REF),
    runs={k:assess(k)for k in ('polar','low','night')})
 dump(OUT/'版本13时步复核.json',result)

