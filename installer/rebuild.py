"""Local, fixed-input rebuild. No network, system installation or shell required.

The installer checks every input, this worker checks them again. Only the declared outputs
are ever copied into the final tree. Scratch is an installer-created private temporary path.
"""
from pathlib import Path, PurePosixPath
from contextlib import ExitStack
import json, hashlib, sys, subprocess, tempfile, shutil, os, re, zipfile

HERE=Path(__file__).resolve().parent
def sh(p):
    with open(p,'rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()
def checked(root, name):
    t=PurePosixPath(name)
    if not t.parts or t.is_absolute() or t.as_posix()!=name or '..' in t.parts or re.search(r'[\\:<>"?*|\x00-\x1f]',name):
        raise ValueError('Invalid relative path')
    if any(x.rstrip(' .')!=x or re.match(r'^(nul|prn|aux|con|com\d|lpt\d)(\.|$)',x,re.I)for x in t.parts):
        raise ValueError('Invalid Windows component')
    p=root.joinpath(*t.parts)
    if not p.resolve().is_relative_to(root) or p.resolve()!=p:
        raise ValueError('Invalid output location')
    p.parent.mkdir(parents=True,exist_ok=True)
    return p
def extract(z,src,dst):
    e=z.getinfo(src)
    if e.is_dir() or e.file_size>200*1024**2 or e.external_attr>>28==10:
        raise ValueError('Archive member rejected')
    with z.open(e) as s,dst.open('xb')as d:
        shutil.copyfileobj(s,d,1024**2)
def toolchain(z,root):
    n=0
    for item in z.infolist():
        f=item.filename
        if item.is_dir() or not f.startswith('mingw64/'):
            continue
        if f.startswith(('mingw64/share/doc/','mingw64/share/man/','mingw64/share/locale/','mingw64/share/info/')):
            continue
        if n>45000:
            raise ValueError('Unexpected archive structure')
        extract(z,f,checked(root,f));n+=1
    for exe in ('gcc.exe','gfortran.exe'):
        if not (root/'mingw64/bin'/exe).is_file():
            raise ValueError('Missing '+exe)
    return root/'mingw64/bin'
def msis(root,tools,arch):
    root.mkdir(parents=True,exist_ok=True)
    names='msis_constants msis_utils msis_init msis_gfn msis_tfn msis_dfn msis_calc msis_gtd8d'.split()
    with zipfile.ZipFile(arch) as z:
        for n in names:
            name=n+'.F90'
            (root/name).write_bytes(z.read(name))
    env=dict(os.environ,SOURCE_DATE_EPOCH='1797534064',TEMP='.',TMP='.',TMPDIR='.',PATH=str(tools)+os.pathsep+os.environ['SystemRoot']+r'\System32')
    def run(args):
        subprocess.run([str(tools/'gfortran.exe'),'-cpp','-O3','-DDBLE','-ffree-line-length-none','-save-temps=obj','-static','-static-libgcc','-static-libgfortran',*args],cwd=root,env=env,check=True)
    run(['-c']+[n+'.F90'for n in names])
    run(['-shared','-Wl,--export-all-symbols']+[n+'.o'for n in names]+['-o','nrlmsis21.dll'])
    return root/'nrlmsis21.dll'

def build_home(work):
    # GCC's Windows linker does not consistently accept non-ASCII or long tool paths.
    # The selected game path is never changed. Prefer a sibling under the same scratch area.
    options=[work,Path(work.anchor),*work.parents]
    for parent in options:
        name=str(parent)
        if len(name)>58 or not name.isascii() or re.search(r'[&!%()\[\] ]',name):
            continue
        try:
            return tempfile.TemporaryDirectory(prefix='VLEO-cc-',dir=parent)
        except OSError:
            continue
    raise OSError('No writable short ASCII path on the target drive for the temporary compiler.')

def compile_all(work,host,bins,cfg,out,lib,scratch):
    with build_home(work) as home:
        base=Path(home).resolve(strict=True)
        if (not base.name.startswith('VLEO-cc-') or base.anchor.lower()!=work.anchor.lower()
                or base!=Path(home) or not base.parent in (work,*work.parents)):
            raise OSError('Temporary compiler location invalid')
        with zipfile.ZipFile(bins['WinLibs'])as z:
            tools=toolchain(z,base)
        print('MSIS',flush=True)
        m=msis(work/'msis',tools,bins['MSIS21'])
        shutil.copyfile(m,checked(out,'KSP-RO/nrlmsis21.dll'))
        print('BRIDGES',flush=True)
        subprocess.run([sys.executable,'-I','-B','-X','utf8',str(host/'工具/build_native.py'),
                        '--deps',str(lib),'--work',str(scratch),'--out',str(out),
                        '--bin',str(tools),'--igrf',str(bins['IGRF14'])],cwd=work,check=True)

def main():
    if len(sys.argv)!=4:
        raise SystemExit('Usage: rebuild.py INSTALL_ROOT PRIVATE_INPUT_LIST EMPTY_WORKDIR')
    host=Path(sys.argv[1]).resolve(strict=True)
    work=Path(sys.argv[3]).resolve(strict=True)
    if list(work.iterdir()) or host.is_relative_to(work) or work.is_relative_to(host):
        raise ValueError('Empty, separate workspace required')
    # Inputs are paths selected by the installer. No user-supplied command strings are read.
    paths={k:Path(v)for k,v in (line.split('\t',1)for line in Path(sys.argv[2]).read_text('utf-8-sig').splitlines())}
    cfg=json.loads((HERE/'native.json').read_text('utf-8'))
    bins={}
    inputs=cfg['inputs']
    for key,row in inputs.items():
        p=paths[key]
        if p.stat().st_size!=row['size'] or sh(p)!=row['hash']:
            raise ValueError('Integrity mismatch '+key)
        bins[key]=p
    out=work/'out';out.mkdir()
    lib=work/'ext';lib.mkdir()
    scratch=work/'tmp';scratch.mkdir()
    # Keep compiler subprocesses independent of the user's development environment.
    for key in tuple(os.environ):
        if key.upper() in ('CPATH','GCC_EXEC_PREFIX','COMPILER_PATH','LIBRARY_PATH','GFORTRAN_UNBUFFERED_ALL','GFORTRAN_STDIN_UNIT','GFORTRAN_STDOUT_UNIT','GFORTRAN_STDERR_UNIT','SOURCE_DATE_EPOCH','C_INCLUDE_PATH','CPLUS_INCLUDE_PATH','GFORTRAN_TMPDIR','PYTHONHOME','PYTHONPATH'):
            del os.environ[key]
    os.environ.update(TEMP=str(scratch),TMP=str(scratch),TMPDIR=str(scratch),PATH=os.path.join(os.environ['SystemRoot'],'System32'))
    print('TOOLCHAIN',flush=True)
    with ExitStack()as files:
        opened={}
        for key,source,target,category in cfg['take']:
            if key not in opened:
                opened[key]=files.enter_context(zipfile.ZipFile(bins[key]))
            extract(opened[key],source,checked(lib if category=='source' else out,target))
    compile_all(work,host,bins,cfg,out,lib,scratch)
    for name,h in cfg['outputs'].items():
        if sh(checked(out,name))!=h:
            raise ValueError('Built output differs from reference: '+name)
    print('VERIFIED',len(cfg['outputs']),flush=True)
if __name__=='__main__':
    main()
