using System;
using System.Collections.Generic;
using System.Reflection;
using UnityEngine;
using HarmonyLib;

namespace VLEOOrbitLab {
 // Borrow a copy of the installed MJ look. Never alter a game's or mod's own style.
 internal static class MJPanel {
   internal static readonly Color Label=new Color(.97f,.975f,1f,1f),Value=new Color(.79f,1f,.25f,1f),
     Dim=new Color(.75f,.77f,.79f,1f),Amber=new Color(1f,.77f,.27f,1f);
   static readonly Dictionary<string,Type> types=new Dictionary<string,Type>();
   static FieldInfo source;
   static GUISkin prior;
   static GUIStyle window,button,chosen,editor;
   static bool logged;
   internal static Type TypeFor(string name){
     Type t;
     if(types.TryGetValue(name,out t))return t;
     foreach(var a in AppDomain.CurrentDomain.GetAssemblies()){
       try{t=a.GetType(name,false);if(t!=null){types[name]=t;return t;}}catch(Exception){}
     }
     return null;
   }
   static void Tint(GUIStyle s,Color color){
     foreach(var state in new[]{s.normal,s.hover,s.focused,s.active,s.onNormal,s.onHover,s.onFocused,s.onActive})state.textColor=color;
   }
   static bool checkedSkin;
   internal static void Prepare(){
     if(!checkedSkin){
       checkedSkin=true;
       var t=TypeFor("MuMech.GuiUtils");
       if(t!=null)source=t.GetField("Skin",BindingFlags.Static|BindingFlags.Public);
     }
     var skin=source==null?null:source.GetValue(null) as GUISkin;
     bool installed=skin!=null;
     if(!installed){var keep=GUI.skin;GUI.skin=null;skin=GUI.skin;GUI.skin=keep;}
     if(skin==prior&&window!=null&&button.font!=null)return;
     prior=skin;
     window=new GUIStyle(skin.window);window.fixedWidth=0;window.fixedHeight=0;
     window.contentOffset=Vector2.zero;window.margin=new RectOffset(0,0,0,0);
     button=new GUIStyle(skin.button);button.font=Desk.Typeface;
     button.alignment=TextAnchor.MiddleCenter;button.fixedWidth=0;button.fixedHeight=0;
     button.margin=new RectOffset(1,1,1,1);button.padding=new RectOffset(3,3,1,1);
     button.clipping=TextClipping.Clip;button.wordWrap=false;button.richText=false;
     Tint(button,Label);button.hover.textColor=Value;
     chosen=new GUIStyle(button);Tint(chosen,Value);
     if(chosen.onNormal.background!=null)chosen.normal.background=chosen.onNormal.background;
     editor=new GUIStyle(skin.textField);editor.font=Desk.Typeface;editor.fontSize=14;editor.alignment=TextAnchor.MiddleLeft;
     editor.padding=new RectOffset(7,7,0,0);editor.fixedHeight=editor.fixedWidth=0;editor.clipping=TextClipping.Clip;Tint(editor,Label);
     if(installed&&!logged){logged=true;Lab.Log("Panel uses MechJeb GUI skin "+skin.name);}
   }
   internal static void Box(Rect rect){
     Prepare();GUI.Box(rect,GUIContent.none,window);
   }
   internal static bool Button(Rect rect,string s,bool active=false,int size=13){
     var style=active?chosen:button;style.fontSize=size;
     return GUI.Button(rect,s,style);
   }
   internal static string Input(Rect rect,string value,int length){return GUI.TextField(rect,value,length,editor);}
   internal static void Fill(Rect rect,Color color){
     if(Event.current.type!=EventType.Repaint)return;
     var before=GUI.color;GUI.color=color;GUI.DrawTexture(rect,Texture2D.whiteTexture);GUI.color=before;
   }
   // Handle dragging in screen pixels to keep the window reachable at every UI scale.
   internal static void Drag(Rect title,ref Vector2 position,int id){
     var e=Event.current;
     int key=GUIUtility.GetControlID(id,FocusType.Passive);
     if(e.type==EventType.MouseDown&&e.button==0&&title.Contains(e.mousePosition)){
       GUIUtility.hotControl=key;GUI.FocusControl(null);e.Use();
     }else if(GUIUtility.hotControl==key){
       if(e.type==EventType.MouseDrag){position+=e.delta;e.Use();}
       if(e.rawType==EventType.MouseUp){GUIUtility.hotControl=0;if(e.type!=EventType.Used)e.Use();}
     }
   }
 }
 // Only fold the display of a fresh VLEO-01. KER calculators and launcher callbacks
 // continue to run. Never save UI window positions into other mods' settings.
 internal sealed class InstrumentPanels {
   static bool patched,filter;
   static int count,alarm;
   CanvasGroup launcher;
   bool added,blocks,interacts,logged;
   float alpha;
   internal bool Native;
   public static bool AllowOverlay(){return !filter;}
   static void Hook(){
     if(patched)return;patched=true;
     var h=new Harmony("vleoorbitlab.desk13.display");
     foreach(var name in new[]{"KerbalEngineer.Flight.DisplayStack","KerbalEngineer.Flight.Sections.SectionWindow"}){
       try{
         Type t=MJPanel.TypeFor(name);
         MethodInfo method=t==null?null:t.GetMethod("OnGUI",BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.DeclaredOnly,null,Type.EmptyTypes,null);
         if(method!=null&&method.ReturnType==typeof(void)){
           h.Patch(method,prefix:new HarmonyMethod(typeof(InstrumentPanels),"AllowOverlay"));count++;
         }
       }catch(Exception e){Lab.Log("Optional overlay left unchanged "+name+" "+e.Message);}
     }
     // Keep the scheduling engine and triggered notifications running. Only fold the list.
     try{
       Type clock=MJPanel.TypeFor("KerbalAlarmClock.KerbalAlarmClock");
       MethodInfo draw=clock==null?null:clock.GetMethod("DrawWindows",BindingFlags.Public|BindingFlags.NonPublic|BindingFlags.Instance|BindingFlags.DeclaredOnly,null,Type.EmptyTypes,null);
       if(draw!=null&&draw.ReturnType==typeof(void)){
         h.Patch(draw,prefix:new HarmonyMethod(typeof(InstrumentPanels),"AllowOverlay"));alarm=1;
       }
     }catch(Exception e){Lab.Log("Alarm list remains unchanged "+e.Message);}
   }
   void RestoreLauncher(){
     if(launcher==null)return;
     launcher.alpha=alpha;launcher.blocksRaycasts=blocks;launcher.interactable=interacts;
     if(added)UnityEngine.Object.Destroy(launcher);
     launcher=null;added=false;
   }
   internal void Sync(bool target){
     bool wanted=target&&(!Native||Desk.Visible);
     filter=wanted;
     if(!wanted){RestoreLauncher();return;}
     Hook();
     var app=KSP.UI.Screens.ApplicationLauncher.Instance;
     var root=app==null?null:app.launcherSpace;
     if(root==null)return;
     if(launcher==null||launcher.gameObject!=root.gameObject){
       RestoreLauncher();launcher=root.GetComponent<CanvasGroup>();
       added=launcher==null;
       if(added)launcher=root.gameObject.AddComponent<CanvasGroup>();
       alpha=launcher.alpha;blocks=launcher.blocksRaycasts;interacts=launcher.interactable;
     }
     launcher.alpha=0;launcher.interactable=false;launcher.blocksRaycasts=false;
     if(!logged){Lab.Log("Unified monitor folded KER="+count+" KAC="+alarm+" launcher="+root.name);logged=true;}
   }
   internal void Leave(){filter=false;RestoreLauncher();}
 }
}
