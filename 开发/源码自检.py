"""Self-check for the engine sources. Pure Python, no network, no game process."""
import argparse, csv, hashlib, json, math, sys, tempfile
from collections import Counter
from pathlib import Path,PurePosixPath
ROOT=Path(__file__).resolve().parents[1]
HERE=ROOT/'工具'
sys.path.insert(0,str(HERE))
from gnss_plan13 import Tracking
from observation_stream import HEADERS,events

def require(ok,msg):
    if not ok:
        raise ValueError(msg)

def ini(name):
    result={}
    for raw in (ROOT/'配置'/name).read_text('utf-8-sig').splitlines():
        row=raw.strip()
        if not row or row.startswith('#'):
            continue
        key,value=map(str.strip,row.split('=',1))
        require(key not in result,'duplicate key '+key)
        vector=[float(x) for x in value.split(',')]
        require(all(map(math.isfinite,vector)),key)
        result[key]=vector[0] if len(vector)==1 else vector
    return result

def smoke():
    for p in [*HERE.glob('*.py'),*(ROOT/'控制器').glob('*.py'),*(ROOT/'示例').glob('*.py')]:
        compile(p.read_text('utf-8-sig'),p.name,'exec')
    cfg=ini('physics.ini')
    camera=ini('camera.ini')
    require(not cfg.keys()&camera.keys() and len(cfg)+len(camera)==279,'configuration family count')
    plan=Tracking.from_config(cfg)
    require(plan.contract,'GNSS schedule differs from the standard preset')
    slots=[k/50 for k in range(6001) if plan.permits(k)]
    require(slots==[0,5,10,15,20,25,30,90,95,100,105,110,115,120],'acquisition list')
    with tempfile.TemporaryDirectory(prefix='readback-',dir=ROOT) as folder:
        obs=Path(folder)/'观测'
        obs.mkdir()
        path=obs/'gnss_PVT.csv'
        with path.open('w',encoding='utf-8',newline='') as f:
            f.write(HEADERS['gnss_PVT']+'\n')
            w=csv.writer(f)
            for i,t in enumerate((-20,-15,-10,-5,0,60,65,70)):
                w.writerow([i,t,t+.2,9,1,*([0]*9)])
        def replay(t):
            return [int(row['epoch_id']) for _,_,row in events(obs,until=t,channels=['gnss_PVT'])]
        require(replay(58)==list(range(5)) and replay(60)==list(range(5)) and replay(60.2)==list(range(6)),'arrival cutoff')
    counts=Counter(f.suffix for f in HERE.rglob('*') if f.is_file())
    print('PASS  279 个配置项，GNSS 两端点与 11 次停测，按到达时间截断的合成示例。')
    print('仅检查源码和接口行为。未启动游戏，也未验证物理精度。')

def verify(root,group):
    hashes=json.loads((ROOT/'开发/依赖清单.json').read_text('utf-8'))['groups'][group]
    failed=[]
    root=root.resolve(strict=True)
    for name,h in hashes.items():
        rel=PurePosixPath(name)
        p=root/rel
        require(not rel.is_absolute() and '..' not in rel.parts and p.resolve().is_relative_to(root) and ':' not in name and '\\' not in name, name)
        if not p.is_file():
            failed.append('缺少 '+name)
            continue
        with p.open('rb') as f:
            actual=hashlib.file_digest(f,'sha256').hexdigest()
        if actual!=h:
            failed.append('内容有别 '+name)
    print(group,'匹配',len(hashes)-len(failed),'/',len(hashes))
    for line in failed[:24]:
        print(line)
    if failed:
        print('差异只说明与参考环境有别，需单独验证兼容性。')
        return False
    return True

if __name__=='__main__':
    cli=argparse.ArgumentParser(description='默认只做引擎源码自检。依赖核对只读取本地文件。')
    cli.add_argument('--root',type=Path,help='个人准备的宿主父目录，其中包括 KSP-RO')
    cli.add_argument('--group',choices=['managed','runtime','data','models','plugins','compiled','portable'],default='managed')
    args=cli.parse_args()
    smoke()
    if args.root and not verify(args.root,args.group):
        raise SystemExit(1)
