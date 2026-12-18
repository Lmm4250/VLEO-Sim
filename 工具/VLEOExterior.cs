using System;
using System.Collections;
using System.Linq;
using UnityEngine;
namespace VLEOOrbitLab {
 public sealed partial class FlightLab {
   // Frame the fresh sandbox from above. A camera operation never changes a spacecraft transform.
   void FrameEarth(Vessel v,float distance){
     var c=FlightCamera.fetch;if(c==null||v==null||!own||v.id!=ownID)return;
     try{
       var f=new LabFrame();f.Update(v,Planetarium.GetUniversalTime());
       Vector3d up=f.r.normalized,north=(f.ez-up*Vector3d.Dot(f.ez,up)).normalized;
       double l=f.longitude*Math.PI/180.0;
       Vector3d east=-Math.Sin(l)*f.ex+Math.Cos(l)*f.ey;
       Vector3d lookFrom=(.96*up-.22*north+.16*east).normalized;
       c.minDistance=.36f;
       c.SetCamCoordsFromPosition(v.transform.position+(Vector3)lookFrom*distance);
       c.SetDistanceImmediate(distance);
     }catch(Exception e){Lab.Log("Exterior camera kept its current position: "+e.Message);}
   }
   IEnumerator InspectExterior(Vessel v){
     foreach(float d in new[]{.54f,1.25f,2.5f,4f,.76f}){
       if(v!=FlightGlobals.ActiveVessel||v.id!=ownID)yield break;
       FrameEarth(v,d);
       yield return new WaitForSecondsRealtime(.75f);
       var c=FlightCamera.fetch;
       if(c==null||v!=FlightGlobals.ActiveVessel)yield break;
       Lab.Log("Exterior view requested="+d+" actual="+c.Distance+" m");
       Lab.Shot("range"+Mathf.RoundToInt(d*100));
       if(d==2.5f){
         try{
           foreach(var r in UnityEngine.Object.FindObjectsOfType<Renderer>()){
             if(!r.enabled||!r.gameObject.activeInHierarchy||r.bounds.SqrDistance(v.transform.position)>9)continue;
             var m=r.sharedMaterial;
             Lab.Log("Near renderer "+r.name+" type="+r.GetType().Name+" layer="+r.gameObject.layer+
               " bounds="+r.bounds.size.ToString("F4")+" mat="+(m==null?"-":m.name+" "+m.shader.name)+" parents="+
               String.Join("/",r.GetComponentsInParent<Transform>().Select(x=>x.name).Take(5).ToArray()));
           }
         }catch(Exception e){Lab.Log("Exterior diagnostics "+e.Message);}
       }
       yield return new WaitForSecondsRealtime(.35f);
     }
   }
 }
}
