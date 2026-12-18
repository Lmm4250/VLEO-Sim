"""Pure schedule tests. No capture, no system under test used for expected values."""
from gnss_plan13 import Tracking
from verify_models import config
from pathlib import Path
def verify():
 cfg=config(Path(__file__).resolve().parents[1]/'配置/physics.ini')
 plan=Tracking.from_config(cfg)
 assert plan.contract
 ok=[0,5,10,15,20,25,30,90,95,100,105,110,115,120]
 assert [k for k in range(-250,6001) if plan.permits(k)]==[50*j for j in ok]
 assert [j-30 for j in ok if 10<=j<=100]==[-20,-15,-10,-5,0,60,65,70]
 assert [j for j in ok if j+.181<=120]==ok[:-1]
 for updates in [dict(gnss_blackout=0),dict(gnss_period_s=1),dict(gnss_outage_end_s=89.98),dict(gnss_outage_start_s=30.02)]:
  assert not Tracking.from_config({**cfg,**updates}).contract
 alt=Tracking.from_config(dict(cfg,gnss_period_s=.02,gnss_outage_start_s=1.02,gnss_outage_end_s=1.06))
 assert list(map(alt.permits,[50,51,52,53,54]))==[True,True,False,True,True]
 for field,value in [('gnss_period_s',.021),('gnss_period_s',0),('gnss_blackout',.5),('gnss_outage_start_s',91),('gnss_outage_end_s',30),('gnss_outage_end_s',float('nan'))]:
  try:Tracking.from_config({**cfg,field:value})
  except ValueError:continue
  raise AssertionError(field)
 print('PASS GNSS 11 absent epochs, 13 delivered, 1 pending, 8 interface epochs, 6 invalid inputs rejected')
if __name__=='__main__':verify()

