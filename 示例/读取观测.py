"""第一课。只读观测，按到达时间截断，检查首张有效图像。"""
from pathlib import Path
from collections import Counter
import argparse, math, sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '工具'))
from observation_stream import SOLVED, RAW, events, pixels

def latest():
    root = ROOT/'数据/环境接口'
    candidates = []
    if root.is_dir():
        for p in root.iterdir():
            if (p.name.startswith('KSP-RO.VLEO_Principia_') and '_标准' in p.name
                    and p.is_dir() and p.resolve() == p and (p/'观测').is_dir()
                    and (p/'观测').resolve() == p/'观测' and (p/'观测/camera.csv').is_file()):
                candidates.append(p/'观测')
    if not candidates:
        raise ValueError('还没有标准观测。请在「记录与导出」中选择已完成的标准航次，勾选合成相机读数再导出。')
    return max(candidates, key=lambda p: ((p/'camera.csv').stat().st_mtime_ns, p.parent.name))

def read(folder, until):
    if not math.isfinite(until):
        raise ValueError('截止时间必须是有限秒数。')
    print('航次  '+folder.parent.name)
    print('观测表中的截止时刻  {:.3f} s'.format(until))
    print('按 arrival_s 统计已到达的行，含无效状态行。')
    first = None
    for label,channels in [('解算或汇总',SOLVED), ('原始测量',RAW)]:
        n = Counter()
        for t,sensor,row in events(folder,until=until,channels=channels):
            n[sensor] += 1
            if sensor=='camera' and first is None and row.get('valid')=='1' and row.get('file'):
                first = (t,row)
        print(label+'  '+'  '.join(f'{k}={n[k]}' for k in channels))
    if first is None:
        print('截止此刻没有已交付的有效像素帧。请检查导出选项、有效标志和时间范围。')
        return
    arrived,row=first
    dn=pixels(folder,row)
    h,w=dn.shape
    print(f"首张有效帧  {row['file']}   到达 {arrived:.6f} s")
    print(f'大小  {w} × {h}   存储类型 {dn.dtype}   有效位数 {row["bits"]}')
    print(f'像素  u={w//2}  v={h//2}  数字读数 {dn[h//2,w//2]} DN')
    print('同一传感器的两种输出共享数据来源。具体定义请查开始使用.html 中的标准接口。')

if __name__ == '__main__':
    parser=argparse.ArgumentParser(description='读取随包观测表。留空时选择最近生成的标准观测。')
    parser.add_argument('folder',type=Path,nargs='?',help='某次导出的观测子目录')
    parser.add_argument('--until',type=float,default=58.0,help='使用观测表时间，含截止时刻')
    a=parser.parse_args()
    try:
        read(a.folder.resolve(strict=True) if a.folder else latest(),a.until)
    except (ValueError,OSError,KeyError,RuntimeError) as e:
        print('未读完。',e)
        sys.exit(1)
