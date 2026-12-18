"""Read the archived GFZ IGS products on D. Times are GPS week seconds in SP3, UTC approximation in game.
No information in a generated observation file is required to read reference states."""
from pathlib import Path
import math, datetime as dt, gzip, hashlib, bisect, csv, json, statistics
ROOT=Path(__file__).resolve().parents[1]
NAME='GFZ0OPSFIN_20241320000_01D_15M_ORB.SP3.gz'
SHA='84EC6CEF975390DB292DDCD570ED8C1B9C4128C5968F32FC90B94AEEC518012D'
EPOCH=dt.datetime(1951,1,1)
START=dt.datetime(2024,5,11)
BASE=(START-EPOCH).total_seconds()
GPS_UTC=18.0 # valid for both supported days in May 2024
UT=BASE+43200
QUIET=UT-2*86400
PRODUCTS={UT:(NAME,SHA),QUIET:('GFZ0OPSFIN_20241300000_01D_15M_ORB.SP3.gz','41AB42E7B0E39A43ABEBF872C4936282D8D9649E5259A75B24DA8E0677706489')}
C=299792458.0
OMEGA=7.2921151467e-5
def norm(x):return math.hypot(*x)
def sub(a,b):return tuple(a[i]-b[i] for i in range(3))
def dot(a,b):return sum(x*y for x,y in zip(a,b))
def rot(theta,r):
    s,c=math.sin(theta), math.cos(theta)
    return (c*r[0]-s*r[1],s*r[0]+c*r[1],r[2])
def interpolation(t, data, prn, ids, interval):
    # Barycentric Lagrange on equally spaced nodes, using only actual SP3 coordinates.
    n=len(ids);u=t/interval-ids[0]
    if any(prn not in data[i] for i in ids):raise KeyError('Missing '+prn)
    if abs(u-round(u))<1e-12 and 0<=round(u)<n:return data[ids[round(u)]][prn][:3]
    weights=[((-1)**i*math.comb(n-1,i))/(u-i) for i in range(n)]
    denom=math.fsum(weights)
    return tuple(math.fsum(w*data[j][prn][k] for w,j in zip(weights,ids))/denom for k in range(3))
class GFZ:
    def __init__(self,ut=UT):
        self.ut=(ut//86400)*86400+43200
        self.base=self.ut-43200
        if self.ut not in PRODUCTS:raise ValueError('No archived GPS product for this day')
        self.name,self.sha=PRODUCTS[self.ut]
        self.start=EPOCH+dt.timedelta(seconds=self.base)
        raw=(ROOT/'下载'/self.name).read_bytes()
        if hashlib.sha256(raw).hexdigest().upper()!=self.sha:raise IOError('Bad GFZ file')
        lines=gzip.decompress(raw).decode('ascii').splitlines()
        if 'IGS20' not in lines[0] or not any(x.startswith('%c M  cc GPS') for x in lines) or lines[-1].strip()!='EOF':raise ValueError('Wrong frame/time')
        self.interval=float(lines[1].split()[3])
        self.data=[];self.times=[]
        for line in lines:
            if line.startswith('*'):
                y,mo,d,h,m,s=line[1:].split()
                stamp=dt.datetime(*map(int,[y,mo,d,h,m]))+dt.timedelta(seconds=float(s))
                self.times.append((stamp-self.start).total_seconds());self.data.append({})
            if line.startswith('P'):
                prn=line[1:4]
                x,y,z,clk=[float(line[k:k+14]) for k in (4,18,32,46)]
                if not (x or y or z):continue
                self.data[-1][prn]=(1000*x,1000*y,1000*z,clk*1e-6 if abs(clk)<999999 else None)
        if len(self.times)!=288 or any(u!=i*self.interval for i,u in enumerate(self.times)):raise ValueError('Gap in product')
        self.gps=[p for p in sorted(set.intersection(*(set(d) for d in self.data))) if p.startswith('G')]
    def satellite(self,prn,sec):
        if not 5*self.interval<=sec<(len(self.times)-6)*self.interval:raise ValueError('Outside GFZ interpolation window')
        i=bisect.bisect_right(self.times,sec)-1
        xyz=interpolation(sec,self.data,prn,list(range(i-5,i+7)),self.interval)
        a=self.data[i][prn][3];b=self.data[i+1][prn][3];f=(sec-self.times[i])/self.interval
        clock=None if a is None or b is None else a+(b-a)*f
        return xyz,clock
    def state(self,prn,ut):
        sec=ut-self.base+GPS_UTC
        p,_=self.satellite(prn,sec)
        a,_=self.satellite(prn,sec-.5); b,_=self.satellite(prn,sec+.5)
        return p,sub(b,a)
    def range_to(self,prn,ut,receiver):
        sec=ut-self.base+GPS_UTC
        tau=.076
        for _ in range(4):
            pos,clock=self.satellite(prn,sec-tau)
            p=rot(-OMEGA*tau,pos)
            rho=norm(sub(p,receiver));tau=rho/C
        return rho,p,clock
    def validate(self):
        # Omit odd nodes and interpolate them using the interleaved 600 s grid.
        errors=[]
        skip=self.data[::2]
        for i in range(12,len(skip)-12,10):
            t=(2*i+1)*self.interval
            for prn in self.gps:
                q=interpolation(t,skip,prn,list(range(i-5,i+7)),2*self.interval)
                errors.append(norm(sub(q,self.data[2*i+1][prn])))
        return dict(reference=self.name,sha256=self.sha,frame='IGS20',time='GPS',interval_s=self.interval,epochs=len(self.times),
                    unique_satellites=len(set.union(*(set(d) for d in self.data))),continuous_gps=self.gps,
                    subgrid_check_n=len(errors),subgrid_median_m=statistics.median(errors),subgrid_max_m=max(errors),
                    note='Leave out 5 minute midpoints of a 10 minute grid. Not an estimate of orbit truth accuracy.')
    def write(self):
        j=self.validate()
        print('SP3',len(self.gps),'GPS SVs',j['subgrid_check_n'],'check max(m)',j['subgrid_max_m'])
        suffix=self.start.strftime('%Y%m%d')
        (ROOT/'记录'/('星历自检-'+suffix+'.json')).write_text(json.dumps(j,ensure_ascii=False,indent=2),encoding='utf-8')
        out=ROOT/'工具'/('GPS-'+suffix+'.csv')
        with out.open('w',newline='',encoding='ascii') as f:
            w=csv.writer(f)
            w.writerow(['prn','ut_s','x_e_m','y_e_m','z_e_m','vx_e_mps','vy_e_mps','vz_e_mps'])
            for p in self.gps:
                r,v=self.state(p,self.ut)
                assert 24e6<norm(r)<29e6
                w.writerow([p,int(self.ut),*r,*v])
        print(out)
if __name__=='__main__':
    for t in PRODUCTS:GFZ(t).write()
