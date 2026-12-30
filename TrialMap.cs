using System;
using System.IO;
using System.Threading;
using System.Diagnostics;
using System.Runtime.InteropServices;
internal static partial class FrameCheck {
    const long MB=1048576,DiskFloor=1536;
    static long Free(string dir){return new DriveInfo(Path.GetPathRoot(dir)).AvailableFreeSpace/MB;}
    static bool Ordinary(string dir){return (File.GetAttributes(dir)&FileAttributes.ReparsePoint)==0;}
    static long Ms(long t) {return (long)((Stopwatch.GetTimestamp()-t)*1000.0/Stopwatch.Frequency);}
    [DllImport("kernel32.dll")] static extern bool SetDefaultDllDirectories(uint paths);
    public static int Main() {
        SetDefaultDllDirectories(0x800);
        string run=Guid.NewGuid().ToString("N");
        long zero=Stopwatch.GetTimestamp();
        using(var notes=new CrashNote(Path.Combine(Environment.CurrentDirectory,"Private"),run,zero)) {
            if(!notes.Prepare()) return 1;
            var psi=new ProcessStartInfo(Path.GetFullPath("Probe.exe")){UseShellExecute=false};
            psi.EnvironmentVariables["LOOM_TIMES_RUN"]=run;
            using(var own=Process.Start(psi)) {
                notes.Watch(own);
                for(int i=0;i<200 && !notes.NoticeReady && !own.HasExited;i++) Thread.Sleep(10);
                if(!notes.NoticeReady) return 2;
                notes.Hang(1);
                Thread.Sleep(1250);
                notes.Hang(2);
                Thread.Sleep(1250);
                notes.Hang(1);
                if(!notes.Snapshot() || notes.Snapshot())return 6;
                if(!own.WaitForExit(11500)) return 3;
                Console.WriteLine("Synthetic process code 0x{0:X8}",own.ExitCode);
                notes.Dispose();
                var records=notes.Drain();
                foreach(long[] r in records) Console.WriteLine(string.Join(" ",r));
                if(records.Count!=4 || records[0][1]!=1 || records[1][1]!=2 || records[2][1]!=4 || records[3][1]!=3 || records[3][5]!=0xE0714210) return 4;
                foreach(long[] r in records) if(r[2]!=0 || r[4]<=0) return 5;
            }
        }
        return 0;
    }
}