"""Earth-fixed image synthesis for v13. No game viewer, estimator or network access."""
import math
import numpy as np
from scipy.interpolate import RectBivariateSpline
from scipy.special import ndtr, ndtri
from scipy.ndimage import gaussian_filter
from mission import T0

FIELD_INFO={
 'scene_model':('相机前向模型，0 为旧版，13 启用配准误差、纹理、云与读出','版本',0,13),
 'map_east_m':('底图查询点固定向东偏移，负值向西','m',-500,500),
 'map_north_m':('底图查询点固定向北偏移，负值向南','m',-500,500),
 'map_sigma_m':('冻结在地球上的地图配准偏差，每个方向的集合标准差','m',0,200),
 'map_corr_m':('地图配准偏差的空间相关长度','m',3000,500000),
 'scene_power':('底图显示亮度转相对线性信号所用的幂','1',1,3),
 'scene_texture_sigma':('合成地表纹理增益的对数标准差，0 关闭','1',0,.4),
 'scene_texture_corr_m':('合成地表纹理的空间相关长度','m',500,200000),
 'scene_texture_days':('合成地表纹理的时间相关尺度','天',.02,365),
 'cloud_height_m':('云层高于局部地表的高度，用于视差和投影','m',0,16000),
 'cloud_corr_m':('合成云团主体的空间相关长度','m',1000,150000),
 'cloud_lifetime_s':('除平流外云团自身演化的时间相关尺度','s',30,86400),
 'cloud_east_mps':('云层在赤道向东平流速度，负值向西','m/s',-100,100),
 'cloud_depth':('云内垂直光学厚度，0 关闭云的光学作用','1',0,50),
 'imager_edge_sigma_px':('像场角点额外高斯模糊的标准差','像素',0,5),
 'imager_dark_double_K':('暗电流翻倍所需温升，取 1 至 100，0 关闭温度修正','K',0,100),
 'imager_row_e':('每帧行共模读出噪声标准差','电子',0,100),
 'imager_column_e':('传感器固定列偏置标准差','电子',0,100),
 'imager_black_dn':('数字化前的黑电平偏置，须小于当前位深的满量程','DN',0,65534),
}
LABELS=('map_sample_east_m','map_sample_north_m','map_horizontal_rms_m','texture_gain_mean',
        'cloud_los_mean','cloud_shadow_mean','cloud_shadow_known_frac','dark_rate_e_s','edge_sigma_px')

def enabled(c):
    return c.get('environment_version',0)>=13 and c.get('scene_model',0)==13

def validate(c):
    if c.get('environment_version',0)<13 or not c.get('scene_model',0):return
    for key,(_,_,lo,hi) in FIELD_INFO.items():
        x=c.get(key)
        if not np.isscalar(x) or not lo<=x<=hi:raise ValueError('相机参数越界或缺失 '+key)
    if not enabled(c):raise ValueError('scene_model 只能为 0 或 13')
    if 0<c['imager_dark_double_K']<1:raise ValueError('暗电流翻倍温升应为 0 或至少 1 K')
    if c['imager_black_dn']>=2**int(c['camera_bits'])-1:raise ValueError('黑电平须低于满量程')

def wave(r,stream,point,scale,elapsed=0.,count=24):
    """Gaussian field on Earth-centred chords. UTC is in correlation times.
    Paired Gaussian coefficients give unit ensemble variance at every query.
    E[cos(k·d + w dt)] = exp(-.5*(|d|²/L² + dt²/tau²)).
    A small finite spectral basis approximates this covariance in each run.
    """
    rng=r.rng(stream)
    x,y,z=point
    out=np.zeros_like(x,dtype=float)
    for i,j,k,w,a,b in rng.standard_normal((count,6)):
        p=((i/scale)*x+(j/scale)*y+(k/scale)*z)+(w*elapsed-math.atan2(b,a))
        out+=math.hypot(a,b)*np.cos(p)
    return out/math.sqrt(count)

def sphere(lat,lon):
    a,b=np.radians(lat),np.radians(lon)
    ca,sa,cb,sb=np.cos(a),np.sin(a),np.cos(b),np.sin(b)
    return (ca*cb,ca*sb,sa),ca,sa,cb,sb

def map_shift(r,n,ca,sa):
    c=r.cfg
    p=tuple(6371000.*a for a in n)
    east,north=c['map_east_m'],c['map_north_m']
    if c['map_sigma_m']:
        east=east+c['map_sigma_m']*wave(r,3100001,p,c['map_corr_m'])
        north=north+c['map_sigma_m']*wave(r,3100002,p,c['map_corr_m'])
    # The E/N frame is undefined at a pole. Fade the discrepancy there.
    fade=np.minimum(1.,(ca/.02)**2)
    east,north=fade*east,fade*north
    d=1-.00669437999014*sa**2
    N=6378137./np.sqrt(d)
    M=N*.99330562000986/d
    return east,north,np.degrees(east/(N*np.maximum(ca,1e-10))),np.degrees(north/M)

def texture(r,p,ut):
    c=r.cfg
    sig=c['scene_texture_sigma']
    if not sig:return np.ones_like(p[0])
    elapsed=(ut-T0)/(86400.*c['scene_texture_days'])
    value=.8*wave(r,3100003,p,c['scene_texture_corr_m'],elapsed)
    value+=.6*wave(r,3100007,p,c['scene_texture_corr_m']/4,elapsed,count=16)
    return np.exp(sig*value-.5*sig**2)

def cloud_layer(r,earth,n,direction,ut,z):
    """Intersect the same spherical layer for view and solar paths.
    Sample MODIS at the Eulerian position, and advect only subgrid structure.
    """
    c=r.cfg
    radius=6371000.+z
    height=c['cloud_height_m']
    mu=np.clip(sum(x*y for x,y in zip(n,direction)),0,1)
    h2=height*(2*radius+height)
    dist=h2/np.maximum(1.,np.sqrt((radius*mu)**2+h2)+radius*mu)
    x,y,b=(radius*a+dist*d for a,d in zip(n,direction))
    lon=np.arctan2(y,x)
    lat=np.arctan2(b,np.hypot(x,y))
    frac=earth.cloud_amount(np.degrees(lat),np.degrees(lon))
    known=frac>=0
    q=np.clip(frac,0,1)
    if not c['cloud_obscuration'] or not c['cloud_depth'] or not np.any(known):
        return frac,np.zeros_like(frac)
    # Solid body advection avoids a longitude seam and singular polar winds.
    # The pattern lives on one fixed reference sphere. Varying local DEM
    # height must not change wind speed or the phase of the stochastic field.
    cloud_radius=6371000.+height
    angle=-c['cloud_east_mps']*(ut-T0)/cloud_radius
    cs,sn=math.cos(angle),math.sin(angle)
    norm=cloud_radius/(radius+height)
    point=((x*cs-y*sn)*norm,(x*sn+y*cs)*norm,b*norm)
    elapsed=(ut-T0)/c['cloud_lifetime_s']
    a=wave(r,3100004,point,c['cloud_corr_m'],elapsed)
    fine=wave(r,3100005,point,c['cloud_corr_m']/4,2*elapsed,count=16)
    v=.8*a+.6*fine
    # With standard-normal v, this smooth threshold has expectation q.
    softness=.32
    fill=ndtr((ndtri(q)*math.hypot(1.,softness)-v)/softness)
    mu_cloud=np.sqrt((radius*mu)**2+h2)/(radius+height)
    opacity=-np.expm1(-c['cloud_depth']/np.maximum(.05,mu_cloud))
    return frac,np.where(known,fill*opacity,0.)

class Sampling:
    """Subsample large smooth fields. Keep image edges; never seed per tile."""
    def __init__(self,shape,gsd,scale):
        self.step=min(8,max(1,round(scale/(2.5*max(1.,gsd)))))
        self.full=tuple(np.arange(n) for n in shape)
        self.axes=tuple(np.unique(np.r_[a[::self.step],a[-1]]) for a in self.full)
        self.ij=np.ix_(*self.axes)
    def up(self,a):
        if self.step==1:return a.astype('f')
        return RectBivariateSpline(*self.axes,a)(*self.full).astype('f')
    def cloud(self,f,a):
        # Require at least half the bilinear weight to come from known cells.
        # A missing cell is neither overcast nor clear evidence.
        m=f>=0
        if self.step==1:return f,a.astype('f')
        def linear(x):return RectBivariateSpline(*self.axes,x,kx=1,ky=1)(*self.full).astype('f')
        w=linear(m)
        ok=w>=.5
        den=np.maximum(w,.5)
        return np.where(ok,linear(np.maximum(0,f))/den,-1),np.where(ok,linear(a)/den,0)

def scene(r,k,earth,lat,lon,gsd,sun,field):
    c=r.cfg;ut=float(r.d['ut_s'][k])
    L=min(c['scene_texture_corr_m']/4,c['map_corr_m'],c['cloud_corr_m']/4)
    grid=Sampling(lat.shape,gsd,L)
    phi,lam=lat[grid.ij],lon[grid.ij]
    n,ca,sa,cb,sb=sphere(phi,lam)
    east,north,dlon,dlat=map_shift(r,n,ca,sa)
    # Only the map query shifts. Do not perturb the orbit, DEM or pixel rays.
    signal,level=earth.albedo(np.clip(lat+grid.up(dlat),-90,90),lon+grid.up(dlon),gsd)
    gain=grid.up(texture(r,tuple(6371000.*a for a in n),ut))
    gain=np.maximum(gain,0.)
    signal=np.clip(np.power(np.clip(signal,0,1),c['scene_power'])*gain,0,1)
    # Local ellipsoid observer vector for cloud parallax. The layer height
    # is referenced to the ground below the current ray, not the frame centre.
    z=earth.surface(phi,lam) if c['terrain'] else 0.
    mount=c['camera_center_B_m']
    eye,_=r.mounted(k,mount,'camera') if 'camera_shift_x_m' in r.d else r.mounted(k,mount)
    e2=.00669437999014 if c['terrain'] else 0.
    N=(6378137. if e2 else 6371000.)/np.sqrt(1-e2*sa*sa)
    ground=((N+z)*ca*cb,(N+z)*ca*sb,(N*(1-e2)+z)*sa)
    line=tuple(a-b for a,b in zip(eye,ground))
    d=np.sqrt(sum(a*a for a in line))
    frac,alpha=grid.cloud(*cloud_layer(r,earth,n,tuple(a/d for a in line),ut,z))
    sunlight=np.maximum(0.,field['mu'])
    if c['cloud_obscuration'] and c['cloud_depth'] and sunlight.max()>0:
        sf,shade=grid.cloud(*cloud_layer(r,earth,n,sun,ut,z))
        lit=sunlight>0
        shadow_ok=(sf>=0)&lit
        shade*=lit
        shadow_mean=float(shade[shadow_ok].mean()) if shadow_ok.any() else ''
        shadow_known=float(shadow_ok.mean())
    else:
        shade=0.;shadow_mean='';shadow_known=''
    mu=np.maximum(.05,sunlight)
    view=np.maximum(.05,field['view'])
    trans=np.exp(-c['vertical_optical_depth']*(1/mu+1/view))
    direct=np.maximum(0.,field['incident'])*(sunlight>0.)
    surface=signal*trans*direct*(1-shade)
    path=c['path_radiance']*(1-trans)*sunlight
    flux=path+(1-alpha)*surface+alpha*.72*sunlight
    mid=tuple(int(np.argmin(np.abs(a-(m-1)/2))) for a,m in zip(grid.axes,lat.shape))
    known=frac>=0
    mean_alpha=float(alpha[known].mean()) if known.any() else ''
    info=[float(east[mid]),float(north[mid]),float(np.sqrt(np.mean(east**2+north**2))),
          float(gain.mean()),mean_alpha,shadow_mean,shadow_known]
    return flux,level,frac,info

def optics(flux,sigma,c):
    # Approximate a field-dependent PSF by mixing two Gaussian kernels.
    # Variance, not standard deviation, interpolates linearly in the mixture.
    a=gaussian_filter(flux,sigma[::-1])
    width=c['imager_edge_sigma_px']
    if not width:return a
    b=gaussian_filter(flux,np.hypot(sigma[::-1],width))
    h,w=a.shape
    x=np.arange(w,dtype='f')-(w-1)/2-c['principal_x_px']
    y=np.arange(h,dtype='f')-(h-1)/2-c['principal_y_px']
    weight=np.minimum(1.,(x*x+(y*y)[:,None])/(.25*((w-1)**2+(h-1)**2)))
    return a+(b-a)*weight

def dark_rate(c,temperature):
    scale=c['imager_dark_double_K']
    return c['camera_dark_e_s']*2.**((temperature-293.15)/scale if scale else 0.)

def readout(r,k,image,full,adc):
    c=r.cfg;h,w=image.shape
    i=k+getattr(r,'frame_offset',0)
    # Separate streams preserve the fixed column term and make consecutive
    # frames' shared row offsets independent of shot-noise draw counts.
    col=r.rng(3100006).standard_normal(w,dtype='f')*c['imager_column_e']
    row=r.rng(4100000+i).standard_normal((h,1),dtype='f')*c['imager_row_e']
    return image+col+row+full*(c['imager_black_dn']/adc)
