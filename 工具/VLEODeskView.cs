using System;
using System.Collections.Generic;
using System.Globalization;
using UnityEngine;
namespace VLEOOrbitLab {
 internal static partial class Desk {
   static Font chinese;
   internal static Font Typeface {
     get {
       if(chinese==null)chinese=Font.CreateDynamicFontFromOSFont(new[]{"Microsoft YaHei UI","Microsoft YaHei","SimHei","Arial Unicode MS","Arial"},16);
       return chinese;
     }
   }
   static readonly Color bg=new Color(.084f,.089f,.095f,1f),panel=new Color(.112f,.118f,.124f,.97f),
     line=new Color(.26f,.27f,.28f,1f),bright=MJPanel.Label,quiet=MJPanel.Dim,
     mint=MJPanel.Value,sky=MJPanel.Value,warn=MJPanel.Amber,
     focus=new Color(.216f,.24f,.19f,1f),neutral=new Color(.185f,.197f,.21f,1f);
   static Vector2 delta;
   static readonly string[] tabs={"飞行方案","实时遥测","本次生效","模组与分工"};
   static GUIStyle text,field,blank;
   static int tab=0;
   static bool changedOnly;
   static string filter="",group="";
   static Row selected;
   static Vector2 listScroll,navScroll;
   static List<Row> Rows {get{return tab==1?tele:tab==3?mods:edits;}}
   static string Current(Row r){return tab==1?(samples==null?"":samples[r.index]):tab==2?r.active:r.value;}
   static void Choose(int next){
     tab=next;changedOnly=false;Jump(Rows[0]);
   }
   static void Jump(Row row){
     group=row.group;filter="";changedOnly=false;selected=row;navScroll=listScroll=Vector2.zero;
     int n=0;foreach(var r in Rows){if(r==row)break;if(r.group==group)n++;}
     listScroll.y=Math.Max(0,n-3)*53;
   }
   static void Paint(float x,float y,float w,float h,Color c){
     if(Event.current.type!=EventType.Repaint)return;
     var old=GUI.color;GUI.color=c;GUI.DrawTexture(new Rect(x,y,w,h),Texture2D.whiteTexture);GUI.color=old;
   }
   static bool Hot(float x,float y,float w,float h){return new Rect(x,y,w,h).Contains(Event.current.mousePosition);}
   static void Text(float x,float y,float w,float h,string s,int size,Color c,int align=0,bool bold=false,bool wrap=false){
     if(Event.current.type!=EventType.Repaint)return;
     text.fontSize=size;text.fontStyle=bold?FontStyle.Bold:FontStyle.Normal;
     text.alignment=align==0?TextAnchor.MiddleLeft:align==1?TextAnchor.MiddleCenter:TextAnchor.MiddleRight;
     text.wordWrap=wrap;text.normal.textColor=c;
     if(!wrap&&s.Length>0){
       if(text.CalcSize(new GUIContent(s)).x>w-2){
         int low=0,high=s.Length;
         while(high-low>1){int mid=(low+high)/2;if(text.CalcSize(new GUIContent(s.Substring(0,mid)+"…")).x<=w-3)low=mid;else high=mid;}
         s=s.Substring(0,low)+"…";
       }
     }
     GUI.Label(new Rect(x,y,w,h),s,text);
   }
   static bool Button(float x,float y,float w,float h,string s,int kind=0,int size=15){
     return MJPanel.Button(new Rect(x,y,w,h),s,kind==2||kind==1,Mathf.Max(12,size-1));
   }
   static string Input(float x,float y,float w,float h,string value,string name,int n=180){
     GUI.SetNextControlName(name);
     return MJPanel.Input(new Rect(x,y,w,h),value,n);
   }
   static void Controls(){
     if(text==null||text.font==null){
       text=new GUIStyle();text.font=Typeface;text.clipping=TextClipping.Clip;text.richText=false;
       blank=new GUIStyle();
       field=new GUIStyle(GUI.skin.textField);field.font=Typeface;field.fontSize=16;field.alignment=TextAnchor.MiddleLeft;
       field.padding=new RectOffset(0,0,0,0);field.margin=new RectOffset(0,0,0,0);field.fixedHeight=0;
       field.clipping=TextClipping.Clip;
       foreach(var state in new[]{field.normal,field.hover,field.active,field.focused}){state.background=null;state.textColor=bright;}
     }
   }
   static void Header(){
     MJPanel.Box(new Rect(0,0,1220,730));
     Text(0,2,1220,24,"超低轨仿真引擎    /    物理控制台",15,bright,1,true);
     Paint(9,29,1202,692,bg);Paint(16,79,1188,1,line);
     Text(20,35,235,36,pre?"入轨前设置    /    真实地球":latest?"实时监控    /    5 Hz":"遥测快照    /    记录已停止",15,mint,0,true);
     for(int i=0;i<tabs.Length;i++){
       GUI.enabled=!Busy&&(!pre||i==0||i==3);
       if(Button(253+128*i,38,124,32,tabs[i],tab==i?1:3,16)){Choose(i);GUI.FocusControl(null);}
     }
     GUI.enabled=!Busy;
     var mode=Lab.Flag("-vleocontroller")?"本机闭环":Lab.Flag("-vleodrift")?"自由漂移":Lab.Flag("-vleoideal")?"理想反馈":"内置保持";
     Text(775,36,270,34,mode+"   ·   "+(Lab.Flag("-vleogps")?"已选 GPS":"未选 GPS"),14,quiet,2);
     if(!pre){if(Button(1060,38,139,32,"收起   Alt+P",0,14))Show(false);}
     else Text(1055,36,138,34,"RO   /   版本 13",14,quiet,2);
   }
   static void Navigation(){
     var names=new List<string>();var tally=new Dictionary<string,int>();
     int changes=0;
     foreach(Row r in Rows){
       if(!tally.ContainsKey(r.group)){names.Add(r.group);tally[r.group]=0;}
       tally[r.group]++;if(tab==0&&r.Change)changes++;
     }
     Paint(19,94,185,538,panel);
     Text(34,100,150,29,tab==0?"设置分组":tab==1?"观测与状态":tab==2?"本次参数":"安装与职责",15,quiet,0,true);
     int extra=tab==0?1:0;
     var area=new Rect(23,135,178,486);
     navScroll=GUI.BeginScrollView(area,navScroll,new Rect(0,0,151,Math.Max(485,27*(names.Count+1+extra))));
     for(int i=-1-extra;i<names.Count;i++){
       float y=27*(i+1+extra);string g=i==-2?"只看已改":i<0?"全部":names[i];
       int count=i==-2?changes:i<0?Rows.Count:tally[g];
       bool ison=changedOnly?i==-2:group==""?i==-1:g==group;
       if(ison||Hot(0,y,151,26))Paint(0,y,151,26,ison?focus:neutral);
       if(ison)Paint(0,y+3,3,20,mint);
       Text(10,y,111,26,g,14,ison?mint:bright);
       Text(115,y,33,26,count.ToString(),12,ison?mint:quiet,2);
       if(GUI.Button(new Rect(0,y,151,26),GUIContent.none,blank)){
         GUI.FocusControl(null);group=i<0?"":names[i];changedOnly=i==-2;listScroll=Vector2.zero;filter="";selected=null;
       }
     }
     GUI.EndScrollView();
   }
   static void ListPanel(){
     Paint(217,94,605,538,panel);
     string q=Input(231,107,393,37,filter,"vleo.search",48);
     if(q!=filter){group="";changedOnly=false;filter=q;selected=null;listScroll=Vector2.zero;}
     if(filter==""&&GUI.GetNameOfFocusedControl()!="vleo.search")Text(241,107,368,36,"搜索中文名称、英文参数或单位",15,quiet);
     if(Button(631,106,60,38,"清空",0,14)){filter="";group="";changedOnly=false;selected=null;listScroll=Vector2.zero;GUI.FocusControl(null);}
     var matches=new List<Row>();
     string query=filter.Trim().ToLowerInvariant();
     foreach(Row r in Rows)if((group==""||group==r.group)&&(!changedOnly||r.Change)&&r.haystack.Contains(query))matches.Add(r);
     Text(692,106,112,38,matches.Count+" / "+Rows.Count+" 项",14,quiet,2);
     if(!matches.Contains(selected))selected=matches.Count>0?matches[0]:null;
     Paint(231,158,577,1,line);
     if(matches.Count==0)Text(250,183,538,60,"没有符合条件的项目",17,quiet,1);
     listScroll=GUI.BeginScrollView(new Rect(227,161,588,463),listScroll,new Rect(0,0,555,Math.Max(462,53*matches.Count)));
     for(int j=0;j<matches.Count;j++){
       float y=53*j;
       if(y+53<listScroll.y||y>listScroll.y+463)continue;
       Row r=matches[j];bool active=r==selected;
       Paint(0,y,555,52,active?focus:Hot(0,y,555,52)?neutral:panel);
       if(active)Paint(0,y+3,3,46,sky);
       bool changed=tab==0&&r.Change;
       if(changed)Paint(8,y+14,5,5,warn);
       Text(17,y+2,308,26,r.title,16,active?bright:bright,0,active);
       Text(17,y+26,308,21,r.key,13,active?sky:quiet);
       Text(326,y+3,215,26,r.Show(Current(r)),16,tab==0&&!r.Valid(r.value)?warn:changed?warn:mint,2,true);
       Text(325,y+27,216,20,r.unit,13,quiet,2);
       if(GUI.Button(new Rect(0,y,555,52),GUIContent.none,blank)){selected=r;GUI.FocusControl(null);}
     }
     GUI.EndScrollView();
   }
   static void Step(Row r,int dir){
     if(!r.Valid(r.value)||r.value.Contains(","))return;
     double a=double.Parse(r.value,Lab.CI),lo=double.Parse(r.low,Lab.CI),hi=double.Parse(r.high,Lab.CI);
     double step=r.kind=="i"?1:(a==0?Math.Min(1,(hi-lo)/100):Math.Pow(10,Math.Floor(Math.Log10(Math.Abs(a)))-1));
     if(r.key=="orbit_km"||r.key=="orbit_apo"||r.key=="orbit_inc"||r.key=="orbit_phase"||r.key=="orbit_lan")step=1;
     if(r.key.EndsWith("_period_s")||r.key.StartsWith("gnss_outage"))step=.02;
     r.value=Math.Max(lo,Math.Min(hi,a+step*dir)).ToString("G13",Lab.CI);
   }
   static void Inspect(){
     Paint(835,94,365,538,panel);Row r=selected;
     if(r==null){Text(857,108,320,40,"选择一项查看详情",16,quiet);return;}
     Text(855,104,322,25,r.group+"    /    "+r.effect,14,sky,0,true);
     Text(855,130,323,60,r.title,18,bright,0,true,true);
     Text(855,191,323,25,r.key,14,quiet);
     Paint(855,227,325,1,line);
     if(tab==0&&r.kind!="r"){
       Text(855,238,325,25,"设定值    /    "+r.unit,15,bright);
       if(r.options!=null){
         int n=r.options.Length;
         for(int i=0;i<n;i++){
           int cols=n==3?3:2;float w=333/cols-8;
           int code=r.key=="scene_model"?i*13:i;
           if(Button(855+(w+8)*(i%cols),270+37*(i/cols),w,33,r.options[i],r.value==code.ToString()?2:0,14))r.value=code.ToString();
         }
       }else{
         string v=Input(855,270,325,40,r.value,"vleo."+r.key);
         if(v!=r.value)r.value=v;
         if(!r.original.Contains(",")){
           if(Button(855,319,66,31,"减",0,14))Step(r,-1);
           if(Button(928,319,66,31,"加",0,14))Step(r,1);
           Text(1000,316,180,36,"允许直接输入科学计数",12,quiet,2);
         }else Text(855,318,324,34,"共 "+r.original.Split(',').Length+" 项，按原顺序以逗号分隔",14,quiet);
         Text(855,353,325,30,r.Valid(r.value)?"范围  "+r.low+" 至 "+r.high:"请检查数值、范围或维数",14,r.Valid(r.value)?quiet:warn);
       }
       Paint(855,389,325,1,line);
       Text(855,397,320,25,"启动值",14,quiet);
       Text(855,422,322,44,r.Show(r.original),15,bright,0,false,true);
       if(Button(855,475,145,35,"还原此项",0,14))r.value=r.original;
       Text(1006,475,172,35,r.Change?"已修改":"沿用启动设置",14,r.Change?warn:quiet,2);
     }else{
       Text(855,245,322,24,tab==1?"仪器与物理记录":tab==3?"本地目录":"锁定值",15,quiet);
       Text(855,270,325,65,r.Show(Current(r)),21,mint,0,true,true);
       Text(855,338,324,28,r.unit,15,quiet);
       string note=r.note;
       if(tab==1&&Button(855,485,322,30,"在飞行监控中绘图",2,14)){GraphChoice.Set(r.index,r.title,r.unit);Show(false);}
       if(tab==2)note=r.value==r.active?"与飞行方案一致":"飞行方案输入为 "+r.value+"。本次记录使用上方实际值。";
       if(r.kind=="r")note="环境版本和记录限制由模拟内核固定。";
       Text(855,368,324,111,note,15,bright,0,false,true);
     }
     Paint(855,523,325,1,line);
     string hint=tab==1?"选一行加入飞行监控的曲线。控制器只收到已送达的观测。这里还显示仿真真值。":
       tab==3?"第三方模组在各自菜单配置。本面板管理 2U 仿真层，不改写模组文件。":
       tab==2?"包含不确定性抽样后的实际参数。记录结束后仍可在航次文件中查阅。":
       r.key.StartsWith("orbit_")?"这里直接设置轨道根数。更改后过境地点会变化，缺少高清图块时回退到全球底图。":
       r.group=="卫星导航"?"标准窗口要求 5 秒采样，记录 30 至 90 秒之间中断，两端仍采样。其他时序可用通用导出。":
       r.group=="不确定性"?"标称模式不抽样。固定偏差或指定种子可复现。未标定参数仅作工程假设。":
       r.original.Split(',').Length==6?"六面数组按 +X、+Y、+Z、−X、−Y、−Z。总线与时钟数组按设备顺序填写。":
       "本次应用只影响新建沙盒。参数会单独归档，冻结的环境基准保持不变。";
     Text(855,530,324,89,hint,14,quiet,0,false,true);
   }
   static void Footer(){
     Paint(20,648,1180,1,line);
     Text(22,654,915,25,notice,14,lastError!=""?warn:mint);
     Text(22,683,49,32,"预设",14,quiet);
     for(int i=1;i<=3;i++)if(Button(70+(i-1)*44,682,38,32,i.ToString(),i==slot?1:0,14))slot=i;
     if(Button(207,682,86,32,"载入",0,14)){Load();Choose(0);}
     if(Button(301,682,86,32,"保存",0,14))Submit(slot);
     if(Button(396,682,123,32,"还原全部",0,14)){Reset();Choose(0);}
     Text(535,683,407,31,pre?"可保存三套自定义参数   ·   基准不变":"修改只存入预设   ·   本次航次保持原参数",14,quiet);
     if(Button(954,667,246,47,Busy?"校验中…":pre?"应用并入轨":"返回飞行    Alt+P",2,17)){
       if(pre)Submit(0);else Show(false);
     }
   }
   internal static void Draw(){
     if(!Visible||!initialized)return;
     var matrix=GUI.matrix;var color=GUI.color;var enabled=GUI.enabled;var depth=GUI.depth;
     try{
       Controls();GUI.depth=-25000;GUI.color=Color.white;
       Paint(0,0,Screen.width,Screen.height,new Color(0,0,0,.43f));
       float k=Mathf.Min(2.25f,Mathf.Min((Screen.width-22)/1220f,(Screen.height-28)/730f)*.91f);
       float x=Mathf.Max(0,(Screen.width-1220*k)*.5f),y=Mathf.Max(0,(Screen.height-730*k)*.5f);
       MJPanel.Drag(new Rect(x+delta.x,y+delta.y,k*1220,27*k),ref delta,492175);
       delta.x=Mathf.Clamp(delta.x,-x,x);delta.y=Mathf.Clamp(delta.y,-y,y);
       GUI.matrix=Matrix4x4.TRS(new Vector3(Mathf.Round(x+delta.x),Mathf.Round(y+delta.y),0),Quaternion.identity,new Vector3(k,k,1));
       GUI.BeginGroup(new Rect(0,0,1220,730));
       Header();Navigation();ListPanel();Inspect();Footer();GUI.EndGroup();
       if(Event.current.type==EventType.MouseDown||Event.current.type==EventType.MouseUp||Event.current.type==EventType.ScrollWheel)Event.current.Use();
     }finally{GUI.matrix=matrix;GUI.color=color;GUI.enabled=enabled;GUI.depth=depth;}
   }
 }
}
