"""Acquisition policy in *record* ticks. The standard clock is shifted -30 s.
Blackout is absence of tracking, not a power failure. Keep both boundary fixes
and the receiver's reserved bus slots. Never consult an exported epoch number.
"""
import math
from dataclasses import dataclass,asdict

@dataclass(frozen=True)
class Tracking:
 period:int
 blackout:bool
 start:int
 end:int
 @classmethod
 def from_config(cls,c):
  def tick(name):
   v=float(c[name])*50
   if not math.isfinite(v) or not 0<=v<=1800000 or abs(v-round(v))>1e-6:raise ValueError(name+' 必须是 0.02 秒的非负整数倍')
   return round(v)
  p=tick('gnss_period_s');a=tick('gnss_outage_start_s');b=tick('gnss_outage_end_s')
  if not 1<=p<=180000 or c['gnss_blackout'] not in (0,1) or (c['gnss_blackout'] and a>=b):raise ValueError('请检查 GNSS 周期、中断开关或起止顺序')
  return cls(p,bool(c['gnss_blackout']),a,b)
 def permits(self,k):
  return k>=0 and k%self.period==0 and not (self.blackout and self.start<k<self.end)
 @property
 def contract(self):return self==Tracking(250,True,1500,4500)
 def metadata(self,origin):
  return dict(record_ticks=asdict(self),ticks_per_s=50,open_interval=True,
    output_origin_record_s=origin,loss_of_tracking=self.blackout,contract_gap=self.contract,
    reserve_bus_and_power=True,update_on_delivery=True)

