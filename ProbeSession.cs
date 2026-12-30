using System;
using System.IO;
using System.Diagnostics;
using System.Linq;
using System.Threading;
using System.Collections.Generic;
internal static partial class FrameCheck {
    static void Check(bool b,string tag) {if(!b)throw new Exception(tag);}
    static void CheckRust(long count,bool wrapped) {
        string run=Guid.NewGuid().ToString("N");long stamp=Stopwatch.GetTimestamp();
        using(var transfer=new Stages(run,stamp)) {
            var psi=new ProcessStartInfo(Path.GetFullPath("StageProbe.exe"),count.ToString()) { UseShellExecute=false };
            psi.EnvironmentVariables["LOOM_TIMES_RUN"]=run;
            using(var child=Process.Start(psi)) {
                transfer.Start(child.Id);
                Check(child.WaitForExit(20000) && child.ExitCode==0,"stage probe");
                var records=transfer.Drain();
                Check(records.Count==Math.Min(count,8192) && transfer.Drain().Count==0 && transfer.Loss==wrapped,"accounting");
                Check(transfer.Connected && transfer.Multi==records.Count && transfer.Calls==records.Count, "stages");
                for(int i=0;i<records.Count;i++) {
                    var r=records[i];
                    Check(r[0]<=r[24] && r[24]<=r[25] && r[25]<=r[1] && r[0]>=0,"timestamps");
                    Check(r[27]==3 && r[26]==1 && r[19]==1 && r[10]==1366 && r[17]==83,"metadata");
                    Check(r[29]==count-records.Count+i+1,"ordering");
                }
            }
        }
        Console.WriteLine("Rust native timing rows {0}, overwrite expected {1}",count,wrapped);
    }
    static void MakeArchive(string root) {
        CheckRust(231,false);
        CheckRust(9007,true);
        long t=Stopwatch.GetTimestamp()-Stopwatch.Frequency*36L*3600;
        var a=new Archive(root,Guid.NewGuid().ToString("N"),t,DateTime.UtcNow.AddHours(-36));
        a.StartFiles(new{format=6},Format());
        File.WriteAllText(Path.Combine(a.Core,"0.rows"),"2000000 40 2 7\n2000100 41 0 7\n2000111 240 2000115 0\n");
        File.WriteAllText(Path.Combine(a.Core,"1.rows"),"BAD_LINE\n2000000 241 11 0\n");
        var p=new List<long[]>();
        for(int i=0;i<1200;i++)p.Add(new long[]{i,i+40,0,0});
        for(int i=0;i<32;i++)a.Commit(Ms(t),new {presents=p},false);
        Check(a.Packets==32 && a.Events==2 && a.Rejected==1 && a.CoreSkips==11,"packet or core counting");
        a.CountEvent(new long[]{1900000,5,3,0});
        Check(!a.Continuous(Ms(t)) && a.Updating()==100111 && a.LongestUpdating()==100111,"unobserved tail after stale app clock");
        a.Pause(Ms(t));Check(!File.Exists(a.Flag),"paused");
        Thread.Sleep(20);
        Check(a.Check(Ms(t)) && File.Exists(a.Flag) && a.GapsMs>=10,"resume");
        File.WriteAllText(Path.Combine(a.Dir,"other.dmp"),"FORBIDDEN");
        File.WriteAllText(Path.Combine(a.Dir,"other.data"),"FORBIDDEN");
        var buckets=new ResourceHistory();
        var entry=new long[]{26,41,98,1,7,8,2,-1,-1,18};
        buckets.Add(310,entry);
        buckets.Add(2200,new long[]{20,49,121,3,7,6,2,7,-1,44});
        buckets.Add(120500,new long[]{23,70,119,4,8,6,3,-1,-1,28});
        buckets.Flush();
        Check(buckets.slices.Count==2 && buckets.slices[0][3]==20 && buckets.slices[0][4]==41 && buckets.slices[0][10]==7 && buckets.slices[1][11]==-1 && buckets.peak[1]==70 && buckets.first[0]==26 && buckets.baseLine[1]==70,"time buckets");
        // Test an almost full drive, failure during recording and hysteresis on recovery.
        SimulatedMiB=DiskFloor+63;
        bool denied=false;
        try { new Archive(root,Guid.NewGuid().ToString("N"),t,DateTime.UtcNow); } catch(IOException) {denied=true;}
        Check(denied && !RoomFor(a.Dir,1),"low space at launch");
        SimulatedMiB=DiskFloor+65;
        Check(RoomFor(a.Dir,MB) && !RoomFor(a.Dir,MB+1),"room to finish copying");
        SimulatedMiB=DiskFloor-1;
        a.Commit(Ms(t),new {present=999},false);
        Check(a.Paused && !File.Exists(a.Flag) && a.LostPackets==1 && a.Packets==32,"automatic pause");
        SimulatedMiB=DiskFloor+95;
        Check(!a.Check(Ms(t)) && a.Paused && !File.Exists(a.Flag),"avoid flapping");
        SimulatedMiB=DiskFloor+96;
        Check(a.Check(Ms(t)) && File.Exists(a.Flag) && !a.Paused,"automatic restart");
        SimulatedMiB=-1;
        Console.WriteLine("Low disk before launch, pause, recovery threshold and memory snapshots passed.");
        a.StopCore();
        Check(a.Check(Ms(t)+9000) && !File.Exists(a.Flag),"stop must not renew permit");
        a.Pause(Ms(t)+9010);
        Check(a.Check(Ms(t)+9020) && !File.Exists(a.Flag),"space restored after stop");
        string result=a.Finish(a.Final(Ms(t)),"ok");
        Check(File.Exists(result),"long report export");
        Check(File.Exists(Path.Combine(a.Dir,"other.dmp")),"other files must remain untouched");
        var old=new Archive(root,Guid.NewGuid().ToString("N"),t,DateTime.UtcNow.AddHours(-36));
        old.StartFiles(new{format=6},Format());
        var consumed="1010 31 1 0\n1040 240 1030 0\n";
        File.WriteAllText(Path.Combine(old.Core,"0.rows"),consumed);
        old.Commit(Ms(t),new {interrupted=true},false);
        File.WriteAllText(Path.Combine(old.Core,"0.rows"),consumed);
        File.WriteAllText(Path.Combine(old.Core,"1.rows"),"2000 5 3 0\n2099 240 2111 1\n");
        File.WriteAllText(Path.Combine(old.Core,"2.rows"),"9999 5 3 0\n");
        File.WriteAllText(Path.Combine(old.Core,"3.rows"),"FORBIDDEN\n2500 240 2511 3\n");
        File.WriteAllText(Path.Combine(old.Core,"4.rows"),"2000 5 3 0\n2099 240 2111 1\n");
        File.WriteAllText(Path.Combine(old.Core,"5.part"),"7500 240 7521 5\n");
        File.WriteAllText(Path.Combine(old.Pieces,"0000000001.json.gz.work"),"FORBIDDEN");
        File.WriteAllText(Path.Combine(old.Dir,"other.dmp"),"FORBIDDEN");
        SimulatedMiB=DiskFloor+15;
        Check(a.RecoverOlder()==0,"no partial recovery on full drive");
        SimulatedMiB=-1;
        Check(a.RecoverOlder()==1 && a.RecoverOlder()==0,"single recovery");
        // The child's remaining handle must be signalled when the observer leaves.
        string tag=Guid.NewGuid().ToString("N");
        using(var crash=new CrashNote(a.Native,tag,t)) {
            Check(crash.Prepare(),"private events");
            using(var child=Process.Start(new ProcessStartInfo(Path.GetFullPath("StageProbe.exe"),"1") {UseShellExecute=false}))
            using(var done=EventWaitHandle.OpenExisting(@"Local\LoomTrace-"+tag+"D")) {
                crash.Watch(child);
                crash.Dispose();
                Check(done.WaitOne(120),"released inactive last-chance listener");
                Check(child.WaitForExit(20000),"fixture exit");
            }
        }
        Console.WriteLine("36 hours offset and 38400 presentation records, pause, release on stop, recovery, isolation passed.");
    }
    [STAThread] static int Main(string[] args) {
        Init();
        var root=Path.Combine(Environment.CurrentDirectory,"Мой тест");
        if(args.Length==0){MakeArchive(root);return 0;}
        var p=new ProcessStartInfo(Path.GetFullPath("Probe.exe"),string.Join(" ",args)) {UseShellExecute=false};
        Launch(p,root,true,false);
        int result=Observe();
        Console.WriteLine("Study exited {0}",result);
        return result;
    }
}