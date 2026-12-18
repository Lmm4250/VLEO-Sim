"""Local 2U control panel. No network except loopback and the selected WMS prefetch."""
from operations import *
import tkinter as tk
from tkinter import ttk,messagebox
from tkinter.font import Font
import queue,threading,webbrowser,ctypes,urllib.request,traceback
import station
BG='#0a111b';PANEL='#111e2b';FIELD='#1b3042';INK='#eaf4fc';DIM='#9fb4c4';SEA='#64e3c3';WARN='#ffbd7d';BLUE='#6eb9f0'
TABS=['轨道与地面','卫星与环境','记录与导出']
DESK_GUIDE=ROOT/'说明/游戏内物理台.html'
def general_reason(meta):
 # The station owns eligibility. Explain omissions without widening the filter.
 reasons=[]
 if float(meta.get('span_s',0))<99.998:reasons.append('记录不足 100 秒')
 if meta.get('environment_version')=='13' and meta.get('contract_gap')!='True':
  reasons.append('GNSS 时序不符')
 if meta.get('fault_injection')!='False' or (meta.get('ro')=='True' and meta.get('testflight')!='disabled'):
  reasons.append('未确认关闭故障')
 return '、'.join(reasons) or '未满足标准条件'

class Window:
 def __init__(self,root,test=False):
  self.root=root;self.test=test;self.values={};self.widgets={};self.jobs={};self.mail=queue.SimpleQueue()
  root.title('地球仿真  /  VLEO-01    ·    Kerbal Space Program')
  root.configure(bg=BG);root.withdraw()
  self.s=min(1.5,(root.winfo_screenwidth()-36)/1040,(root.winfo_screenheight()-102)/705,max(1,root.winfo_fpixels('1i')/96))
  self.s=max(.73,self.s);p=self.p
  self.font='Microsoft YaHei UI'
  w,h=p(1040),p(705)
  root.geometry(f'{w}x{h}+{max(0,(root.winfo_screenwidth()-w)//2)}+{max(0,(root.winfo_screenheight()-h-48)//2)}')
  root.resizable(False,False)
  style=ttk.Style();style.theme_use('clam')
  style.configure('TCombobox',fieldbackground=FIELD,foreground=INK,background=FIELD,bordercolor='#2b4354',
    arrowcolor=SEA,lightcolor=FIELD,darkcolor=FIELD,insertcolor=INK,padding=(p(7),0,0,0),arrowsize=p(14))
  style.map('TCombobox',fieldbackground=[('readonly',FIELD)],foreground=[('readonly',INK)],selectbackground=[('readonly',FIELD)],selectforeground=[('readonly',INK)])
  root.option_add('*TCombobox*Listbox.font',self.ft(14))
  self.word(root,'VLEO   13',30,21,122,40,19,SEA,True,BG)
  self.word(root,'地球低轨仿真',154,16,235,48,26,INK,True,BG)
  self.word(root,'RO   /   RSS   +   Principia      ·      2U    3.2 kg    /    20 × 10 × 10 cm',418,23,585,36,15,DIM,False,BG,'e')
  self.tabs=[];self.pages=[]
  for j,name in enumerate(TABS):
   self.tabs.append(self.button(root,name,30+201*j,85,192,41,lambda i=j:self.tab(i)))
   self.pages.append(self.panel(root,30,137,608,454))
  self.sidebar=self.panel(root,655,85,355,506)
  self.word(self.sidebar,'地面轨迹预览',19,10,202,35,16,INK,True)
  self.info=self.word(self.sidebar,'',182,11,154,34,12,SEA,False,PANEL,'e')
  self.map=tk.Canvas(self.sidebar,bg='#0b1622',highlightthickness=0)
  self.place(self.map,18,56,319,171)
  self.summary=self.word(self.sidebar,'',18,237,320,128,14,INK)
  self.summary.configure(justify='left')
  self.note=self.word(self.sidebar,'',18,369,320,78,13,DIM)
  self.note.configure(justify='left',wraplength=p(312))
  self.cache=self.word(self.sidebar,'',18,459,322,33,13,SEA)
  self.status=self.word(root,'',30,593,608,45,13,DIM,False,BG)
  self.status.configure(justify='left',wraplength=p(604))
  self.button(root,'物理台说明',655,597,79,37,lambda:self.open(DESK_GUIDE))
  desk=self.values['desk']=tk.BooleanVar(master=root,value=True)
  self.widgets['desk']=self.place(tk.Checkbutton(root,text='入轨前打开物理台',variable=desk,fg=SEA,
    activebackground='#20473f',activeforeground=INK,font=self.ft(15,True),cursor='hand2',
    selectcolor=FIELD,bd=0,highlightthickness=0,relief='flat',padx=p(2)),748,597,262,37)
  self.button(root,'使用指南',30,640,130,44,lambda:self.open(ROOT/'开始使用.html'))
  self.button(root,'游戏主菜单',174,640,140,44,lambda:self.launch(True))
  self.button(root,'遥测地面站',328,640,164,44,self.station)
  self.flight=self.button(root,'启动 2U 飞行   →',748,640,262,44,self.launch,accent=True)
  self.button(root,'火箭沙盒  ·  航天中心',506,640,228,44,lambda:self.launch('rocket'))
  self.orbit();self.physical();self.results();self.tab(0)
  self.update_cache()
  for key,v in self.values.items():
   if key not in ('mode','run','camera','desk'):v.trace_add('write',self.change)
  desk.trace_add('write',self.desk_changed)
  self.change()
  self.desk_changed()
  if not test:
   root.after(500,self.poll)
   root.deiconify()
 def p(self,v):return int(round(v*self.s))
 def ft(self,n,bold=False):return(self.font,-self.p(n),'bold'if bold else 'normal')
 def place(self,o,x,y,w,h):
  o.place(x=self.p(x),y=self.p(y),width=self.p(w),height=self.p(h));return o
 def panel(self,parent,*rect):return self.place(tk.Frame(parent,bg=PANEL),*rect)
 def word(self,page,label,x,y,w,h,n=14,fg=DIM,bold=False,bg=PANEL,anchor='w'):
  return self.place(tk.Label(page,text=label,bg=bg,fg=fg,font=self.ft(n,bold),anchor=anchor,bd=0,padx=0,pady=0),x,y,w,h)
 def button(self,page,label,x,y,w,h,action,accent=False):
  bg,fg=(SEA,BG)if accent else (FIELD,INK)
  b=tk.Button(page,text=label,command=action,bg=bg,fg=fg,font=self.ft(15 if h>=40 else 14,accent),cursor='hand2',bd=0,relief='flat',highlightthickness=0,padx=0,pady=0,activebackground='#9bf9da',activeforeground=BG)
  return self.place(b,x,y,w,h)
 def field(self,page,k,name,x,y,w,value):
  self.word(page,name,x,y,w,24)
  if isinstance(value,dict):
   v=tk.StringVar(value=next(iter(value)))
   a=ttk.Combobox(page,textvariable=v,values=list(value),state='readonly',font=self.ft(14));a.bind('<<ComboboxSelected>>',lambda e:a.selection_clear())
   a.bind('<MouseWheel>',lambda e:'break')
  else:
   v=tk.StringVar(value=value)
   a=tk.Entry(page,textvariable=v,fg=INK,bg=FIELD,insertbackground=SEA,font=self.ft(16),relief='flat',bd=0,highlightthickness=self.p(1),highlightbackground='#2b4354',highlightcolor=SEA,justify='center')
  self.values[k]=v;self.widgets[k]=self.place(a,x,y+29,w,35);return a
 def flag(self,page,k,name,x,y,w,on):
  v=tk.BooleanVar(value=on);self.values[k]=v
  a=tk.Checkbutton(page,text=name,variable=v,selectcolor=FIELD,bg=PANEL,fg=INK,activebackground=PANEL,activeforeground=SEA,font=self.ft(14),anchor='w',relief='flat',bd=0,highlightthickness=0,padx=0)
  self.widgets[k]=self.place(a,x,y,w,33)
 def desk_changed(self,*_):
  desk=self.values['desk'].get()
  self.widgets['desk'].configure(bg='#163731' if desk else FIELD,fg=SEA if desk else INK)
  self.flight.configure(text='启动 2U 飞行   →' if desk else '启动 2U 基准飞行   →')
  self.say(('在游戏内确认后入轨，可载入上次保存的预设。取消勾选直接使用基准参数。' if desk else
            '2U 将按基准参数直接入轨，不载入用户预设。')+
           '\n飞行中按 Alt+P 查看遥测、保存下次预设。2U 入轨稳定 40 秒后开始记录。')
 def tab(self,i):
  for j,b in enumerate(self.tabs):
   b.configure(bg=('#213e4d' if j==i else BG),fg=(SEA if j==i else DIM))
  for j,page in enumerate(self.pages):
   if j!=i:page.place_forget()
  self.place(self.pages[i],30,137,608,454)
  if i==2:self.refresh()
 def preset(self,h,a,i):
  for k,v in [('km',h),('apo',a),('inc',i)]:self.values[k].set(v)
  if min(i,180-i)<36.05:self.values['region'].set('维多利亚湖')
 def orbit(self):
  o=self.pages[0]
  self.word(o,'统一仿真环境',20,14,206,22,13)
  self.word(o,'RO   /   真实地球沙盒',20,42,206,36,16,SEA,True)
  self.field(o,'epoch','情景历元   ·   2024 年 UTC 12 时',242,14,346,EPOCHS)
  for j,(name,h,a,i)in enumerate([('150  /  赤道',150,150,0),('225  /  51.6°',225,225,51.6),('225  /  极轨',225,225,90),('150 × 300',150,300,51.6)]):
   self.button(o,name,20+144*j,96,135,33,lambda h=h,a=a,i=i:self.preset(h,a,i))
  for j,(k,label,value)in enumerate([('km','近地点   km',225),('apo','远地点   km',225),('inc','倾角   °',51.6),('seconds','记录时长   s',120)]):
   self.field(o,k,label,20+144*j,145,135,value)
  self.field(o,'region','经过区域',20,227,232,SITES)
  self.field(o,'lat','地心纬度   °N',268,227,152,36.05)
  self.field(o,'lon','经度   °E',436,227,152,-5.45)
  self.flag(o,'down','降轨经过',20,300,139,False)
  self.flag(o,'nadir','自动进入对地镜头',176,300,218,True)
  self.flag(o,'gps','加载 GPS 星座',414,300,173,True)
  self.field(o,'detail','地表图层   ·   高清缓存共用 6 GiB，上限每次 256 MiB',20,342,372,DETAIL)
  self.button(o,'提前缓存此航段',408,371,180,35,self.prefetch)
  self.word(o,'按需模式在启动时通过联网获取公开图块。离线使用全球底图和本地缓存。',20,414,572,30,13)
 def physical(self):
  o=self.pages[1]
  self.field(o,'aero','中性稀薄气动',20,16,253,AEROS)
  self.field(o,'control','姿态控制',289,16,299,CONTROLS)
  self.field(o,'torque','单轴最大力矩   mN·m',20,103,269,1)
  self.field(o,'capacity','单轴动量容量   mN·m·s',305,103,283,3)
  self.field(o,'fill','初始 Y 轮占用   −100 至 100 %',20,190,269,0)
  self.field(o,'rod','磁偶极矩上限   0 至 0.2 A·m²',305,190,283,.2)
  self.field(o,'seed','可复现噪声种子',20,269,269,20240509)
  self.field(o,'atmosphere','大气温度与组分',305,269,283,ATMOS)
  self.button(o,'游戏内物理台说明',20,349,178,35,lambda:self.open(DESK_GUIDE))
  self.button(o,'物理量速查',214,349,178,35,lambda:self.open(ROOT/'说明/物理量速查.html'))
  self.button(o,'本机控制说明',408,349,180,35,lambda:self.open(ROOT/'说明/本机控制.html'))
  self.word(o,'传感器、执行器、材料与热学参数为开发假设，可在游戏内物理台调整。',20,393,572,25,13)
  self.word(o,'选本机闭环才会执行「控制器 / 本机控制器.py」。仅使用可信本地代码。',20,417,572,25,13)
 def results(self):
  o=self.pages[2]
  self.select=self.field(o,'run','已完成的 GPS 航次',20,15,456,{'暂无':0})
  self.run_count=self.word(o,'',230,15,246,24,13,SEA,False,PANEL,'e')
  self.button(o,'刷新',492,44,96,35,self.refresh)
  self.field(o,'mode','输出时段',20,91,353,{'标准窗口   ·   符合标准条件的航次':True,'通用时段   ·   全部可导出航次':False})
  self.flag(o,'camera','合成相机读数',398,121,190,True)
  self.run_hint=self.word(o,'',20,164,568,48,13,INK)
  self.run_hint.configure(justify='left',wraplength=self.p(562))
  self.word(o,'观测与评分分开保存。通用模式保留全程，相机最多 120 帧或 256 MiB。',20,215,568,25,13)
  self.export_button=self.button(o,'导出所选记录',20,252,270,43,self.export,True)
  self.export_button.configure(disabledforeground=DIM)
  self.button(o,'打开导出目录',306,252,282,43,lambda:self.open(ROOT/'数据/环境接口'))
  self.button(o,'RO 游戏原始记录',20,314,270,38,lambda:self.open(ROOT/'KSP-RO/OrbitData'))
  self.button(o,'本机闭环记录',306,314,282,38,lambda:self.open(ROOT/'数据/在线控制'))
  self.button(o,'相机样例',20,368,270,38,self.example)
  self.button(o,'标准接口说明',306,368,282,38,lambda:self.open(ROOT/'说明/标准接口.html'))
  self.word(o,'保持 1 倍物理时间和当前载具，录完无需退出游戏就能刷新。',20,415,570,26,13)
  self.values['mode'].trace_add('write',lambda *_:self.refresh())
  self.values['run'].trace_add('write',self.run_changed)
 def refresh(self):
  contract=self.values['mode'].get().startswith('标准')
  available=station.eligible(False);eligible=station.eligible(True)
  self.contract_keys={row[1] for row in eligible}
  self.records={row[1]:row[3] for row in [*available,*eligible]}
  self.latest=available[0][1] if available else None
  self.run_count.config(text=f'标准可用  {len(eligible)}     仅通用  {len(self.records.keys()-self.contract_keys)}')
  rs=eligible if contract else available
  last=getattr(self,'entries',{}).get(self.values['run'].get())
  self.entries={}
  font=Font(font=self.select['font'])
  for index,(modified,key,path,meta) in enumerate(rs,1):
   date=dt.datetime.fromtimestamp(modified).strftime('%m-%d %H:%M:%S')
   h=meta['demo_km']+('×'+meta['apo_km'] if meta['demo_km']!=meta.get('apo_km',meta['demo_km']) else '')
   mode='闭环' if meta.get('pilot')=='True' else 'RO'
   if meta.get('stop_reason')=='lap':mode+=' 整圈'
   mode+=' 标准可用' if key in self.contract_keys else ' 仅通用'
   span=float(meta.get('span_s',0))
   duration='<100 s' if 99.5<=span<99.998 else f'{span:.0f} s'
   details=[f"{h} km",meta.get('inc','—')+'°']
   # Keep identity and eligibility readable even with high-precision elements.
   while True:
    name='   '.join([date,*details,duration,mode])
    if name in self.entries:name+='   #'+str(index)
    if not details or font.measure(name)<=self.p(416):break
    details.pop()
   self.entries[name]=key
  opts=list(self.entries)or['没有合格的标准记录，可切换通用时段' if contract else '没有可导出的记录']
  self.select.configure(values=opts)
  # Switching to the full list reveals its latest flight instead of quietly
  # retaining an older eligible flight from the filtered view.
  if not contract and getattr(self,'filtered',False) and self.latest not in self.contract_keys:last=self.latest
  self.filtered=contract
  self.values['run'].set(next((n for n,key in self.entries.items()if key==last),opts[0]))
 def run_changed(self,*_):
  key=self.entries.get(self.values['run'].get())
  self.export_button.configure(state='normal' if key else 'disabled',bg=SEA if key else FIELD)
  rule='v13 标准导出须满 100 秒。GNSS 每 5 秒采样，第 30 至 90 秒间停测，保留端点。'
  hidden=self.filtered and self.latest and self.latest not in self.contract_keys
  general=self.latest if hidden else key
  if not general:
   text='请加载 GPS 星座，完成记录后点击刷新。\n'+rule;color=DIM
  elif general not in self.contract_keys:
   meta=self.records[general]
   who=('最新' if hidden else '所选')+('整圈' if meta.get('stop_reason')=='lap' else '')+'航次'
   reason=general_reason(meta)
   if hidden and '、' in reason:reason=reason.split('、',1)[0]+'等'
   text=who+'仅通用  ·  '+reason
   if hidden:text+='。切换「通用时段」查看该航次。'
   text+='\n'+rule;color=WARN
  else:
   lap=self.records[key].get('stop_reason')=='lap'
   text='标准可用  ·  '+('整圈航次也可导出标准窗口。' if lap else '导出到本地，不启动研究。')
   text+='\n标准格式取连续记录的前 100 秒，以第 30 秒为零点。';color=SEA
  self.run_hint.configure(text=text,fg=color)
 def plan(self):
  v={k:t.get()for k,t in self.values.items()if k not in ('mode','run','camera','desk')}
  for k,d in [('region',SITES),('epoch',EPOCHS),('aero',AEROS),('atmosphere',ATMOS),('detail',DETAIL)]:v[k]=d[v[k]]
  if v['region']!='custom':v.update(lat=0,lon=0)
  return Plan(**v)
 def change(self,*_):
  custom=self.values['region'].get()=='自选经纬度'
  reg=SITES.get(self.values['region'].get())
  if not custom and getattr(self,'last_site','')!=reg:
   self.last_site=reg
   la,lo={'strait':(36.05,-5.45),'lake':(0,32.5),'node':(0,0)}[reg]
   self.values['lat'].set(la);self.values['lon'].set(lo)
  self.last_site=reg
  for k in ('lat','lon'):
   self.widgets[k].configure(state='normal'if custom else'disabled',disabledbackground='#132333',disabledforeground='#758999')
  self.map.delete('all')
  try:m=self.plan()
  except (KeyError,ValueError)as e:
   self.note.config(text=str(e),fg=WARN);self.summary.config(text='请检查输入后再启动。');self.info.config(text='');return
  self.draw(m)
  lat,lon,h=m.geometry(54);speed=math.sqrt(MU*(2/(R+1000*h)-1/(R+500*(m.apo+m.km))))/1000
  peri=math.tau*math.sqrt((R+500*(m.apo+m.km))**3/MU)/60
  self.info.config(text=f'两体示意   /   {peri:.1f} min')
  ell=h-(to_rss(h,lat)-h)
  self.summary.config(text=f'约第 54 秒      {lat:+.2f}° N     {lon:+.2f}° E\n球面高度        {h:.2f} km    /    {speed:.3f} km/s\n椭球高度        约 {ell:.2f} km\n升交点经度     {m.lan:.3f}°    /    相位 {m.phase:.3f}°')
  note='亮线为预计记录段，细线为一圈初始轨迹。\n高度按 RSS 球面输入。实际结果见遥测。'
  if m.seconds<100 or not m.gps:note='标准格式要求 GPS 星座和至少 100 秒的连续记录。'+('关闭星座时仅保留游戏原始遥测。' if not m.gps else '短记录可用通用导出。')
  elif m.km<160:note='最低点靠近 RSS 140 km 大气边界。大气密度随时空变化，长记录可能提前结束。'
  elif m.control==LIVE:note='已选择本机控制器。10 Hz 下发指令，图像按到达时刻交付。仿真可能比实时时钟慢。'
  self.note.config(text=note,fg=DIM if m.km>=160 and m.gps and m.seconds>=100 else WARN)
 def draw(self,m):
  q=self.p;c=self.map
  for x in range(19,314,47):c.create_line(q(x),q(15),q(x),q(153),fill='#203442')
  for y in [15,49,84,119,153]:c.create_line(q(19),q(y),q(301),q(y),fill='#345269' if y==84 else '#203442')
  for x,y,t in [(28,162,'180°W'),(161,162,'0°'),(293,162,'180°E'),(160,8,'90°N')]:c.create_text(q(x),q(y),text=t,font=self.ft(10),fill=DIM)
  def xy(t):
   la,lo,_=m.geometry(t);return q(19+(lo+180)*282/360),q(84-la*69/90)
  duration=math.tau*math.sqrt((R+500*(m.apo+m.km))**3/MU)
  for start,span,color,weight in [(0,duration,'#4282aa',1.5),(40,m.seconds,SEA,3)]:
   for j in range(221):
    x,y=xy(start+span*j/220)
    if j and abs(x-last[0])<q(150):c.create_line(*last,x,y,fill=color,width=max(1,q(weight)),capstyle='round')
    last=x,y
  x,y=xy(54);c.create_oval(x-q(4),y-q(4),x+q(4),y+q(4),fill=SEA,outline=INK)
 def update_cache(self):self.cache.config(text=f'局部高清   {used():.2f} / 6 GiB     ·     全球底图已就绪')
 def say(self,s,warn=False):self.status.config(text=s,fg=WARN if warn else DIM)
 def fail(self,e):
  self.say('操作未完成，请查看提示。',True)
  messagebox.showerror('地球仿真',str(e),parent=self.root)
 def guarded(self,fn):
  try:return fn()
  except Exception as e:self.fail(e)
 def open(self,p):
  if p.suffix=='.md':
   if not p.is_file():self.say('未找到说明文档 '+p.name,True);return
   return self.guarded(lambda:subprocess.Popen(['notepad.exe',str(p)]))
  return self.guarded(lambda:os.startfile(p))
 def example(self):
  files=sorted((ROOT/'数据/环境接口').glob('*/相机读数.html'),key=lambda p:p.stat().st_mtime)
  if files:self.open(files[-1])
  else:self.say('尚无相机导出。',True)
 def background(self,k,job):
  if k in self.jobs:self.say(k+'正在进行，请稍候。');return
  self.jobs[k]=True
  def worker():
   try:self.mail.put((k,job(),None))
   except Exception as e:self.mail.put((k,None,e))
  threading.Thread(target=worker,daemon=False).start()
 def poll(self):
  while not self.mail.empty():
   k,value,e=self.mail.get();self.jobs.pop(k,None)
   if e:self.fail(e);continue
   if k=='影像':
    self.update_cache();self.say('影像准备结束。'+value)
   if k=='飞行':
    message,p,menu,desk=value
    target='航天中心沙盒' if menu=='rocket' else '游戏主菜单' if menu else '2U 物理台' if desk else '2U 基准飞行'
    self.say('已启动 '+message.split('|')[0].strip()+'。正在载入'+target+'。'+
             ('\n请在游戏中确认设置后入轨。' if desk else ''))
    if not menu and p.detail>0:self.prefetch(p,True)
   if k=='导出':self.say('已导出到本地环境接口目录。');self.open(Path(value))
  self.root.after(600,self.poll)
 def launch(self,menu=False):
  p=Plan(epoch=EPOCHS[self.values['epoch'].get()]) if menu else self.guarded(self.plan)
  if p is None:return
  desk=bool(not menu and self.values['desk'].get())
  self.say('正在检查配置并启动游戏…'+('  请在游戏内物理台确认入轨。' if desk else ''))
  self.background('飞行',lambda:(start(p,menu,desk=desk),p,menu,desk))
 def prefetch(self,p=None,auto=False):
  p=p or self.guarded(self.plan)
  if p is None:return
  def job():
   log,proc=fetch(p);code=proc.wait()
   if code:raise RuntimeError('图层获取失败，请看 '+str(log))
   import ast
   d=ast.literal_eval(log.read_text(encoding='utf8').splitlines()[-1])
   return f"{d['reason']}，补充 {d.get('images',0)} 块，{d.get('added_MiB',0):.1f} MiB。"
  if not auto:self.say('正在按轨迹补充地表影像，已有缓存保持不变。')
  self.background('影像',job)
 def export(self):
  key=self.entries.get(self.values['run'].get())
  if not key:self.say('未选中已完成的记录。',True);return
  cmd=[str(PY),'-I','-B','-X','utf8',str(HERE/'observations.py'),'--run',key]
  if self.values['mode'].get().startswith('通用'):cmd+=['--all-times']
  if not self.values['camera'].get():cmd+=['--no-camera']
  self.say('正在生成读数并核对校验和，通常需要几十秒。')
  self.background('导出',lambda:run(cmd,3600).splitlines()[-1])
 def station(self):
  def go():
   url='http://127.0.0.1:5096/'
   try:
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url+'api/status',timeout=.35)as r:
     if json.loads(r.read(512)).get('server')!='vleo-openmct-v1':raise ValueError('本机地面站端口已被占用')
   except OSError:
    subprocess.Popen([str(PY),'-I','-B','-X','utf8',str(HERE/'station.py'),'--open'],cwd=ROOT,creationflags=subprocess.CREATE_NEW_CONSOLE)
    self.say('已打开地面站。关闭独立的地面站命令窗口即可停止。');return
   webbrowser.open(url)
  self.guarded(go)
def main():
 configure()
 try:ctypes.windll.shcore.SetProcessDpiAwareness(1)
 except Exception:pass
 root=tk.Tk();check_mode='--check'in sys.argv;app=Window(root,check_mode)
 if check_mode:
  root.update_idletasks();print('scale',app.s,root.winfo_screenwidth(),root.winfo_screenheight())
  for i in [2,1,0]:app.tab(i);root.update_idletasks()
  assert app.plan()==Plan(lat=0,lon=0)
  app.values['control'].set(LIVE);assert app.plan().control==LIVE
  app.values['control'].set(next(iter(CONTROLS)))
  app.preset(150,150,0);assert app.plan().region=='lake'
  assert set(app.entries.values())==set(x[1] for x in station.eligible(True))
  app.widgets['mode'].current(1);assert set(app.entries.values())==set(x[1] for x in station.eligible(False))
  app.widgets['mode'].current(0);assert set(app.entries.values())==set(x[1] for x in station.eligible(True))
  app.values['region'].set('自选经纬度');app.values['lat'].set('0');assert app.plan().inc==0
  print('run list',len(app.entries),'tree',len(root.winfo_children()))
  print('control OK');root.destroy()
 else:root.mainloop()
if __name__=='__main__':
 try:main()
 except Exception as e:
  if '--check' in sys.argv:raise
  f=logname('控制台错误');f.write_text(traceback.format_exc(),encoding='utf8')
  messagebox.showerror('启动失败',str(e)+'\n'+str(f))

