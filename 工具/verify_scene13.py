"""Offline unit checks only. No KSP, recorded flight or export. No writes."""
from argparse import ArgumentParser
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import patch
import hashlib,math,io,csv
import numpy as np
from scipy.spatial.transform import Rotation
from mission import ROOT,T0,T1
from verify_models import config
from detector import Detector,validate,data_files,render
from geography import Earth,clouds
import scene13 as scene

def settings():
    c=config();camera=config(ROOT/'配置/camera.ini')
    assert not c.keys()&camera.keys() and scene.FIELD_INFO.keys()<=camera.keys()
    c.update(camera);c.update(environment_version=13,scene_model=13)
    validate(c)
    for key,value in [('scene_model',7),('cloud_depth',-1),('map_east_m',float('inf')),('scene_texture_days',0)]:
        try:validate({**c,key:value})
        except ValueError:pass
        else:raise AssertionError(key)
    return c

def record(c,k=0,offset=0,epoch=T0,seed=20240509):
    # Synthetic nadir geometry over the Strait of Gibraltar. Same UT and
    # absolute physics row for a full input block and a one-row snapshot.
    n=k+1
    def vec(x):return np.broadcast_to(x,(n,3))
    lat,lon=np.radians([35.94,-5.52])
    up=np.array([np.cos(lat)*np.cos(lon),np.cos(lat)*np.sin(lon),np.sin(lat)])
    east=np.array([-np.sin(lon),np.cos(lon),0.]);north=np.cross(up,east)
    R=Rotation.from_matrix(np.column_stack((east,-north,-up)))
    e2=.00669437999014 if c['terrain'] else 0.
    radius=(6378137. if e2 else 6371000.)/math.sqrt(1-e2*up[2]**2)
    p=radius*up*np.array([1.,1.,1-e2])+225000*up
    v=east*7450
    d={'ut_s':epoch+(np.arange(n)+offset)/50,'T_sample_K':np.full(n,294.),'rotation_s':np.full(n,86164.)}
    r=SimpleNamespace(cfg=c,seed=seed,d=d,tags={'epoch_ut_s':str(epoch)},frame_offset=offset,pos=vec(p),
                      R=[R]*n,ec=[Rotation.identity()]*n,omega=vec([0.,-.0012,0.]),gear=np.zeros(3),
                      exposure=vec(np.zeros(3)),mounted=lambda i,lever:(p+R.apply(lever),v))
    r.rng=lambda j:np.random.default_rng(np.random.SeedSequence([r.seed,j]))
    r.v=lambda key:vec((up+.42*east+.17*north)*1.5e11 if key=='sun_i_*_m' else np.zeros(3))
    return r

class Fixture(Earth):
    def __init__(self,terrain,epoch):self.terrain=bool(terrain);self.sources=set()
    def surface(self,lat,lon):return 500+260*np.sin(np.radians(lat*17+lon*39))
    def albedo(self,lat,lon,gsd=0):
        a=.46+.23*np.cos(24*lon)+.19*np.sin(15*lat)
        return a.astype('f'),np.ones_like(a,dtype=np.int8)
    def cloud_amount(self,lat,lon):return np.full_like(lat,.37)

def test_fields(c):
    r=record(c)
    f=np.array([0.,0.,0.,90.,-90.]);l=np.array([180.,-180.,179.99999,60.,40.])
    n,ca,sa,_,_=scene.sphere(f,l)
    east,north,dlon,dlat=scene.map_shift(r,n,ca,sa)
    for a in (east,north,dlon,dlat):
        assert np.isfinite(a).all() and abs(a[0]-a[1])<1.e-9 and max(abs(a[3:]))<1.e-10
    assert abs(east[0]-east[2])<.01 and abs(north[0]-north[2])<.01
    fixed=record(dict(c,map_sigma_m=0))
    e,b,x,y=scene.map_shift(fixed,n,ca,sa)
    assert e[0]==4 and b[0]==-3 and x[0]>0 and y[0]<0
    p=tuple(6371000.*x for x in n)
    gain=scene.texture(r,p,T0)
    assert np.array_equal(gain,scene.texture(r,p,T0))
    assert np.max(abs(gain-scene.texture(r,p,T0+2)))<1e-4
    assert np.max(abs(gain-scene.texture(r,p,T1)))>.001
    assert np.array_equal(east,scene.map_shift(record(c,epoch=T1),n,ca,sa)[0])
    assert not np.array_equal(east,scene.map_shift(record(c,seed=128),n,ca,sa)[0])
    # Independently check the covariance against the Gaussian spectral law.
    a=[]
    for seed in range(384):
        r.seed=seed
        loc=np.array([0.,1.,8.])
        a.append(scene.wave(r,12,(loc,loc*0,loc*0),1.))
    corr=np.corrcoef(np.asarray(a).T)[0]
    assert abs(corr[1]-math.exp(-.5))<.1 and abs(corr[2])<.15
    print('Gaussian correlation at L,8L',np.round(corr[1:],4))

def test_cloud(c):
    r=record(c)
    q=np.array([0.,1.,-1.,.35])
    earth=SimpleNamespace(cloud_amount=lambda *_:q)
    n=scene.sphere(np.zeros_like(q),np.zeros_like(q))[0]
    _,a=scene.cloud_layer(r,earth,n,n,T0,0)
    assert a[0]==a[2]==0. and abs(a[1]+math.expm1(-c['cloud_depth']))<1e-10
    vals=[]
    for seed in range(1024):
        r.seed=seed
        vals.append(scene.cloud_layer(r,earth,n,n,T0,0)[1][3]/a[1])
    assert abs(np.mean(vals)-.35)<.04
    # Follow a frozen cloud for 40 s, with no evolution.
    r.cfg=dict(c,cloud_lifetime_s=1.e15)
    dt=40.;angle=c['cloud_east_mps']*dt/(6371000+c['cloud_height_m'])
    n1=scene.sphere(np.zeros_like(q),np.full_like(q,np.degrees(angle)))[0]
    b=scene.cloud_layer(r,earth,n,n,T0,0)[1]
    moved=scene.cloud_layer(r,earth,n1,n1,T0+dt,0)[1]
    assert np.max(abs(moved-b))<1e-9
    # Solar displacement at equator and correct view/solar coincidence.
    samples=[]
    def observe(lat,lon):samples.append(lon[0]);return np.ones_like(lon)
    earth.cloud_amount=observe
    scene.cloud_layer(r,earth,n,n,T0,0)
    scene.cloud_layer(r,earth,n,np.array([1.,1.,0.])/np.sqrt(2),T0,0)
    displacement=np.radians(samples[1]-samples[0])*6371000
    assert abs(displacement-c['cloud_height_m'])<3.
    r.cfg=c
    # Zenith cloud pattern cannot drift solely because the ground elevation varies.
    earth.cloud_amount=lambda *_:q
    low=scene.cloud_layer(r,earth,n,n,T1,0)[1]
    high=scene.cloud_layer(r,earth,n,n,T1,1500.)[1]
    assert np.max(abs(low-high))<1e-9
    print('cloud fraction ensemble',round(np.mean(vals),4),'45 deg offset m',round(displacement,2))

def test_detector(c):
    c=dict(c,sensor_width_px=128,sensor_height_px=72,terrain=0)
    with patch('detector.Earth',Fixture):
        r=record(c,100);det=Detector(r)
        a,ref=det.simulate(100)
        info=det.scene_info
        assert len(ref)==27 and len(info)==len(scene.LABELS)
        assert a.dtype==np.dtype('<u2') and a.shape==(72,128) and a.max()<=4095
        assert 'scene13.py' in [f.name for f in data_files(r)]
        det.r=record(c,offset=100);b,ref2=det.simulate(0)
        assert ref==ref2 and info==det.scene_info and np.array_equal(a,b)
        det.r=record(c,offset=100,epoch=T1);d,_=det.simulate(0)
        assert not np.array_equal(a,d) and det.scene_info[:3]==info[:3]
        det.r=record(c,offset=100);assert np.array_equal(a,det.simulate(0)[0])
        legacy={k:v for k,v in c.items() if k not in scene.FIELD_INFO and k!='environment_version'}
        old=record(legacy,offset=100)
        assert 'scene13.py' not in [f.name for f in data_files(old)]
        x,meta=Detector(old).simulate(0)
        for conf in (dict(c,scene_model=0),dict(c,environment_version=12)):
            det.r=record(conf,offset=100)
            y,m=det.simulate(0)
            assert np.array_equal(x,y) and m==meta and det.scene_info==[]
        assert scene.dark_rate(c,293.15+c['imager_dark_double_K'])==2*c['camera_dark_e_s']
        flat=np.ones((72,128),dtype='f')
        assert np.allclose(scene.optics(flat,np.ones(2),c),flat)
        signal=scene.readout(r,100,flat,16000,4095)
        assert np.array_equal(signal,scene.readout(record(c,offset=100),0,flat,16000,4095))
        assert not np.array_equal(signal,scene.readout(r,99,flat,16000,4095))
        corr=scene.readout(record(dict(c,imager_row_e=0)),0,flat,16000,4095)
        assert np.all(corr[0]==corr[1]) and np.std(corr[0])>0.
        relief=dict(c,terrain=1)
        det.r=record(relief,100)
        frame1,geo=det.simulate(100)
        det.r=record(relief,offset=100)
        frame2,geo2=det.simulate(0)
        assert np.array_equal(frame1,frame2) and geo==geo2 and geo[6]>0
        # No night-time optical flux. Disable read noise and dark terms
        # so the only expected digital count is the black pedestal.
        dark=dict(c,camera_dark_e_s=0,camera_read_e=0,pixel_dark_sigma_e=0,imager_row_e=0,imager_column_e=0)
        night=record(dark);vectors=night.v
        night.v=lambda key:-vectors(key) if key=='sun_i_*_m' else vectors(key)
        det.r=night
        assert np.all(det.simulate(0)[0]==dark['imager_black_dn'])
        print('synthetic snapshot and archival gating PASS',hashlib.sha256(a).hexdigest()[:16])

def test_isolation(c):
    # In-memory CSV/NPZ sinks. Inspect the data products without writing
    # a record or starting the live transport or the game.
    outputs={}
    class Sink(io.StringIO):
        def __init__(self,name):super().__init__();self.name=name
        def close(self):
            if not self.closed:outputs[self.name]=self.getvalue()
            super().close()
    class Folder:
        def __init__(self,name):self.name=name
        @property
        def parent(self):return Folder('')
        def __truediv__(self,child):return Folder(self.name+'/'+child)
        def mkdir(self):pass
        def open(self,*args,**kwargs):return Sink(self.name)
        def write_text(self,*args,**kwargs):pass
    r=record(dict(c,terrain=0,sensor_width_px=128,sensor_height_px=72))
    r.n=1;r.t=[0.];r.zero=0;r.contract=False;r.d['bus_power']=[1]
    r.stamp=lambda k,s:(.001,.251)
    with patch('detector.Earth',Fixture),patch('detector.np.savez_compressed') as save:
        result=render(r,Folder('obs'),Folder('score'))
        assert result['camera_valid']==1 and save.call_count==1
        assert set(save.call_args.kwargs)=={'dn'}
    obs,=csv.DictReader(io.StringIO(outputs['obs/camera.csv']))
    ref,=csv.DictReader(io.StringIO(outputs['score/camera_reference.csv']))
    assert set(obs)==set('frame_id device_s arrival_s valid status exposure_ms readout_ms width_px height_px bits file'.split())
    assert list(ref)[-len(scene.LABELS):]==list(scene.LABELS)
    assert not set(obs)&set(scene.LABELS) and all(v is not None for v in ref.values())
    print('public observation and scoring fields separate PASS')

def frame(c):
    # One synthetic camera pose; no Run(), pilot, game or telemetry reads.
    start=perf_counter()
    r=record(c)
    det=Detector(r)
    t=perf_counter()
    a,ref=det.simulate(0)
    end=perf_counter()
    assert a.shape==(720,1280) and a.dtype==np.dtype('<u2') and 0<a.max()<=4095
    assert abs(sum(ref[21:25])-1)<1e-12 and len(ref)==27 and len(det.scene_info)==len(scene.LABELS)
    print('single local raster frame, seconds init/render',round(t-start,3),round(end-t,3),
          'DN min mean max',a.min(),round(a.mean(),2),a.max(),'sources',len(det.earth.sources))
    print(dict(zip(scene.LABELS,det.scene_info)))
    x,y=(clouds(t)[::17,::11] for t in (T0,T1))
    ok=(x>=0)&(y>=0)
    assert np.count_nonzero(ok)>1000 and np.any(x[ok]!=y[ok])
    print('MODIS two-date common samples',int(ok.sum()),'mean absolute change',round(float(abs(x[ok]-y[ok]).mean()),4))

if __name__=='__main__':
    ap=ArgumentParser();ap.add_argument('--one-frame',action='store_true')
    args=ap.parse_args();c=settings()
    test_fields(c);test_cloud(c);test_detector(c);test_isolation(c)
    if args.one_frame:frame(c)
    print('PASS')
