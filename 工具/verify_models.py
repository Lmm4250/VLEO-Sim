"""Read a local configuration with duplicate and finite-number checks."""
from pathlib import Path
import numpy as np
HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
def config(f=ROOT/"配置/physics.ini"):
    d={}
    for line in f.read_text(encoding='utf-8-sig').splitlines():
        if not line.strip() or line.lstrip().startswith('#'):continue
        k,v=line.split('=')
        a=[float(x) for x in v.split(',')]
        assert k.strip() not in d and np.isfinite(a).all(),k
        d[k.strip()]=a[0] if len(a)==1 else a
    return d
