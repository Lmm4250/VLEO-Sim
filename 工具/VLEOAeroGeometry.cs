using System;
using System.IO;
using System.Runtime.InteropServices;
namespace VLEOOrbitLab {
 // The output keeps the original six thermal groups and 51-value load ABI.
 // Component diagnostics are already included in the six groups, never additional loads.
 internal sealed class AeroGeometry {
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_panels([In] double[] lengths,[In] double[] cm,[In] double[] flow,[In] double[] air,[In] double[] tw,[In] double[] sn,[In] double[] st,int kind,double cd,[In] double[] rate,int local,[Out] double[] output);
   [DllImport("VLEOVleo_x64.dll",CallingConvention=CallingConvention.Cdecl)]
   static extern int vleo_panels12([In] double[] lengths,[In] double[] cm,[In] double[] flow,[In] double[] air,[In] double[] tw,[In] double[] sn,[In] double[] st,[In] double[] rate,int local,[In] double[] options,[Out] double[] output,[Out] double[] flux,[Out] double[] details);
   readonly double[] options;
   internal readonly double[] diag=new double[13];
   internal AeroGeometry(Settings q){
     int mask=(q.On("aero_geometry")?1:0)+(q.On("aero_surface_response")?2:0);
     if(mask==0)return;
     var b=q.Set("aero_bus_m",3,.05,.2);
     double width=q.Get("aero_rail_width_m",.001,.02),radius=q.Get("aero_lens_radius_m",.001,.045);
     double height=q.Get("aero_lens_height_m",0,.035);
     var center=q.Set("aero_lens_xy_m",2,-.10,.10);
     if((mask&1)!=0&&(!(b[0]<.2&&b[1]<.1&&b[2]<.1&&b[1]>.1-2*width&&b[2]>.1-2*width)||
        (height>0&&(Math.Abs(center[0])+radius>=b[0]*.5||Math.Abs(center[1])+radius>=.05-width))))
       throw new InvalidDataException("2U rail contact or lens footprint is invalid");
     var delta=q.Set("gsi_clean_delta",3,0,1);
     options=new double[]{mask,b[0],b[1],b[2],width,radius,height,center[0],center[1],
       q.Get("gsi_K300_per_Pa",0,1e10),q.Get("gsi_binding_K",0,10000),delta[0],delta[1],delta[2],
       q.Get("heat_accommodation",0,1),q.On("gas_energy_flux")?1:0,Lab.Flag("-vleomsis21")?1:0};
   }
   internal void Compute(double[] lengths,double[] cm,double[] flow,double[] air,Surfaces walls,int kind,
                         double cd,double[] rate,bool local,double[] load){
     int status;
     walls.detailHeat=false;
     if(kind==2&&options!=null){
       status=vleo_panels12(lengths,cm,flow,air,walls.t,walls.sn,walls.st,rate,local?1:0,
                          options,load,walls.gasFlux,diag);
       walls.detailHeat=status==0;
     }else{
       Array.Clear(diag,0,diag.Length);
       status=vleo_panels(lengths,cm,flow,air,walls.t,walls.sn,walls.st,kind,cd,rate,local?1:0,load);
     }
     if(status!=0)throw new InvalidOperationException("Aerodynamic load error "+status);
   }
 }
}
