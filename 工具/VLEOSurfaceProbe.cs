using System;
using System.Linq;
using UnityEngine;
namespace VLEOOrbitLab {
 internal static class SurfaceProbe {
   internal static void Inspect(CelestialBody b){
     GameObject g=b.scaledBody;
     Transform t=g.transform;
     MeshFilter mf=g.GetComponent<MeshFilter>();
     Renderer r=g.GetComponent<Renderer>();
     Lab.Log("scaled "+g.name+" factor="+ScaledSpace.ScaleFactor+" layer="+g.layer+" scale="+t.lossyScale+" pos="+t.position+" components="+String.Join(",",g.GetComponents<Component>().Select(x=>x.GetType().Name).ToArray()));
     if(r!=null)foreach(var m in r.sharedMaterials)if(m!=null)Lab.Log("scaled mat "+m.name+" shader="+m.shader.name+" queue="+m.renderQueue+" props="+String.Join(",",m.GetTexturePropertyNames()));
     if(mf!=null){
       Mesh mesh=mf.sharedMesh;
       Lab.Log("scaled mesh "+mesh.vertexCount+" bounds="+mesh.bounds+" readable="+mesh.isReadable);
       if(mesh.isReadable){
          Vector3[] points=mesh.vertices;
          Lab.Log("scaled radii "+points.Min(v=>v.magnitude)+" to "+points.Max(v=>v.magnitude)+" triangles="+mesh.triangles.Length/3);
       }
     }
     foreach(var c in Camera.allCameras)if(c!=null)Lab.Log("cam "+c.name+" layer mask="+c.cullingMask+" clear="+c.clearFlags+" depth="+c.depth+" near="+c.nearClipPlane+" far="+c.farClipPlane+" fov="+c.fieldOfView+" HDR="+c.allowHDR+" position="+c.transform.position);
     foreach(var shader in new[]{"Unlit/Transparent","Unlit/Texture","Legacy Shaders/Transparent/Diffuse","Legacy Shaders/Diffuse","KSP/Alpha/Translucent","Particles/Alpha Blended","Sprites/Default","Standard","UI/Default","KSP/Scenery/Diffuse","KSP/ScaledSpace/Specular"}) {
        Shader s=Shader.Find(shader);if(s!=null)Lab.Log("shader "+shader+" supported="+s.isSupported+" queue="+s.renderQueue);
     }
     foreach(var pair in new[]{new Vector2(0,0),new Vector2(0,90),new Vector2(90,0)})Lab.Log("geo dir "+pair+"="+t.InverseTransformDirection((Vector3)(b.GetWorldSurfacePosition(pair.x,pair.y,0)-b.position).normalized));
   }
 }
}
