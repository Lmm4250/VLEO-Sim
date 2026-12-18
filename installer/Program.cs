using System;
using System.IO;
using System.Linq;
using System.Windows.Forms;
using System.Threading;
using System.Text;
using System.Diagnostics;
using System.Reflection;
[assembly: AssemblyTitle("VLEO Sim 13 Setup")]
[assembly: AssemblyDescription("KSP 1.12.5 x64 · VLEO Sim 13")]
[assembly: AssemblyVersion("13.0.1.0")]
namespace VleoSetup {
 internal static class Program {
    [STAThread] static int Main(string[] args){
        bool gui=args.Length==0;
        try{
            var cat=new Catalog();
            if(gui){
                Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
                Application.Run(new Window(cat));return 0;
            }
            // A GUI executable may receive pipes without having a console window.
            var utf8=new UTF8Encoding(false);
            Console.SetOut(new StreamWriter(Console.OpenStandardOutput(),utf8){AutoFlush=true});
            Console.SetError(new StreamWriter(Console.OpenStandardError(),utf8){AutoFlush=true});
            if(args[0]=="--info"){
                Console.WriteLine("VLEO Sim 13  "+(cat.Repo==""?"LOCAL / OFFLINE":cat.BaseUrl));
                Console.WriteLine("Files {0} | base {1} | archives {2} | {3} -> {4}",cat.Files.Count,cat.Stock.Count,cat.Parts.Count,Catalog.GiB(cat.Traffic),Catalog.GiB(cat.Total));
                Console.WriteLine("Installer 13.0.1");
                Console.WriteLine("Steam: "+Disk.PickSteam());return 0;
            }
            if(args[0]=="--preview" && args.Length==2){
                Application.EnableVisualStyles();Application.SetCompatibleTextRenderingDefault(false);
                using(var w=new Window(cat))w.Preview(args[1]);return 0;
            }
            var op=new Options();bool consent=false;bool start=false;
            for(int i=0;i<args.Length;i++){
                switch(args[i]){
                    case "--check":op.CheckOnly=true;break;
                    case "--install":start=true;break;
                    case "--accept-terms":consent=true;break;
                    case "--source":op.Source=args[++i];break;
                    case "--target":op.Target=args[++i];break;
                    case "--packages":op.Pool=args[++i];break;
                    case "--offline":op.Offline=true;break;
                    case "--keep":op.Keep=true;break;
                    case "--offline-map":op.Map=args[++i];break;
                    default:throw new ArgumentException("未知选项 "+args[i]);
                }
            }
            if(op.CheckOnly==start || (start && !consent))throw new ArgumentException("指定 --check 或在阅读并同意相关条款后使用 --install --accept-terms。");
            if(op.Source=="")op.Source=Disk.PickSteam();
            if(op.Target=="")op.Target=Disk.Destination();
            var cts=new CancellationTokenSource();
            try{Console.CancelKeyPress+=(sender,e)=>{e.Cancel=true;cts.Cancel();};}catch(IOException){}
            var timer=Stopwatch.StartNew();long last=-10000;
            new Installation(cat,op,cts.Token,(p,t,d)=>{
                if(timer.ElapsedMilliseconds<last+3200 && p<1)return;last=timer.ElapsedMilliseconds;
                Console.WriteLine("{0:F1}s  {1:P1}  {2}  {3}",timer.Elapsed.TotalSeconds,p,t,d);
            }).Run();
            return 0;
        }catch(Exception e){
            if(gui)MessageBox.Show(e.Message,"VLEO Sim 13",MessageBoxButtons.OK,MessageBoxIcon.Error);
            else Console.Error.WriteLine(e.GetType().Name+"  "+e.Message);
            return e is OperationCanceledException?3:2;
        }
    }
 }
}
