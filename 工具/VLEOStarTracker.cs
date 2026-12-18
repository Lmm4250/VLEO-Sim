// Shared camera and blind attitude solver. No KSP, Unity or external library references.
// Compile with /define:STAR_CLI /target:exe for bulk or interactive replay.
using System;
using System.IO;
using System.Collections.Generic;
using System.Globalization;
namespace VLEOOrbitLab {
 internal sealed class StarPoint {
  internal double U,V,Electrons;
 }
 internal sealed class StarFrame {
  internal double[] Q={1,0,0,0};
  internal bool Valid;
  internal double ResidualPx=-1;
  internal int Matched;
  internal List<StarPoint> Points=new List<StarPoint>();
  internal int Count {get{return Points.Count;}}
 }
 internal sealed class StarTracker {
  static readonly CultureInfo CI=CultureInfo.InvariantCulture;
  const double Deg=Math.PI/180.0;
  struct V {
   internal double x,y,z;
   internal V(double X,double Y,double Z){x=X;y=Y;z=Z;}
   internal V(double[] a):this(a[0],a[1],a[2]){}
   public static V operator +(V a,V b){return new V(a.x+b.x,a.y+b.y,a.z+b.z);}
   public static V operator -(V a,V b){return new V(a.x-b.x,a.y-b.y,a.z-b.z);}
   public static V operator *(double s,V a){return new V(s*a.x,s*a.y,s*a.z);}
   internal double Dot(V b){return x*b.x+y*b.y+z*b.z;}
   internal V Cross(V b){return new V(y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x);}
   internal double Norm {get{return Math.Sqrt(Dot(this));}}
   internal V Unit {get{double n=Norm;if(!(n>1e-12))throw new InvalidDataException("Empty tracker vector");return (1/n)*this;}}
   internal V Rotate(double[] q,bool inverse){
    V u=new V(q[1],q[2],q[3]),c=2*u.Cross(this);
    return this+(inverse?-q[0]:q[0])*c+u.Cross(c);
   }
   internal V Unturn(V angle){
    double t=angle.Norm;
    if(t<1e-10)return this-angle.Cross(this);
    V axis=(1/t)*angle;
    return Math.Cos(t)*this-Math.Sin(t)*axis.Cross(this)+((1-Math.Cos(t))*axis.Dot(this))*axis;
   }
  }
  sealed class RandomSource {
   uint state;
   internal RandomSource(uint seed){state=seed==0?1:seed;for(int i=0;i<12;i++)Next();}
   internal uint Next(){
    uint x=state;
    x^=x<<13;x^=x>>17;x^=x<<5;
    return state=x;
   }
   double Uniform(){return (Next()+.5)/4294967296.0;}
   double Normal(){return Math.Sqrt(-2*Math.Log(Uniform()))*Math.Cos(2*Math.PI*Uniform());}
   internal V Triple(){return new V(Normal(),Normal(),Normal());}
   static double LogFact(int k){
    if(k<12){double f=1;for(int i=2;i<=k;i++)f*=i;return Math.Log(f);}
    double u=1.0/k;
    return (k+.5)*Math.Log(k)-k+.9189385332046727+u*(1.0/12-u*u/360);
   }
   internal int Poisson(double mu){
    if(mu<=0)return 0;
    if(mu<30){
     double t=Math.Exp(-mu),p=1;int n=-1;
     do{p*=Uniform();n++;}while(p>t);
     return n;
    }
    // Hoermann's transformed rejection sampler (PTRS).
    double b=.931+2.53*Math.Sqrt(mu),a=-.059+.02483*b;
    double inv=1.1239+1.1328/(b-3.4),vr=.9277-3.6224/(b-2);
    for(;;){
     double u=Uniform()-.5,v=Uniform(),s=.5-Math.Abs(u);
     double candidate=Math.Floor((2*a/s+b)*u+mu+.43);
     if(candidate<0||candidate>int.MaxValue)continue;
     int k=(int)candidate;
     if(s>=.07&&v<=vr)return k;
     if(s<.013&&v>s)continue;
     if(Math.Log(v*inv/(a/(s*s)+b))<=-mu+k*Math.Log(mu)-LogFact(k))return k;
    }
   }
  }
  static double Phi(double x){
   // Normal CDF. Pixel integration uses edge differences.
   if(x<-8)return 0;if(x>8)return 1;
   double t=1/(1+.2316419*Math.Abs(x));
   double tail=.3989422804014327*Math.Exp(-.5*x*x)*t*(.319381530+t*(-.356563782+t*(1.781477937+t*(-1.821255978+t*1.330274429))));
   return x>=0?1-tail:tail;
  }
  struct Source {
   internal int Id;
   internal double U,V;
  }
  struct Pair {
   internal int a,b;
   internal Pair(int x,int y){a=x;b=y;}
  }
  readonly V[] catalog;
  readonly double[] magnitude;
  readonly V axisX,axisY,axisZ,mount,common;
  readonly int seed,n,well;
  readonly double f,centre,psf,sigma,dwell,background,read,cut,magLimit,flux6;
  readonly bool aberration;
  readonly int[] pixels;
#if STAR_CLI
  int[] scoring;
#endif
  readonly int[] lookup=new int[65536];
  double[] cdf;
  int minimum;
  readonly Dictionary<int,List<Pair>> pairs=new Dictionary<int,List<Pair>>();
  readonly Dictionary<int,List<int>> cells=new Dictionary<int,List<int>>();
  const double Bin=.00015;
  static int Cell(double x){return (int)Math.Floor((x+1)*96);}
  static int Key(int x,int y,int z){return (x<<16)+(y<<8)+z;}
  static double[] Numbers(string s){
   string[] split=s.Split(new char[]{' ',',','\t'},StringSplitOptions.RemoveEmptyEntries);
   double[] a=new double[split.Length];
   for(int k=0;k<a.Length;k++)a[k]=double.Parse(split[k],CI);
   return a;
  }
  readonly Dictionary<string,double[]> config=new Dictionary<string,double[]>();
  double Get(string key,double lo,double hi){
   double[] a;
   if(!config.TryGetValue(key,out a)||a.Length!=1||!(a[0]>=lo&&a[0]<=hi))throw new InvalidDataException("Bad "+key);
   return a[0];
  }
  V Vector(string key){
   double[] a;
   if(!config.TryGetValue(key,out a)||a.Length!=3)throw new InvalidDataException("Bad "+key);
   return new V(a);
  }
  internal StarTracker(string root,string physics,int flightSeed,string cameraFile)
   :this(Path.Combine(root,"工具","NASA42","upstream","Model","Skymap07.txt"),physics+"\n"+File.ReadAllText(cameraFile),flightSeed,true){}
  StarTracker(string skyPath,string settings,int flightSeed,bool standalone){
   foreach(string text in settings.Split('\n')){
    string line=text.Trim();
    if(!line.StartsWith("star_",StringComparison.Ordinal))continue;
    int j=line.IndexOf('=');
    if(j>0)config.Add(line.Substring(0,j).Trim(),Numbers(line.Substring(j+1)));
   }
   seed=flightSeed;
   axisZ=Vector("star_axis_B").Unit;
   axisX=(Math.Abs(axisZ.y)<.95?new V(0,1,0):new V(1,0,0)).Cross(axisZ).Unit;
   axisY=axisZ.Cross(axisX);mount=1e-6*Vector("star_mount_urad");
   common=(1e-6*Get("star_common_urad",0,10000))*new RandomSource(unchecked((uint)seed*2654435761u+53)).Triple();
   sigma=1e-6*Get("star_sigma_urad",0,10000);
   n=(int)Get("star_pixels",64,2048);
   if(n!=config["star_pixels"][0])throw new InvalidDataException("Noninteger star detector width");
   centre=(n-1)*.5;
   f=.5*n/Math.Tan(Get("star_fov_deg",2,45)*.5*Deg);
   magLimit=Get("star_mag_limit",-2,7.5);
   dwell=.001*Get("star_exposure_ms",.01,20);
   flux6=Get("star_mag6_e_ms",0,5000)*1000*dwell;
   psf=Get("star_pixel_psf_px",.4,3);
   read=Get("star_read_e",0,100);
   background=dwell*Get("star_background_e_s",0,10000);
   well=(int)Get("star_well_e",100,1e6);
   cut=background+Get("star_detection_sigma",3,15)*Math.Sqrt(read*read+background);
   aberration=Get("star_aberration",0,1)==1&&Get("star_precompensated",0,1)!=1;
   pixels=new int[n*n];PrepareNoise();
   string[] lines=File.ReadAllLines(skyPath);
   int count=int.Parse(lines[0],CI);
   if(lines.Length!=count+1)throw new InvalidDataException("Incomplete star catalog");
   catalog=new V[count];magnitude=new double[count];
   var bright=new List<int>();
   double maxSep=2*Math.Sin(Math.Atan((n*.71)/f));
   double angle=-99.950408751145*Deg,ca=Math.Cos(angle),sa=Math.Sin(angle);
   for(int i=0;i<count;i++){
    double[] values=Numbers(lines[i+1]);magnitude[i]=values[3];
    V p=new V(values).Unit;
    p=catalog[i]=new V(ca*p.x-sa*p.y,sa*p.x+ca*p.y,p.z);
    if(magnitude[i]>magLimit)continue;
    int hash=Key(Cell(p.x),Cell(p.y),Cell(p.z));
    List<int> stars;
    if(!cells.TryGetValue(hash,out stars))cells[hash]=stars=new List<int>();
    stars.Add(i);
    if(magnitude[i]>5.5)continue;
    foreach(int j in bright){
     double d2=2*(1-p.Dot(catalog[j]));
     if(d2<.0004||d2>maxSep*maxSep)continue;
     int bin=(int)(Math.Sqrt(d2)/Bin);
     List<Pair> list;
     if(!pairs.TryGetValue(bin,out list))pairs[bin]=list=new List<Pair>();
     list.Add(new Pair(i,j));
    }
    bright.Add(i);
   }
  }
  void PrepareNoise(){
   // Rounded read noise + Poisson sky/dark charge. Sample the mixture at every
   // pixel, including empty sky. A lookup brackets each exact discrete quantile.
   int limit=(int)(background+12*Math.Sqrt(background+1)+16);
   minimum=-(int)(8*read)-1;
   cdf=new double[limit-2*minimum+2];
   for(int k=0;k<cdf.Length;k++){
    double p=Math.Exp(-background),sum=0;
    for(int j=0;j<=limit;j++){
     double d=k+minimum+.5-j;
     sum+=p*(read>0?Phi(d/read):(d>=0?1:0));
     p*=background/(1+j);
    }
    cdf[k]=sum;
   }
   cdf[cdf.Length-1]=1;
   int ix=0;
   for(int j=0;j<lookup.Length;j++){
    while(cdf[ix]<=j/65536.0)ix++;
    lookup[j]=ix;
   }
  }
  void Background(RandomSource rng){
   for(int i=0;i<pixels.Length;i++){
    uint bits=rng.Next();
    int k=lookup[bits>>16];
    double p=(bits+.5)/4294967296.0;
    while(p>=cdf[k])k++;
    pixels[i]=minimum+k;
   }
  }
  void Expose(double u,double v,double sx,double sy,double photons,RandomSource rng){
   int left=Math.Max(0,(int)Math.Floor(u-4*sx)),right=Math.Min(n-1,(int)Math.Ceiling(u+4*sx));
   int low=Math.Max(0,(int)Math.Floor(v-4*sy)),high=Math.Min(n-1,(int)Math.Ceiling(v+4*sy));
   if(left>right||low>high)return;
   double[] column=new double[right-left+1];
   double prev=Phi((left-.5-u)/sx);
   for(int x=left;x<=right;x++){
    double next=Phi((x+.5-u)/sx);
    column[x-left]=(next-prev)*photons;prev=next;
   }
   prev=Phi((low-.5-v)/sy);
   for(int y=low;y<=high;y++){
    double next=Phi((y+.5-v)/sy);
    for(int x=left;x<=right;x++){
     int index=y*n+x;
     pixels[index]=Math.Min(well,pixels[index]+rng.Poisson((next-prev)*column[x-left]));
    }
    prev=next;
   }
  }
  V Camera(V a){return new V(axisX.Dot(a),axisY.Dot(a),axisZ.Dot(a));}
  List<Source> Image(double ut,double[] q,V omega,V tilt,V rms,V beta){
   uint tick=unchecked((uint)(long)Math.Round(1000*ut));
   RandomSource rng=new RandomSource(unchecked(tick*2246822519u+(uint)seed*3266489917u+43));
   tilt=tilt+common+sigma*rng.Triple();
   Background(rng);
   List<Source> projected=new List<Source>();
   V w=Camera(omega.Unturn(tilt).Unturn(mount));
   double gamma=Math.Sqrt(1-beta.Dot(beta));
   double sigmaX=Math.Sqrt(psf*psf+f*f*(axisY.x*axisY.x*rms.x*rms.x+axisY.y*axisY.y*rms.y*rms.y+axisY.z*axisY.z*rms.z*rms.z));
   double sigmaY=Math.Sqrt(psf*psf+f*f*(axisX.x*axisX.x*rms.x*rms.x+axisX.y*axisX.y*rms.y*rms.y+axisX.z*axisX.z*rms.z*rms.z));
   if(!(sigmaX<=16&&sigmaY<=16))return projected;
   for(int i=0;i<catalog.Length;i++){
    if(magnitude[i]>magLimit)continue;
    V p=catalog[i];
    if(aberration){
     double b=p.Dot(beta);
     p=(1/(1+b))*(gamma*p+(1+b/(1+gamma))*beta);
    }
    V a=Camera(p.Rotate(q,true).Unturn(tilt).Unturn(mount));
    if(a.z<.5)continue;
    double x=a.x/a.z,y=a.y/a.z,u=f*x+centre,v=f*y+centre;
    V rate=a.Cross(w);
    double du=f*dwell*(rate.x-x*rate.z)/a.z,dv=f*dwell*(rate.y-y*rate.z)/a.z;
    if(Math.Abs(u-centre)>n*.5+4*sigmaX+Math.Abs(du)*.5||Math.Abs(v-centre)>n*.5+4*sigmaY+Math.Abs(dv)*.5)continue;
    projected.Add(new Source{Id=i,U=u,V=v});
    int samples=Math.Min(25,Math.Max(1,(int)Math.Ceiling(3*Math.Sqrt(du*du+dv*dv))));
    double electrons=flux6*Math.Pow(10,-.4*(magnitude[i]-6))*Math.Pow(a.z,4);
    for(int j=0;j<samples;j++){
     double t=(j+.5)/samples-.5;
     Expose(u+t*du,v+t*dv,sigmaX,sigmaY,electrons/samples,rng);
    }
   }
   return projected;
  }
  // The detector sees all pixels and its calibration, never a list of windows
  // or star centres. An edge, merged peak or saturated plateau may lose a star.
  internal StarFrame Extract(int[] image){
   if(image.Length!=n*n)throw new ArgumentException("Wrong detector shape");
   var frame=new StarFrame();
   double minFlux=Math.Max(20,9*Math.Sqrt(49*(read*read+background)));
   for(int y=3;y<n-3;y++)for(int x=3;x<n-3;x++){
    int j=y*n+x;int peak=image[j];
    if(peak<=cut||peak>=well)continue;
    bool maximum=true;
    for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++){
     int other=j+dy*n+dx;
     if(image[other]>peak||(image[other]==peak&&other<j))maximum=false;
    }
    if(!maximum)continue;
    double flux=0,xsum=0,ysum=0;
    for(int dy=-3;dy<=3;dy++)for(int dx=-3;dx<=3;dx++){
     double charge=image[j+dy*n+dx]-background;
     flux+=charge;xsum+=dx*charge;ysum+=dy*charge;
    }
    if(flux<minFlux||Math.Abs(xsum)>flux||Math.Abs(ysum)>flux)continue;
    frame.Points.Add(new StarPoint{U=x+xsum/flux,V=y+ysum/flux,Electrons=flux});
   }
   frame.Points.Sort((a,b)=>b.Electrons.CompareTo(a.Electrons));
   return frame;
  }
  int Nearest(V p,double gate){
   double best=gate*gate;int found=-1;
   int xmax=Cell(p.x+gate),ymax=Cell(p.y+gate),zmax=Cell(p.z+gate);
   for(int x=Cell(p.x-gate);x<=xmax;x++)for(int y=Cell(p.y-gate);y<=ymax;y++)for(int z=Cell(p.z-gate);z<=zmax;z++){
    List<int> list;
    if(!cells.TryGetValue(Key(x,y,z),out list))continue;
    foreach(int j in list){
     V delta=catalog[j]-p;
     double d=delta.Dot(delta);
     if(d<best){best=d;found=j;}
    }
   }
   return found;
  }
  // Davenport's q-method for Wahba's problem. A Jacobi diagonalisation
  // obtains the largest eigenvector even when roll is weakly constrained.
  double[] Wahba(V[] measured,List<StarPoint> spots,List<Pair> matches){
   double[,] h=new double[3,3];
   foreach(Pair pair in matches){
    V a=measured[pair.a],b=catalog[pair.b];
    double[] u={a.x,a.y,a.z},v={b.x,b.y,b.z};
    double weight=Math.Min(10000,spots[pair.a].Electrons);
    for(int i=0;i<3;i++)for(int j=0;j<3;j++)h[i,j]+=weight*u[i]*v[j];
   }
   double trace=h[0,0]+h[1,1]+h[2,2];
   double[,] k=new double[4,4],e=new double[4,4];
   k[0,0]=trace;
   for(int i=0;i<3;i++){
    int y=(i+1)%3,z=(i+2)%3;
    k[0,i+1]=k[i+1,0]=h[y,z]-h[z,y];
    for(int j=0;j<3;j++)k[i+1,j+1]=h[i,j]+h[j,i]-(i==j?trace:0);
   }
   for(int i=0;i<4;i++)e[i,i]=1;
   for(int sweep=0;sweep<14;sweep++){
    bool changed=false;
    for(int i=0;i<4;i++)for(int j=i+1;j<4;j++){
     if(Math.Abs(k[i,j])<1e-10)continue;
     changed=true;
     double angle=.5*Math.Atan2(2*k[i,j],k[i,i]-k[j,j]),c=Math.Cos(angle),s=Math.Sin(angle);
     for(int l=0;l<4;l++){
      double a=k[l,i],b=k[l,j];k[l,i]=c*a+s*b;k[l,j]=c*b-s*a;
      a=e[l,i];b=e[l,j];e[l,i]=c*a+s*b;e[l,j]=c*b-s*a;
     }
     for(int l=0;l<4;l++){
      double a=k[i,l],b=k[j,l];k[i,l]=c*a+s*b;k[j,l]=c*b-s*a;
     }
    }
    if(!changed)break;
   }
   int column=0;for(int i=1;i<4;i++)if(k[i,i]>k[column,column])column=i;
   double sign=e[0,column]<0?-1:1;
   double[] q=new double[4];for(int i=0;i<4;i++)q[i]=sign*e[i,column];
   return q;
  }
  List<Pair> Assign(V[] measured,double[] q,double tol){
   var matches=new List<Pair>();var used=new HashSet<int>();
   for(int k=0;k<measured.Length;k++){
    int id=Nearest(measured[k].Rotate(q,false),tol);
    if(id>=0&&used.Add(id))matches.Add(new Pair(k,id));
   }
   return matches;
  }
  static double Dot4(double[] p,double[] q){return Math.Abs(p[0]*q[0]+p[1]*q[1]+p[2]*q[2]+p[3]*q[3]);}
  // Blind lost-in-space solution. Only extracted spots and a public catalog
  // are accessible here. Pair hypotheses must predict other, unseeded stars.
  internal void Solve(StarFrame frame){
   int count=frame.Count;
   frame.Valid=false;frame.Matched=0;frame.ResidualPx=-1;frame.Q=new double[]{1,0,0,0};
   if(count<5||count>2000)return;
   V[] rays=new V[count];
   for(int i=0;i<count;i++){
    StarPoint point=frame.Points[i];
    rays[i]=(((point.U-centre)/f)*axisX+((point.V-centre)/f)*axisY+axisZ).Unit;
   }
   double tol=.55/f,screen=.28/f;
   int top=Math.Min(7,count),second=0;
   for(int i=0;i<top;i++)for(int j=i+1;j<top;j++){
    double chord=(rays[i]-rays[j]).Norm;
    if(chord<.02)continue;
    V a=rays[i],z=a.Cross(rays[j]).Unit,b=z.Cross(a);
    for(int bin=(int)((chord-screen)/Bin);bin<=(int)((chord+screen)/Bin);bin++){
     List<Pair> list;
     if(!pairs.TryGetValue(bin,out list))continue;
     foreach(Pair pair in list)for(int swap=0;swap<2;swap++){
      int ia=swap==0?pair.a:pair.b,ib=swap==0?pair.b:pair.a;
      V A=catalog[ia],Z=A.Cross(catalog[ib]).Unit,B=Z.Cross(A);
      // Two extra independent matches are required before a full attitude fit.
      var seed=new List<Pair>(4){new Pair(i,ia),new Pair(j,ib)};
      for(int l=0;l<Math.Min(count,10)&&seed.Count<4;l++){
       if(l==i||l==j)continue;
       V v=rays[l];int id=Nearest(v.Dot(a)*A+v.Dot(b)*B+v.Dot(z)*Z,tol);
       if(id<0||id==ia||id==ib||(seed.Count==3&&seed[2].b==id))continue;
       seed.Add(new Pair(l,id));
      }
      if(seed.Count<4)continue;
      double[] q=Wahba(rays,frame.Points,seed);
      var matches=Assign(rays,q,tol);
      if(matches.Count<5)continue;
      q=Wahba(rays,frame.Points,matches);
      matches=Assign(rays,q,.30/f);
      if(matches.Count<Math.Max(5,(int)Math.Ceiling(.40*count)))continue;
      q=Wahba(rays,frame.Points,matches);
      double sum=0;
      foreach(Pair m in matches){
       V residual=rays[m.a].Rotate(q,false)-catalog[m.b];
       sum+=residual.Dot(residual);
      }
      double rms=f*Math.Sqrt(sum/matches.Count);
      if(rms>.18)continue;
      bool different=Dot4(frame.Q,q)<1-1e-8;
      if(matches.Count>frame.Matched||(matches.Count==frame.Matched&&rms<frame.ResidualPx)){
       if(different)second=Math.Max(second,frame.Matched);
       frame.Matched=matches.Count;frame.Q=q;frame.ResidualPx=rms;
      } else if(different)second=Math.Max(second,matches.Count);
     }
    }
   }
   frame.Valid=frame.Matched>=5&&(second==0||frame.Matched-second>=2);
   if(!frame.Valid){frame.Matched=0;frame.ResidualPx=-1;frame.Q=new double[]{1,0,0,0};}
  }
  internal StarFrame Observe(double ut,double[] qIB,double[] omegaB,double[] tiltB,double[] rmsB,double[] betaI,double[] catalogToI){
   if(catalogToI!=null)throw new ArgumentException("Tracker catalog fixed to registered I axes; pass null.");
   if(qIB.Length!=4||Math.Abs(Dot4(qIB,qIB)-1)>1e-6)throw new ArgumentException("Expected unit source quaternion");
   V beta=new V(betaI);
   if(aberration&&!(beta.Norm>5e-5&&beta.Norm<1.5e-4))throw new ArgumentException("Invalid stellar velocity");
#if STAR_CLI
   var sources=Image(ut,qIB,new V(omegaB),new V(tiltB),new V(rmsB),beta);
#else
   Image(ut,qIB,new V(omegaB),new V(tiltB),new V(rmsB),beta);
#endif
   var frame=Extract(pixels);
   Solve(frame);
#if STAR_CLI
   // These associations are generated strictly AFTER solving and only for
   // the separate scoring output. An ambiguous blend has no unique source.
   scoring=new int[frame.Count];
   for(int i=0;i<frame.Count;i++){
    scoring[i]=-1;var spot=frame.Points[i];
    foreach(Source source in sources){
     double du=spot.U-source.U,dv=spot.V-source.V;
     if(du*du+dv*dv>2.25)continue;
     if(scoring[i]>=0){scoring[i]=-1;break;}
     scoring[i]=source.Id;
    }
   }
#endif
   return frame;
  }
#if STAR_CLI
  static string Number(double x){return x.ToString("R",CI);}
  static double[] Slice(double[] row,int i,int count){double[] a=new double[count];Array.Copy(row,i,a,0,count);return a;}
  static int Main(string[] args){
   try {
    string input=Console.ReadLine();int flight=int.Parse(input,CI);
    var lines=new System.Text.StringBuilder();
    while(!String.IsNullOrEmpty(input=Console.ReadLine()))lines.AppendLine(input);
    string sky=Path.Combine(AppDomain.CurrentDomain.BaseDirectory,"NASA42","upstream","Model","Skymap07.txt");
    var tracker=new StarTracker(sky,lines.ToString(),flight,true);
    while(!String.IsNullOrEmpty(input=Console.ReadLine())){
     double[] row=Numbers(input);
     if(row.Length!=17)throw new ArgumentException("Invalid tracker telemetry");
     var frame=tracker.Observe(row[0],Slice(row,1,4),Slice(row,5,3),Slice(row,8,3),Slice(row,11,3),Slice(row,14,3),null);
     var text=new System.Text.StringBuilder();
     text.AppendFormat(CI,"{0} {1} {2} {3}",frame.Valid?1:0,frame.Count,frame.Matched,Number(frame.ResidualPx));
     foreach(double q in frame.Q)text.Append(" "+Number(q));
     text.AppendLine();
     for(int i=0;i<frame.Count;i++){
      StarPoint point=frame.Points[i];int truth=tracker.scoring[i];
      text.AppendFormat(CI,"{0} {1} {2} {3}",Number(point.U),Number(point.V),Number(point.Electrons),truth);
      if(truth>=0){
       V v=tracker.catalog[truth];
       text.AppendFormat(CI," {0} {1} {2} {3}",Number(v.x),Number(v.y),Number(v.z),Number(tracker.magnitude[truth]));
      }
      text.AppendLine();
     }
     Console.Write(text.ToString());Console.Out.Flush();
    }
    return 0;
   } catch(Exception error){Console.Error.WriteLine(error.ToString());return 1;}
  }
#endif
 }
}
