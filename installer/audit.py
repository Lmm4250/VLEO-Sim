"""Read-only integrity check. Standard library only, no downloads or game execution."""
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
import argparse, gzip, hashlib, json, re, zipfile
HERE=Path(__file__).resolve().parent
def need(ok,reason):
    if not ok:
        raise ValueError(reason)
def sha(p):
    with p.open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--assets',type=Path,help='Directory containing eight original Release ZIP files')
    ap.add_argument('--install',type=Path,help='Fresh complete installation before the first flight')
    opt=ap.parse_args()
    rows=gzip.decompress((HERE/'catalog.tsv.gz').read_bytes()).decode('utf-8').splitlines()
    tag=rows[0].split('\t')
    need(tag[:3]==['V','13','v13.0.0'],'Release tag mismatch')
    packages={};own={};files={};stock=set();built={}
    feed=json.loads((HERE/'sources.json').read_text('utf8'))
    ext={r['sha256']:r for r in feed}
    need(len(ext)==len(feed)==115,'Upstream list')
    for line in rows[1:]:
        v=line.split('\t')
        if v[0]=='D':
            continue
        typ,key,size,name=v[:4];size=int(size)
        path=PurePosixPath(name)
        need(re.fullmatch(r'[a-f0-9]{64}',key) and size>=0,'Invalid checksum')
        need(not path.is_absolute() and path.as_posix()==name and '..' not in path.parts and not set(':\\')&set(name),name)
        if typ in ('A','N'):
            need(key not in packages and len(path.parts)==1,name)
            packages[key]=(name,size)
            if v[4]=='@':
                need(size<2**31 and name.startswith('VLEO-13-'),name)
                own[name]=key
            else:
                r=ext[key]
                need((r['file'],r['size'],r['urls'])==(name,size,v[4:]),name)
                for url in v[4:]:
                    p=urlsplit(url)
                    need(p.scheme=='https' and p.hostname and not p.username and not p.password and not p.fragment,name)
        else:
            need(typ=='F' and name not in files,name)
            source=v[4]
            files[name]=(key,size,source)
            if source=='-':
                need(name.startswith('KSP-RO/'),name)
                stock.add(name)
            elif source=='+':
                built[name]=key
            else:
                need(source in packages and int(v[5])>=0,name)
    need([len(files),len(stock),len(packages)]==[int(n)for n in tag[3:]],'Header counts')
    need(len(files)==len({n.casefold()for n in files})==25015 and len(own)==8 and len(stock)==3935,'Inventory mismatch')
    native=json.loads((HERE/'native.json').read_text('utf8'))
    need(native['outputs']==built and len(built)==75,'Build output list')
    for f in native['inputs'].values():
        need(ext[f['hash']]['urls']==[f['link']]and ext[f['hash']]['size']==f['size'],'Native source')
    listing={n:h for h,n in (l.split('  ',1)for l in (HERE/'release-assets.sha256').read_text('ascii').splitlines())}
    need(own==listing,'Release list')
    if opt.assets:
        for name,h in own.items():
            p=opt.assets/name
            need(not p.is_symlink() and sha(p)==h,name)
            with zipfile.ZipFile(p) as z:
                used={n for n,(_,_,source) in files.items()if source==h}
                need(set(z.namelist())==used and len(used)==len(z.infolist()) and not used&stock,name)
                need(not any(n.startswith(('KSP-RO/KSP_x64_Data/','KSP-RO/MonoBleedingEdge/','KSP-RO/GameData/Squad/','KSP-RO/GameData/SquadExpansion/','KSP-RO/saves/'))or n=='KSP-RO/KSP_x64.exe' for n in used),name)
        print('PASS 8 release assets, no host paths')
    if opt.install:
        root=opt.install.resolve(strict=True)
        for n,(h,size,src)in files.items():
            f=root/n
            need(f.resolve()==f and f.stat().st_size==size and sha(f)==h,n)
        print('PASS installed tree')
    print('PASS',tag[2],len(files),'files,', len(stock),'local host files,',len(packages),'inputs,',len(built),'native outputs')
if __name__=='__main__':
    main()
