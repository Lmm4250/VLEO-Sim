using System;
using System.Globalization;
using UnityEngine;
namespace VLEOOrbitLab {
 // Values are sampled for the operator only. Nothing in this file issues commands.
 internal static class GraphChoice {
   internal static int index=-1,revision;
   internal static string label="",unit="";
   internal static void Set(int i,string title,string u){index=i;label=title;unit=u;revision++;}
 }
 internal sealed class History {
   internal const int Size=1502;
   readonly double[] stamps=new double[Size];
   readonly double[,] data;
   int last=-1;
   internal int length,revision;
   internal History(int n){data=new double[Size,n];}
   internal double Age(int i){return stamps[last]-stamps[(last+Size-i)%Size];}
   internal double Get(int col,int i){return data[(last+Size-i)%Size,col];}
   void Advance(double ut){
     if(last>=0&&(ut<=stamps[last]||ut-stamps[last]>3.0)){last=-1;length=0;}
     last=(last+1)%Size;stamps[last]=ut;length=Math.Min(Size,length+1);revision++;
   }
   internal void Push(double ut,double[] values){
     Advance(ut);
     for(int j=0;j<values.Length;j++)data[last,j]=values[j];
   }
   internal void Record(string[] values){
     double x;
     if(values.Length!=data.GetLength(1)||!double.TryParse(values[0],NumberStyles.Float,Lab.CI,out x))return;
     Advance(x);
     for(int j=0;j<values.Length;j++)data[last,j]=double.TryParse(values[j],NumberStyles.Float,Lab.CI,out x)?x:double.NaN;
   }
   internal void Clear(){length=0;last=-1;revision++;}
 }
 internal sealed class PlotBoard {
   const int W=544,H=160;
   readonly Color32[] px=new Color32[W*H];
   readonly static Color32 grid=new Color32(115,120,127,95),curve=new Color32(211,255,78,255),shade=new Color32(142,193,47,58),dot=new Color32(238,255,185,255);
   Texture2D plot;
   int rev=-1,column=-1,span,upto;
   History src;
   internal double low,high,axis;
   static int X(double age,double scale){return Math.Min(W-3,Math.Max(2,(int)Math.Round((W-5)*(1-age/scale))+2));}
   int Y(double val){return Math.Max(3,Math.Min(H-4,(int)Math.Round((val-low)/(high-low)*(H-20))+10));}
   static bool Good(double x){return !(double.IsNaN(x)||double.IsInfinity(x));}
   void Draw(int x,int y){
     for(int k=0;k<y;k++)if(px[k*W+x].a==0)px[k*W+x]=shade;
     for(int dy=-1;dy<=1;dy++)for(int dx=-1;dx<=1;dx++)px[(y+dy)*W+x+dx]=curve;
   }
   void Line(int x0,int y0,int x1,int y1){
     int steps=Math.Max(1,Math.Max(Math.Abs(x1-x0),Math.Abs(y1-y0)));
     for(int i=0;i<=steps;i++)Draw(x0+(x1-x0)*i/steps,y0+(y1-y0)*i/steps);
   }
   internal bool Make(History s,int col,int seconds){
     if(s==null||s.length==0)return false;
     if(s==src&&rev==s.revision&&column==col&&seconds==span)return plot!=null&&Good(low)&&Good(high);
     src=s;rev=s.revision;column=col;span=seconds;
     low=double.PositiveInfinity;high=double.NegativeInfinity;
     upto=-1;
     for(int i=0;i<s.length&&s.Age(i)<=seconds+.0001;i++){
       upto=i;
       double x=s.Get(col,i);if(!Good(x))continue;
       low=Math.Min(low,x);high=Math.Max(high,x);
     }
     if(!Good(low)||!Good(high))return false;
     if(high==low){double e=Math.Max(1e-12,Math.Abs(high)*1e-5);low-=e;high+=e;}
     axis=Math.Min(seconds,Math.Max(2,Math.Ceiling(s.Age(upto))));
     if(plot==null){
       plot=new Texture2D(W,H,TextureFormat.RGBA32,false);plot.wrapMode=TextureWrapMode.Clamp;
       plot.filterMode=FilterMode.Bilinear;
     }
     Array.Clear(px,0,px.Length);
     for(int y=0;y<H;y++)for(int x=0;x<W;x++)
       if(y%(H/4)==0||x%(W/6)==0||y==H-1||x==W-1)px[y*W+x]=grid;
     int ox=-1,oy=0;double lastAge=-1;
     for(int i=upto;i>=0;i--){
       double v=s.Get(column,i);if(!Good(v)){ox=-1;continue;}
       int x=X(s.Age(i),axis),y=Y(v);
       if(ox<0||lastAge-s.Age(i)>.65)Draw(x,y);else Line(ox,oy,x,y);
       ox=x;oy=y;lastAge=s.Age(i);
     }
     if(ox>=0)for(int dx=-2;dx<=2;dx++)for(int dy=-2;dy<=2;dy++)px[(oy+dy)*W+ox+dx]=dot;
     plot.SetPixels32(px);plot.Apply(false,false);
     return true;
   }
   internal void Draw(Rect rect){if(plot!=null)GUI.DrawTexture(rect,plot);}
   internal int Closest(Rect rect){
     var p=Event.current.mousePosition;
     if(!rect.Contains(p)||src==null||upto<0)return -1;
     double ago=(1.0-(p.x-rect.x)/rect.width)*axis;
     int i=0;while(i<upto&&Math.Abs(src.Age(i)-ago)>Math.Abs(src.Age(i+1)-ago))i++;
     MJPanel.Fill(new Rect(rect.x+rect.width*X(src.Age(i),axis)/W,rect.y,1,rect.height),MJPanel.Amber);
     return i;
   }
   internal void Dispose(){if(plot!=null)UnityEngine.Object.Destroy(plot);plot=null;}
 }
}
