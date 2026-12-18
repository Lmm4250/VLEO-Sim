using System;
using System.IO;
namespace VLEOOrbitLab {
  // Acquisition and processing above the continuous electronics load.
  // A period is aligned to the common 50 Hz clock, but the busy time may
  // end partway through an interval. Use its overlap, not a rounded pulse.
  internal sealed class PayloadCycles {
    struct Cycle {
      readonly int n;
      readonly double busy,watts;
      internal Cycle(Settings cfg,string key,bool enable){
        double period=cfg.Get(key+"_period_s",.02,3600);
        n=(int)Math.Round(period*50);
        if(Math.Abs(n-period*50)>1e-6)throw new InvalidDataException(key+" must use whole 20 ms steps");
        busy=cfg.Get(key+"_busy_s",0,period)*50;
        watts=enable?cfg.Get(key+"_extra_W",0,100):0;
        if(key=="camera"){
          double duration=.001*(cfg.Get("camera_exposure_ms",.01,20)+cfg.Get("camera_readout_ms",0,100));
          if(duration>period||duration*.5>cfg.Get("camera_delay_s",0,10))throw new InvalidDataException("Camera exposure exceeds cadence or readout delay");
        }
      }
      internal double Draw(long tick){return watts*Math.Max(0,Math.Min(1,busy-(tick%n)));}
    }
    readonly Cycle camera,star,gps;
    long sample;
    internal PayloadCycles(Settings cfg,bool hasGps){
      camera=new Cycle(cfg,"camera",true);
      star=new Cycle(cfg,"star",true);
      gps=new Cycle(cfg,"gnss",hasGps);
    }
    internal void Reset(){sample=0;}
    internal void Next(out double image,out double tracker,out double nav){
      image=camera.Draw(sample);tracker=star.Draw(sample);nav=gps.Draw(sample);sample++;
    }
  }
}
