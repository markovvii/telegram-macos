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
        a.Pause(Ms(t));Check(!File.Exists(a.Flag),"paused");
        Thread.Sleep(20);
        Check(a.Check(Ms(t)) && File.Exists(a.Flag) && a.GapsMs>=10,"resume");
        File.WriteAllText(Path.Combine(a.Dir,"other.dmp"),"FORBIDDEN");
        File.WriteAllText(Path.Combine(a.Dir,"other.data"),"FORBIDDEN");
        string result=a.Finish(a.Final(Ms(t)),"ok");
        Check(File.Exists(result),"long report export");
        Check(File.Exists(Path.Combine(a.Dir,"other.dmp")),"other files must remain untouched");
        var old=new Archive(root,Guid.NewGuid().ToString("N"),t,DateTime.UtcNow.AddHours(-36));
        old.StartFiles(new{format=6},Format());
        old.Commit(Ms(t),new {interrupted=true},false);
        File.WriteAllText(Path.Combine(old.Pieces,"0000000001.json.gz.work"),"FORBIDDEN");
        File.WriteAllText(Path.Combine(old.Dir,"other.dmp"),"FORBIDDEN");
        Check(a.RecoverOlder()==1 && a.RecoverOlder()==0,"single recovery");
        Console.WriteLine("36 hours offset and 38400 presentation records, pause, recovery, isolation passed.");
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