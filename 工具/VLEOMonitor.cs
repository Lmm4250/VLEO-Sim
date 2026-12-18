using System;
using System.Globalization;
using System.Collections.Generic;
using UnityEngine;
namespace VLEOOrbitLab {
 public sealed partial class FlightLab {
   // Transparent engineering readouts above a single compact recorder window.
   readonly InstrumentPanels panels=new InstrumentPanels();
   readonly PlotBoard chart=new PlotBoard();
   readonly History manualTrace=new History(32);
   readonly double[] readings=new double[32];
   Vector2 monitorPos;
   bool placed,folded,own,displayFault;
   Guid ownID;
   double lastRead=-1;
   int groupIndex,traceIndex=0,rangeIndex=0,pinned;
   static readonly int[] graphRanges={30,120,300};
   static readonly string[] pages={"轨道","姿态","气动","电源","感知"};
   static readonly int[][] pageRows={
     new[]{3,4,5,6,7,8,9},new[]{10,11,12,13,14,15,16},new[]{17,18,19,20,21,22,23},
     new[]{24,25,26,27,28,29,30},new[]{15,31,12,14,16,10,17}};
   static readonly string[] caption={
    "离地高度","垂直速度","水平速度","轨道速度","远地点高度","距远地点","近地点高度","距近地点","轨道周期","轨道倾角",
    "对地偏角","角速率偏差","姿态估计误差","飞轮最高占用","单轮最大动量","地磁场强度","磁偶极矩",
    "椭球高度","中性大气密度","相对来流速度","气动阻力","气动力矩 Y","向北风速","向东风速",
    "电池电量","电池端电压","电池电流","太阳能发电","姿控功耗","核心温度","日照比例","星敏读数年龄"};
   static readonly string[] units={
    "m","m/s","m/s","m/s","m","s","m","s","s","°","°","mrad/s","µrad","%","mN·m·s","µT","A·m²",
    "m","kg/m³","m/s","mN","µN·m","m/s","m/s","%","V","A","W","W","K","%","s"};
   static readonly Dictionary<string,string> biomes=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase){
    {"Shores","海岸"},{"Grasslands","草原"},{"Tundra","苔原"},{"Mountains","山地"},{"Desert","荒漠"},{"Tropics","热带"},
    {"Ice Caps","极地冰盖"},{"Water","水域"},{"Taiga","针叶林"},{"Forest","森林"},{"Savanna","热带草原"}};
   GUIStyle readout;
   string biome="—",situation="—";
   static string Region(Vessel vessel){
     string key=ScienceUtil.GetExperimentBiome(vessel.mainBody,vessel.latitude,vessel.longitude),s;
     if(string.IsNullOrEmpty(key))return "—";
     if(biomes.TryGetValue(key,out s))return s;
     var result=ScienceUtil.GetBiomedisplayName(vessel.mainBody,key);
     return String.IsNullOrEmpty(result)?"—":result;
   }
   static string Scene(Vessel v){
     switch(ScienceUtil.GetExperimentSituation(v).ToString()){
       case "SrfLanded":return "已着陆";
       case "SrfSplashed":return "已溅落";
       case "FlyingLow":return "低空飞行";
       case "FlyingHigh":return "高空飞行";
       case "InSpaceLow":return "近地太空";
       case "InSpaceHigh":return "高空太空";
       default:return "—";
     }
   }
   static string Distance(double value){
     double m=Math.Abs(value);
     if(m<1)return (1000*value).ToString("N1",Lab.CI)+" mm";
     if(m<10)return (100*value).ToString("N1",Lab.CI)+" cm";
     if(m>=1e9)return (value/1e6).ToString("N1",Lab.CI)+" Mm";
     if(m>=1e6)return (value/1000).ToString("N1",Lab.CI)+" km";
     return value.ToString("N1",Lab.CI)+" m";
   }
   static string Speed(double value){
     return Math.Abs(value)<1?(value*1000).ToString("N2",Lab.CI)+" mm/s":value.ToString("N2",Lab.CI)+" m/s";
   }
   static string Interval(double value){
     if(value<0||value>1e8||double.IsNaN(value))return "—";
     var t=TimeSpan.FromSeconds(value>=60?Math.Round(value):value);
     if(value>=3600)return ((int)t.TotalHours)+" 时 "+t.Minutes+" 分";
     if(value>=60)return t.Minutes+" 分 "+t.Seconds+" 秒";
     return value.ToString("F1",Lab.CI)+" 秒";
   }
   static string Measured(int idx,double v){
     if(double.IsNaN(v)||double.IsInfinity(v))return "—";
     if(idx==0||idx==4||idx==6||idx==17)return Distance(v);
     if(idx==1||idx==2||idx==3||idx==19)return Speed(v);
     if(idx==5||idx==7||idx==8||idx==31)return Interval(v);
     return v.ToString(idx==18?"E3":idx==10||idx==20||idx==21||idx==14?"F5":idx==9||idx==11||idx==16||idx==25||idx==26?"F3":"F2",Lab.CI)+(idx==9||idx==10?"":" ")+units[idx];
   }
   void ReadDisplay(Vessel v){
     double now=Planetarium.GetUniversalTime();
     if(now>=lastRead&&now-lastRead<.1999)return;
     lastRead=now;
     double terrain=v.terrainAltitude;
     readings[0]=v.altitude-((terrain>0||v.situation==Vessel.Situations.LANDED||v.situation==Vessel.Situations.SPLASHED)?terrain:0);
     readings[1]=v.verticalSpeed;readings[2]=v.horizontalSrfSpeed;
     biome=Region(v);situation=Scene(v);
     var o=v.orbit;
     readings[3]=v.obt_velocity.magnitude;readings[4]=o.ApA;readings[5]=o.timeToAp;readings[6]=o.PeA;
     readings[7]=o.timeToPe;readings[8]=o.period;readings[9]=o.inclination;
     for(int i=10;i<readings.Length;i++)readings[i]=double.NaN;
     if(ready&&cube.sensor!=null&&forces.applied!=0&&cube.walls!=null&&cube.eps!=null){
       readings[10]=nadir;readings[11]=1000*rateError;readings[12]=cube.sensor.estError.magnitude*1e6;
       readings[13]=cube.peak*100;readings[14]=cube.peak*cube.capacity*1e3;readings[15]=cube.fieldB.magnitude*1e6;
       readings[16]=cube.moment.magnitude;readings[17]=f.hell;readings[18]=forces.rho;
       readings[19]=forces.relSpeed;readings[20]=forces.drag*1000;readings[21]=cube.aero.y*1e6;
       readings[22]=cube.met.wind[0];readings[23]=cube.met.wind[1];readings[24]=100*cube.chargeFraction;
       readings[25]=cube.eps.terminal;readings[26]=cube.eps.current;readings[27]=cube.sunW;readings[28]=cube.useW;
       readings[29]=cube.walls.core;readings[30]=forces.illumination*100;readings[31]=cube.sensor.age;
     }
     manualTrace.Push(now,readings);
   }
   void MonitorTick(){
     try{
       var v=FlightGlobals.ActiveVessel;
       bool target=own&&v!=null&&v.id==ownID&&v.vesselName=="VLEO-01"&&HighLogic.LoadedSceneIsFlight;
       if(!target){panels.Leave();if(own&&Desk.Visible)Desk.Leave();return;}
       if(UnityEngine.Input.GetKeyDown(KeyCode.U)&&(UnityEngine.Input.GetKey(KeyCode.LeftAlt)||UnityEngine.Input.GetKey(KeyCode.RightAlt))&&!Desk.Visible){
         panels.Native=!panels.Native;visible=true;
       }
       if(UnityEngine.Input.GetKeyDown(KeyCode.M)&&(UnityEngine.Input.GetKey(KeyCode.LeftAlt)||UnityEngine.Input.GetKey(KeyCode.RightAlt))&&!Desk.Visible){
         folded=!folded;visible=true;panels.Native=false;
       }
       if(GraphChoice.revision!=pinned){pinned=GraphChoice.revision;folded=false;visible=true;panels.Native=false;}
       panels.Sync((visible||Desk.Visible)&&!displayFault);
       if(!displayFault&&v.loaded&&v.orbit!=null)ReadDisplay(v);
     }catch(Exception e){FailDisplay(e);}
   }
   void FailDisplay(Exception e){
     if(!displayFault)Lab.Log("Monitor reverted to stock controls "+e);
     displayFault=true;panels.Leave();
   }
   void OnDisable(){panels.Leave();if(own)Desk.Leave();}
   void Caption(Rect rect,string s,Color color,int size,bool right=false,bool shadow=false,bool bold=false){
     if(Event.current.type!=EventType.Repaint)return;
     if(readout==null||readout.font==null)readout=new GUIStyle{font=Desk.Typeface,clipping=TextClipping.Clip,richText=false};
     readout.fontSize=size;readout.fontStyle=bold?FontStyle.Bold:FontStyle.Normal;
     readout.alignment=right?TextAnchor.MiddleRight:TextAnchor.MiddleLeft;
     while(readout.CalcSize(new GUIContent(s)).x>rect.width&&readout.fontSize>10)readout.fontSize--;
     if(shadow){
       readout.normal.textColor=new Color(0,0,0,.9f);
       GUI.Label(new Rect(rect.x+1,rect.y+1,rect.width,rect.height),s,readout);
       GUI.Label(new Rect(rect.x-1,rect.y,rect.width,rect.height),s,readout);
     }
     readout.normal.textColor=color;GUI.Label(rect,s,readout);
   }
   void PickMetric(int i){
     traceIndex=i;GraphChoice.index=-1;folded=false;
   }
   void Pair(int i,float y,string key,string val,bool clear=false){
     float h=clear?18:19;
     var r=new Rect(5,y,280,h);
     bool hover=r.Contains(Event.current.mousePosition);
     if(hover&&i>=0)MJPanel.Fill(r,new Color(.65f,.81f,.3f,.16f));
     Caption(new Rect(10,y,122,h),key,MJPanel.Label,clear?14:13,false,clear,clear);
     Caption(new Rect(126,y,153,h),val,MJPanel.Value,clear?14:13,true,clear,clear);
     if(i>=0&&GUI.Button(r,GUIContent.none,GUIStyle.none))PickMetric(i);
   }
   void Readouts(){
     MJPanel.Fill(new Rect(4,0,282,94),new Color(.016f,.02f,.028f,.14f));
     for(int i=0;i<3;i++)Pair(i,2+i*18,caption[i],Measured(i,readings[i]),true);
     Pair(-1,56,"地表区域",biome,true);Pair(-1,74,"飞行状态",situation,true);
   }
   void Graph(float y){
     bool pin=GraphChoice.index>=0;
     var history=pin?Desk.Trace:manualTrace;
     int index=pin?GraphChoice.index:traceIndex;
     string name=pin?GraphChoice.label:caption[index],unit=pin?GraphChoice.unit:units[index];
     Caption(new Rect(11,y,186,21),name+"  ("+unit+")",MJPanel.Label,13);
     if(MJPanel.Button(new Rect(201,y,78,22),graphRanges[rangeIndex]+" 秒  ›",false,12))rangeIndex=(rangeIndex+1)%3;
     var plot=new Rect(10,y+25,270,79);MJPanel.Fill(plot,new Color(.025f,.029f,.035f,.97f));
     if(history==null||history.length<2||!chart.Make(history,index,graphRanges[rangeIndex])){
       Caption(new Rect(80,y+40,184,40),"等待连续读数…",MJPanel.Dim,13);
       return;
     }
     plot.x+=68;plot.width-=68;
     chart.Draw(plot);int pos=chart.Closest(plot);
     Caption(new Rect(11,y+25,63,19),chart.high.ToString("G6",Lab.CI),MJPanel.Label,11,true,true);
     Caption(new Rect(11,y+84,63,19),chart.low.ToString("G6",Lab.CI),MJPanel.Label,11,true,true);
     double value=history.Get(index,Math.Max(0,pos));
     string when=pos>=0?history.Age(pos).ToString("F1",Lab.CI)+" 秒前":pin&&writer==null?"记录末帧":"当前";
     Caption(new Rect(11,y+105,113,21),when,MJPanel.Dim,12);
     Caption(new Rect(99,y+105,180,21),value.ToString("G8",Lab.CI)+" "+unit,MJPanel.Value,13,true);
   }
   void MonitorBody(){
     if(panels.Native){
       if(MJPanel.Button(new Rect(6,6,222,29),"恢复统一监控    Alt+U",true,13))panels.Native=false;
       return;
     }
     Readouts();
     if(folded){
       if(new Rect(0,0,290,123).Contains(Event.current.mousePosition)){
         if(MJPanel.Button(new Rect(8,94,134,25),"展开    Alt+M"))folded=false;
         if(MJPanel.Button(new Rect(146,94,136,25),"物理台    Alt+P"))Desk.OpenFlight();
       }
       return;
     }
     MJPanel.Box(new Rect(1,98,288,408));
     Caption(new Rect(11,99,174,23),"飞行监控   /   2U",MJPanel.Label,14,false,false,true);
     Caption(new Rect(157,99,120,23),failed||forces.failed||pilotFailure?"异常":writer==null?(rows>0?"已保存":"准备中"):pilot!=null?"本机闭环":"记录中",
       failed||forces.failed||pilotFailure?MJPanel.Amber:MJPanel.Value,13,true);
     for(int i=0;i<pages.Length;i++)if(MJPanel.Button(new Rect(9+i*55,126,53,24),pages[i],groupIndex==i,13)){
       groupIndex=i;PickMetric(new[]{0,10,21,24,31}[i]);
     }
     for(int j=0;j<7;j++){
       int metric=pageRows[groupIndex][j];
       if(groupIndex==4){
         if(j==1){Pair(31,154+19*j,"星敏读数年龄",Measured(31,readings[31]));continue;}
         if(j==3){Pair(-1,154+19*j,"轨道参考",cube.guide==null?"等待":cube.guide.source==1?"卫星定位":cube.guide.source==2?"失锁外推":"先验外推");continue;}
         if(j==4){Pair(-1,154+19*j,"定位年龄",cube.guide==null||cube.guide.age<0?"未收到":cube.guide.age.ToString("F2",Lab.CI)+" 秒");continue;}
       }
       Pair(metric,154+j*19,caption[metric],Measured(metric,readings[metric]));
     }
     MJPanel.Fill(new Rect(10,292,269,1),new Color(.49f,.49f,.49f,.8f));
     Graph(298);
     string state=writer==null?(rows>0?"记录结束":"等待记录"):Math.Max(0,last-begin).ToString("F1",Lab.CI)+" 秒   /   "+rows+" 行";
     Caption(new Rect(12,422,178,22),state,MJPanel.Dim,12);
     Caption(new Rect(164,422,113,22),cube.unloading?"磁卸载":(cube.limits&2)!=0?"动量限幅":cube.active?"姿态保持":"自由漂移",
       cube.unloading||((cube.limits&2)!=0)?MJPanel.Amber:MJPanel.Value,12,true);
     if(MJPanel.Button(new Rect(9,445,132,24),"物理台   Alt+P",true))Desk.OpenFlight();
     if(MJPanel.Button(new Rect(144,445,136,24),"原面板   Alt+U"))panels.Native=true;
     if(MJPanel.Button(new Rect(9,473,132,24),"精简   Alt+M"))folded=true;
     if(MJPanel.Button(new Rect(144,473,136,24),"地表   Alt+G"))surface.Toggle(!surface.requested);
   }
   void MonitorWindow(){
     var saved=GUI.matrix;var z=GUI.depth;var old=GUI.color;
     try{
       GUI.color=Color.white;GUI.depth=-350;MJPanel.Prepare();
       float scale=Math.Min(2.25f,Math.Min((Screen.height-42)/509f,Math.Max(.90f,Screen.height/1000f)));
       float w=290*scale,h=(panels.Native?40:folded?123:510)*scale;
       if(!placed){monitorPos=new Vector2(Screen.width-w-Math.Max(45f,42f*scale),9);placed=true;}
       if(!panels.Native)MJPanel.Drag(new Rect(monitorPos.x,monitorPos.y+(folded?56:98)*scale,w,(folded?36:25)*scale),ref monitorPos,710216);
       monitorPos.x=Mathf.Clamp(monitorPos.x,0,Screen.width-w);monitorPos.y=Mathf.Clamp(monitorPos.y,0,Screen.height-h);
       GUI.matrix=Matrix4x4.TRS(new Vector3(Mathf.Round(monitorPos.x),Mathf.Round(monitorPos.y),0),Quaternion.identity,new Vector3(scale,scale,1));
       MonitorBody();
     }finally{GUI.matrix=saved;GUI.depth=z;GUI.color=old;}
   }
 }
}
