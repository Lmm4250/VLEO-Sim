// Patch one disposable method in this test process. No Unity/KSP DLL is loaded.
using System;
using System.IO;
using System.Reflection;
using System.Text;
using System.Runtime.CompilerServices;
using VLEOChinese13;
class TestPatch {
  [MethodImpl(MethodImplOptions.NoInlining)]
  public static string Label(bool ignored){return ignored?"control":"Settings";}
  static string B(string s){return Convert.ToBase64String(Encoding.UTF8.GetBytes(s));}
  static void Main(string[] args){
    AppDomain.CurrentDomain.AssemblyResolve+=(o,e)=>new AssemblyName(e.Name).Name=="0Harmony"?Assembly.LoadFrom(Path.GetFullPath(args[0])):null;
    Check(args[1]);
  }
  static void Check(string folder){
    Directory.CreateDirectory(folder);
    MethodInfo m=typeof(TestPatch).GetMethod("Label");
    var il=m.GetMethodBody().GetILAsByteArray();int ord=0;
    for(int i=0;i<il.Length-4;i++)if(il[i]==0x72){
      var s=m.Module.ResolveString(BitConverter.ToInt32(il,i+1));
      if(s=="Settings")break;
      ord++;i+=4;
    }
    if(Label(false)!="Settings")throw new Exception("bad fixture");
    File.WriteAllText(Path.Combine(folder,"Menus.tsv"),string.Join("\t",m.Module.ModuleVersionId.ToString("N"),
      m.MetadataToken.ToString(),ord.ToString(),B("Settings"),B("设置"))+"\n");
    int skipped=VLEOChineseDisplay.Menus(folder);
    if(skipped!=0||Label(false)!="设置"||Label(true)!="control")throw new Exception("patch did not apply to private test label");
    Console.WriteLine("PASS real local Harmony on disposable test label and unchanged control");
  }
}
