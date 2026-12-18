using System;
using System.Collections.Generic;
using System.IO;
using UnityEngine;
using UnityEngine.Rendering;

namespace VLEOOrbitLab {
 // Uses the scaled-space sphere in RSS 20.2 (Earth's mesh radius is 1000).
 // Only a graphics overlay. No physics components, collider, terrain or navigation edits.
 internal sealed class Surface {
   class Patch {
     public GameObject obj;
     public Mesh mesh;
     public Texture2D tex;
     public Material mat;
     public double a,b;
     public int z;
     public Vector3 local;
     public void Clear(){
       if(obj!=null)UnityEngine.Object.Destroy(obj);
       if(mesh!=null)UnityEngine.Object.Destroy(mesh);
       if(mat!=null)UnityEngine.Object.Destroy(mat);
       if(tex!=null)UnityEngine.Object.Destroy(tex);
     }
   }
   static readonly string folder=Path.GetFullPath(Path.Combine(Lab.Root,"..","地表影像","S2-2021"));
   static readonly string world=Path.GetFullPath(Path.Combine(Lab.Root,"..","地表影像","BMNG-200405"));
   readonly Dictionary<string,Patch> loaded=new Dictionary<string,Patch>();
   readonly HashSet<string> bad=new HashSet<string>();
   double nextScan=0, radius;
   float nextLoad=0;
   Vector3 east,north,prime;
   Shader shader;
   Transform globe;
   int layer;
   bool failure;
   public bool requested=!Lab.Flag("-vleonosurface");
   public bool showing;
   public bool fine;
   public string state="RSS 16K";
   public int Count {get{return loaded.Count;}}
   public void Dispose(){
     foreach(Patch p in loaded.Values)p.Clear();
     loaded.Clear();
     globe=null;showing=false;
   }
   public void Toggle(bool on){
     requested=on;
     foreach(Patch p in loaded.Values)p.obj.SetActive(on);
     showing=requested&&loaded.Count>0;
     nextScan=0;
   }
   void Init(CelestialBody b){
     var g=b.scaledBody;
     globe=g.transform; layer=g.layer;
     radius=b.Radius/(ScaledSpace.ScaleFactor*globe.lossyScale.x);
     Mesh mesh=g.GetComponent<MeshFilter>().sharedMesh;
     if(Math.Abs(mesh.bounds.extents.x-radius)>radius*.003)throw new InvalidOperationException("unexpected Earth mesh radius");
     prime=globe.InverseTransformDirection((Vector3)(b.GetWorldSurfacePosition(0,0,0)-b.position).normalized);
     east=globe.InverseTransformDirection((Vector3)(b.GetWorldSurfacePosition(0,90,0)-b.position).normalized);
     north=globe.InverseTransformDirection((Vector3)(b.GetWorldSurfacePosition(90,0,0)-b.position).normalized);
     shader=Shader.Find("Legacy Shaders/Transparent/Diffuse");
     if(shader==null)shader=Shader.Find("Unlit/Transparent");
     if(shader==null||!shader.isSupported)throw new InvalidOperationException("no transparent shader");
     Lab.Log("S2 true colour 2021 / scaled radius="+radius+" layer="+layer+" shader="+shader.name+" cache="+folder);
   }
   Vector3 Direction(double lat,double lon){
     double a=lat*Math.PI/180,b=lon*Math.PI/180;
     return (float)(Math.Cos(a)*Math.Cos(b))*prime+(float)(Math.Cos(a)*Math.Sin(b))*east+(float)Math.Sin(a)*north;
   }
   Mesh Shape(int lat,int lon,int z){
     int n=z==0?100:24;
     double scale=z==0?.2:z;
     Mesh m=new Mesh();m.name="VLEO earth patch";
     Vector3[] v=new Vector3[(n+1)*(n+1)], normals=new Vector3[v.Length];
     Vector2[] uv=new Vector2[v.Length];
     int[] tri=new int[6*n*n];
     int k=0;
     // 12 m rendering bias for depth separation, overlay follows the scaled sphere.
     float r=(float)(radius*(1+(z==0?6.0:z==1?12.0:z==2?24.0:36.0)/6371000.0));
     for(int i=0;i<=n;i++)for(int j=0;j<=n;j++){
       int o=i*(n+1)+j;
       double x=(double)j/n,y=(double)i/n;
       Vector3 point=Direction((lat+y)/scale,(lon+x)/scale);
       normals[o]=point;v[o]=r*point;uv[o]=new Vector2((float)x,(float)y);
       if(i==n||j==n)continue;
       tri[k++]=o;tri[k++]=o+n+1;tri[k++]=o+1;
       tri[k++]=o+1;tri[k++]=o+n+1;tri[k++]=o+n+2;
     }
     if(Vector3.Dot(Vector3.Cross(v[tri[1]]-v[0],v[tri[2]]-v[0]),v[0])<0)
       for(int i=0;i<k;i+=3){int tmp=tri[i+1];tri[i+1]=tri[i+2];tri[i+2]=tmp;}
     m.vertices=v;m.normals=normals;m.uv=uv;m.triangles=tri;m.RecalculateBounds();
     m.UploadMeshData(true);return m;
   }
   // WorldCover's offshore validity mask ends in large squares. Use one deep-water
   // material for missing ocean and the dark-blue part of the adjacent shelf.
   // Source WMS data remain unchanged. Do not treat rendered water as observations.
   static void Ocean(Texture2D t,int a,int b,int z){
     if(a/z<30||a/z>50||b/z < -14||b/z>1)return;
     var px=t.GetPixels32(0);
     Color32 sea=new Color32(11,23,36,186);
     for(int i=0,n=t.width*t.height;i<n;i++){
        Color32 c=px[i];
        if(c.a==0){px[i]=sea;continue;}
        if(c.b<=c.r+3||c.g<=c.r||c.b+3<c.g||c.r>=54)continue;
        if(c.r<=30 && c.b-c.r>=9 && c.b>=c.g){px[i]=sea;continue;}
        int k=Math.Min(24,Math.Min(54-c.r,(c.b-c.r-3)*4));
        if(c.g>c.b)k=k*(4+c.b-c.g)/4;
        int f=24-k;
        px[i]=new Color32((byte)((c.r*f+sea.r*k)/24),(byte)((c.g*f+sea.g*k)/24),(byte)((c.b*f+sea.b*k)/24),(byte)((c.a*f+sea.a*k)/24));
     }
     t.SetPixels32(px,0);
   }
   void Add(string key,int lat,int lon,int z){
     Patch p=new Patch();
     try{
       double scale=z==0?.2:z;
       p.a=(lat+.5)/scale;p.b=(lon+.5)/scale;p.z=z;p.local=Direction(p.a,p.b);
       p.tex=new Texture2D(2,2,TextureFormat.RGBA32,true,false);
       p.tex.name=(z==0?"NASA BMNG ":"S2 ")+lat+"/"+lon+"/"+z;
       int expected=z==0?1200:2048;
       if(!p.tex.LoadImage(File.ReadAllBytes(key),false)||p.tex.width!=expected||p.tex.height!=expected)throw new IOException("invalid map PNG");
       if(z>0)Ocean(p.tex,lat,lon,z);
       p.tex.Apply(true,true);
       p.tex.wrapMode=TextureWrapMode.Clamp;p.tex.filterMode=FilterMode.Trilinear;p.tex.anisoLevel=4;p.tex.mipMapBias=-.45f;
       p.mat=new Material(shader);p.mat.mainTexture=p.tex;
       p.mat.renderQueue=2220+z;
       p.obj=new GameObject(p.tex.name);
       p.obj.layer=layer;p.obj.transform.SetParent(globe,false);
       p.mesh=Shape(lat,lon,z);
       p.obj.AddComponent<MeshFilter>().sharedMesh=p.mesh;
       var mr=p.obj.AddComponent<MeshRenderer>();mr.sharedMaterial=p.mat;
       mr.shadowCastingMode=ShadowCastingMode.Off;mr.receiveShadows=false;
       loaded.Add(key,p);
       if(loaded.Count==1)Lab.Log("First Earth tile "+key+" format="+p.tex.format+" mip levels="+p.tex.mipmapCount+" bounds="+mr.bounds);
     }catch(Exception e){p.Clear();bad.Add(key);Lab.Log("Skipped S2 tile "+key+" "+e.Message);}
   }
   static double LonGap(double y,double b){return Math.Abs(Math.IEEERemainder(y-b,360));}
   static int Wrap(int j,int half){return ((j+half)%(2*half)+2*half)%(2*half)-half;}
   static double Dist(double x,double y,double a,double b,double cs){
     double dx=(x-a),dy=LonGap(y,b)*cs;return Math.Sqrt(dx*dx+dy*dy);
   }
   static double Separation(double x,double y,double a,double b){
     double r=Math.PI/180;
     double u=Math.Sin((x-a)*r*.5),v=Math.Sin((y-b)*r*.5);
     return 2*Math.Asin(Math.Min(1,Math.Sqrt(Math.Max(0,u*u+Math.Cos(x*r)*Math.Cos(a*r)*v*v))))/r;
   }
   public void Update(Vessel v,LabFrame f){
     if(failure||Time.realtimeSinceStartup<nextLoad)return;
     try{
       if(!requested||v==null||!Lab.Earth(v.mainBody)||f.h<140000||f.h>650000||MapView.MapIsEnabled||(!Directory.Exists(folder)&&!Directory.Exists(world))){
         if(showing)foreach(Patch p in loaded.Values)p.obj.SetActive(false);
         showing=false;state="RSS 16K";nextLoad=Time.realtimeSinceStartup+.25f;return;
       }
       if(globe==null)Init(v.mainBody);
       double ut=Planetarium.GetUniversalTime();
       if(Math.Abs(nextScan-ut)<.4)return;
       double x=f.latitude,y=f.longitude,cs=Math.Max(.18,Math.Cos(x*Math.PI/180)),span=1.2+f.h/1000000.0*5.9;
       Vector3 sun=globe.InverseTransformDirection((Vector3)(Planetarium.fetch.Sun.position-v.mainBody.position).normalized);
       Quaternion patchFrame=Quaternion.identity;
       if(f.pose.active){
         Vector3 n=globe.InverseTransformDirection((Vector3)f.ez);
         Vector3 e=globe.InverseTransformDirection((Vector3)f.ey);
         patchFrame=Quaternion.LookRotation(n,e)*Quaternion.Inverse(Quaternion.LookRotation(north,east));
         sun=Quaternion.Inverse(patchFrame)*sun;
       }
       var old=new List<string>();bool core=false,detail=false,global=false;fine=false;
       int nFine=0;
       foreach(var kv in loaded){
         Patch p=kv.Value;double d=Dist(x,y,p.a,p.b,cs);
         if(p.z==0)d=Separation(x,y,p.a,p.b);
         if(d>(p.z==0?span+6.5:p.z==1?span+1.20:p.z==2?2.05:1.05)){old.Add(kv.Key);continue;}
         if(p.z!=0)nFine++;
         p.obj.transform.localRotation=patchFrame;
         float light=Vector3.Dot(sun,p.local);
         bool day=light>.04f;
         if(p.obj.activeSelf!=day)p.obj.SetActive(day);
         if(day && p.mat.HasProperty("_Color")){
           float alpha=Mathf.SmoothStep(0f,1f,(light-.04f)/.22f)*Mathf.SmoothStep(0f,1f,(float)(span+(p.z==0?6.0:1.10)-d));
           p.mat.color=new Color(1,1,1,alpha);
         }
         if(p.z==0){if(day&&Math.Abs(p.a-x)<=2.5&&LonGap(p.b,y)<=2.5)global=true;}
         else if(day&&Math.Abs(p.a-x)<=.5/p.z&&LonGap(p.b,y)<=.5/p.z){core=true;if(p.z>1)fine=true;if(p.z>2)detail=true;}
       }
       foreach(string key in old){loaded[key].Clear();loaded.Remove(key);}
       showing=loaded.Count>0;
       state=detail?"S2 14m":fine?"S2 27m":(core?"S2 54m":(global?"BMNG 500m":"RSS 16K"));
       string best=null;double score=100;int la=0,lo=0,level=1;
       // All-longitude band test covers the anti-meridian and the spherical polar caps.
       for(int i=Math.Max(-18,(int)Math.Floor((x-span-6)/5));i<=Math.Min(17,(x+span+6)/5);i++)
       for(int j=-36;j<36;j++){
         double d=Separation(x,y,5*i+2.5,5*j+2.5);
         if(d>span+5.2)continue;
         double rank=d*.20+(d<3.6?-.8:1.1);
         if(rank>=score)continue;
         string path=Path.Combine(world,i+"_"+j+".png");
         if(loaded.ContainsKey(path)||bad.Contains(path)||!File.Exists(path))continue;
         score=rank;best=path;la=i;lo=j;level=0;
       }
       if(nFine<128){
       for(int i=(int)Math.Floor(x-span);i<=x+span;i++)
       for(int j=(int)Math.Floor(y-span/cs);j<=y+span/cs;j++){
         double d=Dist(x,y,i+.5,j+.5,cs);
         if(d>span+.55||d>=score)continue;
         string path=Path.Combine(folder,"z1",i+"_"+Wrap(j,180)+".png");
         if(loaded.ContainsKey(path)||bad.Contains(path)||!File.Exists(path))continue;
         score=d;best=path;la=i;lo=Wrap(j,180);level=1;
       }
       // Resolve only the small subset of locally cached cells near the subpoint.
       bool narrow=FlightCamera.fetch!=null && FlightCamera.fetch.mainCamera.fieldOfView<24;
       for(int z=2;z<=4;z*=2){
         double focus=z==2?(narrow?.15:1.12):(narrow?.02:1.40);
         double reach=z==2?1.55:.82;
         for(int i=(int)Math.Floor(z*(x-reach));i<=z*(x+reach);i++)
         for(int j=(int)Math.Floor(z*(y-reach/cs));j<=z*(y+reach/cs);j++){
           double d=Dist(x,y,(i+.5)/z,(j+.5)/z,cs);
           if(d>reach||d+focus>=score)continue;
           string path=Path.Combine(folder,"z"+z,i+"_"+Wrap(j,180*z)+".png");
           if(loaded.ContainsKey(path)||bad.Contains(path)||!File.Exists(path))continue;
           score=d+focus;best=path;la=i;lo=Wrap(j,180*z);level=z;
         }
       }
       }
       if(best!=null){Add(best,la,lo,level);nextLoad=Time.realtimeSinceStartup+(level==0?.025f:.06f);}
       else {nextScan=ut;nextLoad=Time.realtimeSinceStartup+.12f;}
     }catch(Exception e){failure=true;Dispose();state="RSS 16K";Lab.Log("S2 fallback "+e);}
   }
 }
}
