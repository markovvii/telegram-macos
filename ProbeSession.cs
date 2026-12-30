using System;
using System.IO;
using System.Diagnostics;
using System.Linq;
using System.Threading;
using System.Collections.Generic;
internal static partial class FrameCheck {
    static void Check(bool b,string tag) {if(!b)throw new Exception(tag);}
    static void MakeArchive(string root) {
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