using System;
using System.IO;
using System.Text;
using System.Globalization;
using System.Collections;
using System.Collections.Generic;
using System.Diagnostics;
using UnityEngine;
namespace VLEOOrbitLab {
 // One immutable physics configuration per sandbox. All pre-flight changes are
 // staged below 数据, and saved slots never replace the distribution defaults.
 internal static partial class Desk {
   sealed class Row {
     internal string key,group,title,unit,effect,original,value,low,high,kind,alias,active="",note="",haystack="";
     internal string[] options;
     internal int index;
     internal bool Change {get{return value!=original;}}
     internal bool Valid(string v) {
       if(kind=="t"||kind=="m")return true;
       var fields=v.Split(',');
       if(fields.Length!=original.Split(',').Length)return false;
       double lo=double.Parse(low,Lab.CI),hi=double.Parse(high,Lab.CI),x;
       foreach(string part in fields)
         if(!double.TryParse(part,NumberStyles.Float,Lab.CI,out x)||!(x>=lo&&x<=hi)||(kind!="n"&&x!=Math.Truncate(x)))return false;
       return key!="scene_model"||v=="0"||v=="13";
     }
     internal string Show(string v){
       if(v=="")return "等待采样";
       double a;
       if(options!=null&&Valid(v)&&double.TryParse(v,NumberStyles.Float,Lab.CI,out a)){
         int i=key=="scene_model"?(a==13?1:0):(int)a;
         if(i>=0&&i<options.Length)return options[i];
       }
       if(kind=="t"&&double.TryParse(v,NumberStyles.Float,Lab.CI,out a))return a.ToString("G8",Lab.CI);
       return v;
     }
     internal void Label(){haystack=(key+" "+group+" "+title+" "+unit+" "+effect+" "+note).ToLowerInvariant();}
   }
   static readonly List<Row> edits=new List<Row>(),tele=new List<Row>(),mods=new List<Row>();
   static readonly Dictionary<string,Row> lookup=new Dictionary<string,Row>();
   internal static readonly Dictionary<string,string> args=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
   internal static readonly Dictionary<string,bool> flags=new Dictionary<string,bool>(StringComparer.OrdinalIgnoreCase);
   static string Root {get{return Path.GetFullPath(Path.Combine(Lab.Root,".."));}}
   static string Work {get{return Path.Combine(Root,"数据","游戏控制台");}}
   internal static bool Testing {get{return Lab.test&&Lab.Flag("-vleodesktest")&&Lab.Flag("-vleoexit");}}
   static string activePath="",pendingPath="",notice="",lastError="";
   static bool pre,initialized,failed,locked,everLoaded,latest,manual;
   internal static bool Visible;
   internal static bool Ready {get{return activePath!="";}}
   internal static bool Contract,Gap;
   static int slot=1,saving=0;
   static Process worker;
   static float since;
   static string[] samples;
   static bool Busy {get{return worker!=null;}}
   internal static string FileFor(string name){return Path.Combine(Ready?activePath:Path.Combine(Root,"配置"),name);}
   static void Say(string message,bool error=false){notice=message;lastError=error?message:"";}
   static void Mod(string key,string title,string group,string note){
     var r=new Row();r.key=key;r.title=title;r.group=group;r.kind="m";r.effect="安装检查";r.note=note;
     r.value=Directory.Exists(Path.Combine(Lab.Root,"GameData",key))?"已安装":"未发现";r.original=r.value;r.unit="";r.Label();mods.Add(r);
   }
   static void Init(){
     if(initialized)return;
     edits.Clear();tele.Clear();lookup.Clear();mods.Clear();
     foreach(string l in File.ReadAllLines(Path.Combine(Root,"工具","desk13.tsv"),Encoding.UTF8)){
       var p=l.Split('\t');if(p.Length!=10)throw new InvalidDataException("desk13.tsv");
       var r=new Row{key=p[0],group=p[1],title=p[2],unit=p[3],effect=p[4],original=p[5],low=p[6],high=p[7],kind=p[8],alias=p[9]};
       string k=r.alias;
       if(k=="-vleomsis21"||k=="-vleosample")r.original=Lab.Flag(k)?"1":"0";
       else if(k=="-vleonosrp")r.original=Lab.Flag(k)?"0":"1";
       else if(k!="-"&&Lab.Arg(k)!="")r.original=Lab.Arg(k);
       if(k=="-vleodipole"&&Lab.Flag("-vleonomag")||k=="-vleoaero"&&Lab.Flag("-vleonodrag"))r.original="0";
       if(k=="-vleoseconds"&&Lab.Flag("-vleolap")){r.original="5900";r.kind="r";r.title="整轨记录时间上限";}
       if(r.kind=="b")r.options=new[]{"关闭","开启"};else if(r.kind.Contains("|"))r.options=r.kind.Split('|');
       r.value=r.original;r.index=edits.Count;r.Label();lookup.Add(r.key,r);edits.Add(r);
     }
     foreach(string l in File.ReadAllLines(Path.Combine(Root,"工具","telemetry.tsv"),Encoding.UTF8)){
       var p=l.Split('\t');
       var r=new Row{key=p[0],group=p[1],title=p[2],unit=p[3],effect=p[4],kind="t",note=p.Length>5?p[5]:"",index=tele.Count};
       r.Label();tele.Add(r);
     }
     Mod("RealSolarSystem","真实太阳系","轨道与环境","真实地球半径与天体尺度。高度按 RSS 球面计算，另记椭球高。");
     Mod("Principia","多体引力","轨道与环境","提供轨道积分和低阶引力。附加模块仅输入重力差值，避免重复叠加。");
     Mod("RealismOverhaul","真实物理改造","轨道与环境","统一单位、火箭与零件。单独的 2U 航次选用沙盒模式。");
     Mod("FerramAerospaceResearch","连续介质气动","轨道与环境","用于火箭和大气内飞行。超低轨 2U 的稀薄气动力及力矩由七组分模型计算。");
     Mod("KerbalGPS","全球定位星座","观测与通信","GPS 星座须在启动器选入。2U 信号与定位使用本地精密星历、广播星历和天线模型。");
     Mod("RealAntennas","真实天线","观测与通信","负责游戏通信链路。2U 观测接口按采样、排队和交付时刻工作。");
     Mod("VLEOOrbitLab","超低轨动力学与观测","观测与通信","这里修改的设置仅作用于新建 2U 沙盒。运行中可看遥测、存预设，不改当前飞行。");
     Mod("RealFuels","真实推进剂","火箭与地面","储箱、发动机与推进剂配置。");
     Mod("RealChute","真实降落伞","火箭与地面","伞具开伞参数与减速。");
     Mod("ROEngines","真实发动机","火箭与地面","发动机零件及配置。");
     Mod("ProceduralFairings","可调整流罩","火箭与地面","可变形状的载荷保护罩。");
     Mod("ModularLaunchPads","模块化发射台","火箭与地面","发射塔、勤务设施与平台。");
     Mod("KIU","中国航天器套件","火箭与地面","中国运载火箭、深空探测与载人航天零件。");
     Mod("EnvironmentalVisualEnhancements","云层与大气外观","地球外观","游戏显示层。相机原始像素单独建模。");
     Mod("Parallax","地表细节","地球外观","地表材质、草石和近地景物。");
     Mod("Firefly","再入效果","地球外观","视觉效果独立于 2U 热平衡。");
     Mod("PlanetShine","行星反光","地球外观","画面反光。物理反照率及光压力矩单独计算。");
     initialized=true;
   }
   static string SlotFile {get{return Path.Combine(Work,Testing?"自检":"预设","slot"+slot+".tsv");}}
   static void ReadSet(string path,bool active){
     var result=new Dictionary<string,string>();
     foreach(string line in File.ReadAllLines(path,Encoding.UTF8)){
       var v=line.Split('\t');if(v.Length!=2||v[1].Length>256||!lookup.ContainsKey(v[0])||!lookup[v[0]].Valid(v[1]))throw new InvalidDataException("无效参数 "+v[0]);
       result.Add(v[0],v[1]);
     }
     if(result.Count!=edits.Count)throw new InvalidDataException("预设版本不匹配");
     foreach(var r in edits)if(active)r.active=result[r.key];else if(r.kind!="r")r.value=result[r.key];
   }
   static void Load(){
     try{if(!File.Exists(SlotFile)){Say("预设 "+slot+" 尚未保存",true);return;}
       ReadSet(SlotFile,false);everLoaded=true;Say("已载入预设 "+slot+"，请核对本次轨道和器件参数");
     }catch(Exception e){Say("载入失败  "+e.Message,true);}
   }
   static void Reset(){foreach(var r in edits)r.value=r.original;everLoaded=false;Say("已还原启动器的轨道和环境基准");}
   static void Lock(bool on){
     if(locked==on)return;
     try{if(on)InputLockManager.SetControlLock(ControlTypes.All,"VLEO13Desk");else InputLockManager.RemoveControlLock("VLEO13Desk");locked=on;}catch(Exception e){Lab.Log("Desk input "+e.Message);}
   }
   static void Show(bool on){
     Visible=on;Lock(on);
     if(on)Choose(pre?0:1);
   }
   static void Submit(int toSlot){
     if(Busy||(!pre&&toSlot==0))return;
     try{
       string id=Guid.NewGuid().ToString("N");
       var sb=new StringBuilder();
       foreach(var r in edits){
         r.value=r.value.Trim().Replace('，',',');
         if(!r.Valid(r.value)){Choose(0);Jump(r);Say("请检查 "+r.title+"，范围 "+r.low+" 至 "+r.high,true);return;}
         sb.Append(r.key).Append('\t').Append(r.value).Append('\n');
       }
       pendingPath=Path.Combine(Work,"航次",id);
       Directory.CreateDirectory(pendingPath);
       File.WriteAllText(Path.Combine(pendingPath,"request.tsv"),sb.ToString(),new UTF8Encoding(false));
       string file=Path.Combine(Root,"工具","desk13.py");
       var info=new ProcessStartInfo(Path.Combine(Root,"runtime","python.exe"),
         "-B -I -u -X utf8 \""+file+"\" --prepare "+id+" --slot "+toSlot+(Testing?" --test":""));
       info.WorkingDirectory=Root;info.UseShellExecute=false;info.CreateNoWindow=true;info.WindowStyle=ProcessWindowStyle.Hidden;
       info.EnvironmentVariables["TEMP"]=info.EnvironmentVariables["TMP"]=Path.Combine(Root,"下载");
       info.EnvironmentVariables["OPENBLAS_NUM_THREADS"]="1";info.EnvironmentVariables["OMP_NUM_THREADS"]="1";
       worker=Process.Start(info);since=Time.realtimeSinceStartup;saving=toSlot;
       Say("正在核对单位、几何、惯量、时序与参数范围…");
     }catch(Exception e){Failure(e.Message);}
   }
   static void Failure(string m){
     if(worker!=null){worker.Dispose();worker=null;}
     Say("未应用  "+m,true);Lab.Log("Desk rejected "+m);
     if(pre&&(Lab.test||!manual)){failed=true;Show(false);}
   }
   static void Poll(){
     if(!Busy)return;
     try{
       if(!worker.HasExited){
         if(Time.realtimeSinceStartup-since>60f){worker.Kill();Failure("校验超时");}
         return;
       }
       int code=worker.ExitCode;worker.Dispose();worker=null;
       string error=Path.Combine(pendingPath,"error.txt"),ok=Path.Combine(pendingPath,"ok.txt");
       if(code!=0||!File.Exists(ok)){Failure(File.Exists(error)?File.ReadAllText(error):"校验器退出 "+code);return;}
       if(saving>0){
         Say("已保存预设 "+saving+"，新航次可载入。当前飞行保持原设置");
         Lab.Log("Desk preset saved "+saving);return;
       }
       ReadSet(Path.Combine(pendingPath,"runtime.tsv"),true);
       Contract=File.ReadAllText(ok)=="contract";
       Gap=lookup["gnss_blackout"].active=="1"&&double.Parse(lookup["gnss_period_s"].active,Lab.CI)==5
            &&double.Parse(lookup["gnss_outage_start_s"].active,Lab.CI)==30&&double.Parse(lookup["gnss_outage_end_s"].active,Lab.CI)==90;
       foreach(var r in edits){
         if(r.alias=="-")continue;
         if(r.alias=="-vleomsis21")flags[r.alias]=r.active=="1";
         else if(r.alias=="-vleonosrp")flags[r.alias]=r.active=="0";
         else args[r.alias]=r.active;
       }
       flags["-vleonodrag"]=double.Parse(lookup["aero_model"].active,Lab.CI)==0;
       flags["-vleonomag"]=double.Parse(lookup["rod_limit"].active,Lab.CI)==0;
       activePath=pendingPath;Settings.flightProfile=FileFor("physics.ini");pre=false;Show(false);
       Say("按本次入轨参数飞行。修改可保存到预设，下次新建沙盒时载入");
       Lab.Log("Desk active "+activePath+" fields="+edits.Count+" channels="+tele.Count+" contract="+Contract+" gap="+Gap);
     }catch(Exception e){Failure(e.Message);}
   }
   internal static void Archive(string stem){
     File.Copy(FileFor("camera.ini"),Path.Combine(Lab.Output,stem+".camera.ini"));
     if(!Ready)return;
     File.Copy(FileFor("physics.uncertainty.json"),Path.Combine(Lab.Output,stem+".uncertainty.json"));
     File.Copy(FileFor("desk.json"),Path.Combine(Lab.Output,stem+".desk.json"));
   }
   internal static IEnumerator Boot(){
     pre=true;manual=Lab.Flag("-vleodesk");
     try{Init();if(manual){Show(true);Say("调整参数后应用并入轨。直接应用将使用启动器设置");}
         else Submit(0);}
     catch(Exception e){failed=true;Lab.Log("Desk init failed "+e);Show(false);}
     if(Testing&&!failed){
       yield return new WaitForSecondsRealtime(1.2f);Lab.Shot("desk_setup");
       yield return new WaitForSecondsRealtime(.6f);
       Jump(lookup["density_multiplier"]);lookup["density_multiplier"].value="1.025";
       Submit(1);while(Busy){Poll();yield return null;}
       if(!failed){
         Reset();Load();
         if(!everLoaded||lookup["density_multiplier"].value!="1.025")Failure("预设回读不一致");
         else{Lab.Log("Desk preset roundtrip PASS");Reset();Jump(lookup["gnss_blackout"]);yield return new WaitForSecondsRealtime(.4f);Lab.Shot("desk_nav");
           yield return new WaitForSecondsRealtime(.4f);Submit(0);}
       }
     }
     while(pre&&!failed){Poll();yield return null;}
     if(failed&&Lab.test&&Lab.Flag("-vleoexit"))Application.Quit();
   }
   internal static void Tick(){
     if(!Ready)return;Poll();
     if(UnityEngine.Input.GetKeyDown(KeyCode.P)&&(UnityEngine.Input.GetKey(KeyCode.LeftAlt)||UnityEngine.Input.GetKey(KeyCode.RightAlt)))Show(!Visible);
     if(Visible&&UnityEngine.Input.GetKeyDown(KeyCode.Escape))Show(false);
   }
   internal static History Trace;
   internal static void BeginTrace(){if(Trace==null)Trace=new History(tele.Count);else Trace.Clear();latest=false;samples=null;}
   internal static void Telemetry(string csv){
     if(!Ready)return;
     var buf=csv.Split(',');
     if(buf.Length<tele.Count)return;
     samples=buf;latest=true;if(Trace!=null)Trace.Record(buf);
   }
   internal static void Stop(){latest=false;}
   internal static void Leave(){Show(false);latest=false;}
   internal static void OpenFlight(){if(Ready)Show(true);}
   internal static void TestFlight(bool on){if(Testing&&Ready){Show(on);if(on)Jump(FindTele("rho_kgm3"));}}
   static Row FindTele(string key){foreach(var r in tele)if(r.key==key)return r;return tele[0];}
 }
}
