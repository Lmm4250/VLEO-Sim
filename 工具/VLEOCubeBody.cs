using System;
using System.Collections.Generic;
using UnityEngine;
namespace VLEOOrbitLab {
  // Right-handed physical axes B=(local +X,+Z,+Y). Model built in metres.
  public sealed class VLEOCubeBody : PartModule {
    static readonly Vector3 X=Vector3.right, Y=Vector3.up, Z=Vector3.forward;
    const int Al=0, Black=1, Blue=2, Gold=3, Silver=4, Glass=5, Cap=6, Foil=7;
    static readonly Color32[] palette={
      new Color32(202,211,220,255),new Color32(26,32,41,255),new Color32(36,72,133,255),
      new Color32(240,182,75,255),new Color32(214,227,240,255),new Color32(12,53,84,255),
      new Color32(229,229,221,255),new Color32(151,105,43,255)
    };
    readonly List<Vector3> vertices=new List<Vector3>(), normals=new List<Vector3>();
    readonly List<int>[] ix=new List<int>[palette.Length];
    GameObject model;Mesh mesh;Material[] mats;
    [KSPField(isPersistant=true)] public double hx,hy,hz;
    [KSPField(isPersistant=true)] public double polarVolts;
    [KSPField(isPersistant=true)] public bool loadedH,unloading;
    [KSPField(isPersistant=true)] public bool hasTemp;
    [KSPField(isPersistant=true)] public string wallState="";
    [KSPField(isPersistant=true)] public string injectionPrior="";
    // Copy the public per-radio settings. Never edit RealAntennas' global TechLevelInfo table.
    internal void SmallRadio(){
      foreach(PartModule m in part.Modules)if(m.moduleName=="ModuleRealAntenna"){
        try{
          var radio=m.GetType().GetField("RAAntenna").GetValue(m);
          var slot=radio.GetType().GetField("TechLevelInfo");
          var template=slot.GetValue(radio);var t=template.GetType();
          var copy=Activator.CreateInstance(t);
          foreach(var field in t.GetFields(System.Reflection.BindingFlags.Public|System.Reflection.BindingFlags.Instance))
            field.SetValue(copy,field.GetValue(template));
          var idle=t.GetField("BasePower");
          idle.SetValue(copy,.24f);slot.SetValue(radio,copy);
          m.GetType().GetField("sIdlePowerConsumed").SetValue(m,"0.24 Watts");
          double tx=Convert.ToDouble(radio.GetType().GetProperty("PowerDrawLinear").GetValue(radio,null));
          m.GetType().GetField("sActivePowerConsumed").SetValue(m,(.24+tx/1000).ToString("F2",Lab.CI)+" Watts");
          Lab.Log("RA 2U receive W="+idle.GetValue(copy)+" previous="+idle.GetValue(template)+" transmit overhead W="+tx/1000);
        }catch(Exception e){Lab.Log("RA radio settings unavailable: "+e.Message);}
      }
    }
    bool installed,seeded;
    int count;
    void LatePhysics(){
      if(part==null || part.rb==null || vessel==null || vessel.packed || vessel.rootPart!=part || vessel.parts.Count!=1 || vessel.vesselName!="VLEO-01")return;
      var rb=part.rb;
      if(count<5||count==201||count==300)
        Lab.Log("Cube pre-PhysX "+count+" UT="+Planetarium.GetUniversalTime().ToString("R",Lab.CI)+" rbMass="+rb.mass*1000+" tensor="+(rb.inertiaTensor*1000f).ToString("F7")+" q="+rb.rotation.ToString("F4"));
      Calibrate(part);
      if(!seeded && Lab.Cube && !Lab.Flag("-vleoslew") && Lab.folder!=""&&Lab.folder==HighLogic.SaveFolder && Lab.Earth(vessel.mainBody)){
        var r=vessel.CoMD-vessel.mainBody.position;
        var normal=Vector3d.Cross(r,vessel.obt_velocity);
        if(normal.magnitude>1e8){
          var q=Quaternion.LookRotation(normal.normalized,-r.normalized);
          rb.transform.rotation=q;rb.rotation=q;rb.angularVelocity=Lab.Flag("-vleopulse")?Vector3.zero:(Vector3)(normal/r.sqrMagnitude);
          seeded=true;Lab.Log("Cube one-time initialization q="+q.ToString("F4")+" w="+rb.angularVelocity.ToString("F7"));
        }
      }
      count++;
    }
    internal Settings setup;
    static Vector3 Local(Vector3d x){return new Vector3((float)x.x,(float)x.z,(float)x.y);}
    internal static void Calibrate(Part p) {
      if(p==null||p.rb==null)return;
      var module=p.FindModuleImplementing<VLEOCubeBody>();
      if(module==null)return;
      if(module.setup==null)module.setup=new Settings();
      var cfg=module.setup;
      var rb=p.rb;
      rb.angularDrag=0;rb.drag=0;rb.sleepThreshold=0;
      rb.centerOfMass=Local(cfg.com);
      // B to Unity local swaps Y/Z. Rotation axes are axial vectors.
      Att q=cfg.toBody;
      rb.inertiaTensorRotation=new Quaternion(-(float)q.x,-(float)q.z,-(float)q.y,(float)q.w);
      rb.inertiaTensor=Local(cfg.principal)*.001f;
    }
    void Quad(int color,Vector3 a,Vector3 b,Vector3 c,Vector3 d,Vector3 normal) {
      int i=vertices.Count;
      vertices.Add(a);vertices.Add(b);vertices.Add(c);vertices.Add(d);
      for(int j=0;j<4;j++)normals.Add(normal);
      if(Vector3.Dot(Vector3.Cross(b-a,c-a),normal)>0)ix[color].AddRange(new[]{i,i+1,i+2,i,i+2,i+3});
      else ix[color].AddRange(new[]{i,i+2,i+1,i,i+3,i+2});
    }
    void Face(int color,Vector3 centre,Vector3 u,Vector3 v,Vector3 n) {
      Quad(color,centre-u-v,centre+u-v,centre+u+v,centre-u+v,n);
    }
    void Block(int color,Vector3 centre,Vector3 a,Vector3 b,Vector3 c){
      foreach(float e in new[]{-1f,1f}){
        Face(color,centre+a*e,b,c,a.normalized*e);
        Face(color,centre+b*e,c,a,b.normalized*e);
        Face(color,centre+c*e,a,b,c.normalized*e);
      }
    }
    void Ring(int color,Vector3 pos,Vector3 n,float inner,float outer,float height,int count) {
      Vector3 x=Vector3.Cross(n,Mathf.Abs(n.x)<.8f?X:Y).normalized,z=Vector3.Cross(n,x);
      for(int j=0;j<count;j++){
        float a=2*Mathf.PI*j/count,b=2*Mathf.PI*(j+1)/count;
        Vector3 u=x*Mathf.Cos(a)+z*Mathf.Sin(a),v=x*Mathf.Cos(b)+z*Mathf.Sin(b),q=pos+height*n;
        Quad(color,q+inner*u,q+inner*v,q+outer*v,q+outer*u,n);
        Quad(color,pos+u*outer,pos+v*outer,q+v*outer,q+u*outer,(u+v).normalized);
        if(inner>0)Quad(color,pos+u*inner,pos+v*inner,q+v*inner,q+u*inner,-(u+v).normalized);
      }
    }
    void Tile(Vector3 n,Vector3 u,Vector3 v,float a,float b,float w,float h){
      Vector3 t=n*.04725f+u*a+v*b;
      Block(Blue,t,u*w,v*h,n*.00034f);
      for(int j=-3;j<=3;j++)Face(4,t+n*.00037f+u*(w*j*.246f),u*.000047f,v*h*.99f,n);
      Face(7,t+n*.00039f,u*w,v*.00025f,n);
      foreach(float e in new[]{-1f,1f})Block(Gold,t+n*.0004f+v*(e*h*.96f),u*.0017f,v*.00056f,n*.00007f);
    }
    void Build(){
      for(int i=0;i<ix.Length;i++)ix[i]=new List<int>();
      Block(Black,Vector3.zero,X*.0995f,Y*.0465f,Z*.0465f);
      foreach(float sy in new[]{-1f,1f})foreach(float sz in new[]{-1f,1f}){
        Block(Al,Y*(sy*.046f)+Z*(sz*.046f),X*.1f,Y*.004f,Z*.004f);
        foreach(float x in new[]{-.09f,-.008f,.008f,.09f}){
          Ring(Black,X*x+Y*(sy*.0498f)+Z*(sz*.046f),Y*sy,.0005f,.00165f,.00024f,10);
          Ring(Black,X*x+Y*(sy*.046f)+Z*(sz*.0498f),Z*sz,.0005f,.00165f,.00024f,10);
        }
      }
      foreach(Vector3 n in new[]{Z,-Z,-Y,Y}){
        Vector3 b=Vector3.Cross(n,X);
        foreach(float x in new[]{-.0965f,0,.0965f})Block(Al,X*x+n*.047f,X*.0025f,b*.043f,n*.002f);
        foreach(float side in new[]{-1f,1f})Block(Gold,n*.047f+b*(.0407f*side),X*.094f,b*.00055f,n*.00045f);
        for(int i=0;i<4;i++){
          float x=(i-1.5f)*.046f;
          if(n==Y && (i==1||i==2))continue;
          for(int j=0;j<2;j++)Tile(n,X,b,x,(j-.5f)*.039f,.0218f,.0185f);
        }
      }
      // Black optical baffle flush with the nadir panel, surrounded by foil.
      Block(Foil,Y*.0462f,X*.045f,Z*.040f,Y*.0007f);
      Ring(Gold,Y*.0469f,Y,.029f,.0365f,.0012f,48);
      Ring(Black,Y*.0469f,Y,.022f,.0295f,.003f,48);
      Ring(Glass,Y*.0469f,Y,0,.022f,.00095f,48);
      Ring(Blue,Y*.0479f,Y,0,.013f,.00015f,40);
      Ring(Silver,Y*.0481f+X*.008f+Z*.007f,Y,0,.002f,.00002f,16);
      foreach(float e in new[]{-1f,1f}){
        Vector3 n=X*e;
        Block(Al,n*.099f,Y*.041f,Z*.041f,X*.00052f);
        Block(Black,n*.09955f,Y*.038f,Z*.038f,X*.00016f);
        if(e<0){
          Block(Gold,n*.09978f,Y*.029f,Z*.029f,X*.00009f);
          Block(Cap,n*.0999f,Y*.026f,Z*.026f,X*.00009f);
          Ring(Gold,n*.09999f+Z*.004f,n,0,.0012f,.00001f,10);
        }else{
          Ring(Gold,n*.09975f,n,.014f,.016f,.00023f,28);
          Ring(Glass,n*.09977f,n,0,.0135f,.00015f,28);
          for(int j=-3;j<=3;j++)Block(Al,n*.09983f+Y*.027f+Z*(j*.007f),X*.00012f,Y*.0045f,Z*.001f);
        }
      }
      model=new GameObject("VLEO / 2U body");model.transform.SetParent(part.transform,false);model.layer=part.gameObject.layer;
      mesh=new Mesh();mesh.name="VLEO2U 20x10x10 cm";mesh.SetVertices(vertices);mesh.SetNormals(normals);
      mesh.subMeshCount=ix.Length;for(int i=0;i<ix.Length;i++)mesh.SetTriangles(ix[i],i);
      mesh.RecalculateBounds();model.AddComponent<MeshFilter>().sharedMesh=mesh;
      var renderer=model.AddComponent<MeshRenderer>();mats=new Material[palette.Length];
      Shader diffuse=Shader.Find("Legacy Shaders/Diffuse");
      for(int i=0;i<mats.Length;i++){mats[i]=new Material(diffuse);mats[i].color=palette[i];}
      renderer.sharedMaterials=mats;
      model.AddComponent<BoxCollider>().size=new Vector3(.2f,.1f,.1f);
    }
    public override void OnStart(StartState state){
      base.OnStart(state);
      if(!HighLogic.LoadedSceneIsFlight||model!=null||part==null)return;
      foreach(Renderer r in part.GetComponentsInChildren<Renderer>())if(r is MeshRenderer||r is SkinnedMeshRenderer)r.enabled=false;
      foreach(Collider col in part.GetComponentsInChildren<Collider>())col.enabled=false;
      Build();Calibrate(part);
      TimingManager.FixedUpdateAdd(TimingManager.TimingStage.BetterLateThanNever,LatePhysics);
      installed=true;
      Lab.Log("2U geometry created. Vertices="+vertices.Count+" size m="+mesh.bounds.size.ToString("F5"));
    }
    void OnDestroy(){
      if(installed)TimingManager.FixedUpdateRemove(TimingManager.TimingStage.BetterLateThanNever,LatePhysics);
      if(mesh!=null)UnityEngine.Object.Destroy(mesh);
      if(mats!=null)foreach(var m in mats)if(m!=null)UnityEngine.Object.Destroy(m);
    }
  }
}
