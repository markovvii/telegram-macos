using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Net.NetworkInformation;
using System.Runtime.InteropServices;
using System.Threading;

internal static partial class FrameCheck {
    [StructLayout(LayoutKind.Sequential)] struct Footprint {
        internal uint Size, Faults;
        internal UIntPtr PeakWorking, Working, PeakPaged, Paged, PeakNonPaged, NonPaged, Commit, PeakCommit, Private;
    }
    [DllImport("psapi.dll")] static extern bool GetProcessMemoryInfo(IntPtr process,out Footprint bytes,uint length);
    [DllImport("kernel32.dll")] static extern bool QueryUnbiasedInterruptTime(out ulong ticks);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int index);
    [DllImport("user32.dll")] static extern IntPtr MonitorFromWindow(IntPtr w,uint options);
    [StructLayout(LayoutKind.Sequential)] struct MonitorRect {
        internal uint Size;
        internal Rectangle Monitor,Work;
        internal uint Flags;
    }
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern bool GetMonitorInfo(IntPtr monitor,ref MonitorRect data);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr window,out Rectangle bounds);
    static long WallNow() {return (DateTime.UtcNow.Ticks-621355968000000000L)/10000;}
    static long Awake() {
        try {
            ulong ticks;
            if(QueryUnbiasedInterruptTime(out ticks)) return (long)(ticks/10000);
        } catch {}
        return -1;
    }
    // Never ask for a network address, adapter name or another process's connections.
    static int AvailableNetwork() {try {return NetworkInterface.GetIsNetworkAvailable()?1:0;} catch{return -1;}}
    static int CurrentUi(IntPtr window,int pid) {
        uint p;var t=GetWindowThreadProcessId(window,out p);
        return (p==pid && t>0)?(int)t:0;
    }
    // Main display layout plus the device currently hosting the observed window.
    static long[] ScreenState(IntPtr window, long elapsed, long wall, long awake) {
        Power power;
        bool good=GetSystemPowerStatus(out power);
        long now=Awake();
        MemoryInfo mem=new MemoryInfo();
        mem.size=(uint)Marshal.SizeOf(typeof(MemoryInfo));
        bool ok=GlobalMemoryStatusEx(ref mem);
        MonitorRect r=new MonitorRect();
        r.Size=(uint)Marshal.SizeOf(typeof(MonitorRect));
        bool screen=window!=IntPtr.Zero && GetMonitorInfo(MonitorFromWindow(window,2),ref r);
        Rectangle b=new Rectangle();
        bool rect=window!=IntPtr.Zero && GetWindowRect(window,out b);
        return new long[]{
            elapsed,WallNow()-wall,now>=0 && awake>=0 ? now-awake : -1,
            good?power.ac:-1,good?power.flags:-1,good?power.charge:-1,good?power.saving:-1,
            GetSystemMetrics(80),GetSystemMetrics(0),GetSystemMetrics(1),
            screen?r.Monitor.Right-r.Monitor.Left:-1,screen?r.Monitor.Bottom-r.Monitor.Top:-1,
            screen?r.Work.Right-r.Work.Left:-1,screen?r.Work.Bottom-r.Work.Top:-1,
            rect && screen?b.Left-r.Monitor.Left:-32768,rect && screen?b.Top-r.Monitor.Top:-32768,
            rect?b.Right-b.Left:-1,rect?b.Bottom-b.Top:-1,window!=IntPtr.Zero?Dpi(window):0,
            ok?(long)(mem.physical/MB):-1,ok?(long)(mem.available/MB):-1,ok?(long)(mem.limit/MB):-1,
            ok?(long)(mem.spare/MB):-1,AvailableNetwork(),GetSystemMetrics(0x1000),
            Free(Environment.SystemDirectory)
        };
    }
    // Minute summaries hold only the two ends of the interval and peaks.
    // The full samples already belong to the five-second timeline.
    sealed class ResourceHistory {
        static readonly string[] labels={"working_mib","private_mib","virtual_mib","threads","handles","gdi","user_objects","gpu_dedicated_mib","gpu_shared_mib","recorder_mib"};
        internal long[] first,last,peak,baseLine;
        long firstMs=-1,lastMs=-1,baseMs=-1,bucket=-1,firstInBucket,lastInBucket;
        int samples,windows;
        long[] minima;
        internal readonly List<long[]> slices=new List<long[]>();
        internal void Add(long when,long[] series) {
            if(first==null) {first=series;firstMs=when;peak=(long[])series.Clone();}
            last=series;lastMs=when;
            if(when>=60000 && baseLine==null) {baseLine=series;baseMs=when;}
            if(bucket!=when/60000) {
                Flush();
                minima=(long[])series.Clone();bucket=when/60000;firstInBucket=when;
            }
            lastInBucket=when;samples++;
            for(int i=0;i<series.Length;i++) {
                if(series[i]<0) continue;
                peak[i]=Math.Max(peak[i],series[i]);
                if(minima[i]<0||minima[i]>series[i]) minima[i]=series[i];
            }
        }
        internal void Flush() {
            if(samples==0) return;
            var row=new long[3+labels.Length];
            row[0]=firstInBucket;row[1]=lastInBucket;row[2]=samples;
            Array.Copy(minima,0,row,3,minima.Length);
            slices.Add(row);samples=0;windows++;
        }
        internal object Final() {return new {labels,firstMs,first,baseMs,baseLine,lastMs,last,peak,windows};}
        internal void Describe(System.Text.StringBuilder b) {
            if(first==null)return;
            var start=baseLine??first;
            b.AppendLine("Ресурсы    "+(baseLine==null?"первый замер":"спустя минуту")+" / последний замер / пик");
            string[] names={"Рабочая память, МиБ","Частная память, МиБ","Виртуальное пространство, МиБ","Потоки","Дескрипторы","Объекты GDI","Объекты USER","Видеопамять, МиБ","Общая память GPU, МиБ","Память сборщика, МиБ"};
            for(int i=0;i<names.Length;i++) if(peak[i]>=0)
                b.AppendLine("  "+names[i]+"    "+Number(start[i])+" / "+Number(last[i])+" / "+Number(peak[i]));
            b.AppendLine("Минимумы за каждую минуту есть в timeline.ndjson. Рост сам по себе не доказывает утечку.");
        }
        static string Number(long n){return n<0?"—":n.ToString();}
    }
    sealed class StateSamples {
        internal readonly ResourceHistory resources=new ResourceHistory();
        internal readonly List<long[]> pings=new List<long[]>(), gauges=new List<long[]>(), screens=new List<long[]>(), threads=new List<long[]>(), clock=new List<long[]>();
        internal readonly List<long> driver=new List<long>();
        internal int stateErrors, failedQueries, hitches;
        internal long lastGauge, lastCpu, nextGauge, nextThreads, lastThreads=-6000, nextDriver=30000, previousDriver=-1;
        internal long lastTick=-1, nextTick, blocked=-1;
        internal int stage;
        internal long pingCount, slow, timeoutCount, badCalls, visibleMs, foregroundMs, peakPing, peakSchedule, peakMemory, peakPrivate;
        internal long firstVisible=-1, firstActive=-1, successful, gpu, gaugesTaken, peakCpu;
        internal long[] bins=new long[11];
        internal readonly long[] cutoffs=new long[]{1000,2000,5000,10000,16667,33333,50000,100000,150000,300000};
        readonly int pid;
        readonly Process p;
        readonly Archive storage;
        readonly CrashNote crash;
        readonly Stages stages;
        readonly long awake;
        readonly Dictionary<int,int> slots=new Dictionary<int,int>();
        int threadSeq;
        IntPtr window,blockedWindow;
        internal long firstDxgi=-1, frames, presentErrors, longPresents, peakPresent;
        readonly Dictionary<long,long> lastEnter=new Dictionary<long,long>();
        internal int gpuOver50, presentNotOk;
        internal StateSamples(Process child,Archive store, CrashNote notes,Stages stages) {
            p=child;pid=child.Id;storage=store;crash=notes;this.stages=stages;awake=Awake();
            lastGauge=0;lastCpu=0;
        }
        int ThreadSlot(int key) {
            int v;
            if(key==0) return 0;
            if(!slots.TryGetValue(key,out v)) {
                if(slots.Count>=4096) slots.Clear();
                slots.Add(key,v=++threadSeq);
            }
            return v;
        }
        void Threads(long now,int cause) {
            if(now-lastThreads<700) return;
            lastThreads=now;
            nextThreads=now+15000;
            int ui=CurrentUi(window,pid);
            try {
                p.Refresh();
                foreach(ProcessThread th in p.Threads) using(th) {
                    try {
                        var state=th.ThreadState;
                        int wait=state==System.Diagnostics.ThreadState.Wait ? (int)th.WaitReason : -1;
                        long kernel=-1, user=-1;
                        try {kernel=th.PrivilegedProcessorTime.Ticks/10;user=th.UserProcessorTime.Ticks/10;} catch {failedQueries++;}
                        if(threads.Count>=16384) {stateErrors++;break;}
                        threads.Add(new long[]{now,cause,ThreadSlot(th.Id),th.Id==ui?1:0,(int)state,wait,kernel,user});
                    } catch {failedQueries++;}
                }
            } catch {stateErrors++;}
        }
        internal void Mark(long stamp) {Threads(stamp,3);}
        internal void DisplayHistory(long now) {
            long[] times=ResetTimes(storage.Start,now);
            if(times==null) {failedQueries++;return;}
            foreach(long t in times) if(t>previousDriver) {driver.Add(t);previousDriver=t;}
        }
        void Gauge(long now,Counters counters,WindowFacts facts) {
            try {
                p.Refresh();
                long cpu=p.TotalProcessorTime.Ticks/10;
                long stamp=Ms(storage.Zero), dt=stamp-lastGauge;
                long busy=dt>0 && cpu>=lastCpu?(long)Math.Round((cpu-lastCpu)/(double)dt/Environment.ProcessorCount):-1;
                Io io;bool have=ReadIo(pid,out io);
                Footprint mem;
                bool ok=GetProcessMemoryInfo(p.Handle,out mem,(uint)Marshal.SizeOf(typeof(Footprint)));
                int[] g=counters.Take();
                long working=p.WorkingSet64/MB, priv=p.PrivateMemorySize64/MB;
                peakMemory=Math.Max(peakMemory,working);peakPrivate=Math.Max(peakPrivate,priv);
                gaugesTaken++;
                if(dt>=500 && busy>=0) peakCpu=Math.Max(peakCpu,busy);
                if(g[0]>=0) gpu++;
                screens.Add(ScreenState(window,stamp,storage.Wall,awake));
                var details=facts.Tick(p,window);
                long addressSpace=p.VirtualMemorySize64/MB;
                resources.Add(stamp,new long[]{working,priv,addressSpace,details[8],details[7],details[9],details[10],g[2],g[3],details[16]});
                gauges.Add(new long[]{stamp,dt,busy,working,priv,
                    have?(long)io.reads:-1,have?(long)io.writes:-1,have?(long)io.other:-1,
                    have?(long)io.readBytes:-1,have?(long)io.writeBytes:-1,have?(long)io.otherBytes:-1,
                    g[0],g[1],g[2],g[3],g[4],g[5],ok?mem.Faults:-1L,
                    ok?(long)mem.PeakWorking.ToUInt64()/MB:-1,ok?(long)mem.Commit.ToUInt64()/MB:-1,ok?(long)mem.PeakCommit.ToUInt64()/MB:-1,
                    ThreadSlot(CurrentUi(window,pid)),Ms(storage.Zero)-now,crash.NoticeReady?1:0,
                    addressSpace,p.PeakVirtualMemorySize64/MB,
                    ok?(long)mem.Paged.ToUInt64()/1024:-1,ok?(long)mem.NonPaged.ToUInt64()/1024:-1,
                    ok?(long)mem.PeakPaged.ToUInt64()/1024:-1,ok?(long)mem.PeakNonPaged.ToUInt64()/1024:-1});
                lastCpu=cpu;
                lastGauge=stamp;
            } catch {stateErrors++;}
        }
        internal void Tick(long now,Counters counters,WindowFacts facts) {
            if(now<nextTick) return;
            long delta=lastTick<0?0:now-lastTick, late=now-nextTick;
            lastTick=now;nextTick=now+200;
            if(delta>0 && (delta>=600 || late>350)) {
                hitches++;
                clock.Add(new long[]{now,delta,late,WallNow()-storage.Wall,Awake()-awake});
                peakSchedule=Math.Max(peakSchedule,late);
                blocked=-1;stage=0;
            }
            var front=GetForegroundWindow();
            bool foreground=Owned(front,pid);
            // Follow the largest visible surface. Do not query another process.
            if(!Owned(window,pid)||!IsWindowVisible(window)||IsIconic(window)||now>=nextGauge)
                window=Largest(pid);
            Rectangle size=new Rectangle();
            bool shown=Owned(window,pid) && GetClientRect(window,out size);
            int maximized=shown?(IsZoomed(window)?1:0):-1;
            int sizing=shown?Sizing(window,pid):-1;
            long ping=-1, status=-1;
            long start=NowUs(storage.Zero);
            if(shown) {
                if(firstVisible<0) firstVisible=now;
                if(foreground && firstActive<0) firstActive=now;
                if(delta<700) {visibleMs+=delta;if(foreground) foregroundMs+=delta;}
                UIntPtr ignored;
                long t=Stopwatch.GetTimestamp();
                // ERRORONEXIT only. ABORTIFHUNG can return immediately with no error
                // after about five seconds, hiding a sustained hang from the second sample.
                IntPtr ok=SendMessageTimeoutW(window,0,IntPtr.Zero,IntPtr.Zero,32,150,out ignored);
                status=ok==IntPtr.Zero?Math.Max(1,Marshal.GetLastWin32Error()):0;
                ping=NowUs(t);
                pingCount++;
                if(status==0) {
                    successful++;
                    int k=0;
                    while(k<cutoffs.Length && ping>cutoffs[k]) k++;
                    bins[k]++;
                    if(ping>50000) slow++;
                    peakPing=Math.Max(peakPing,ping);
                } else if(status==1460 || ping>=125000) timeoutCount++;
                else badCalls++;
            }
            pings.Add(new long[]{now,shown?1:0,foreground?1:0,size.Right,size.Bottom,ping,status,maximized,sizing,
                late,start,ThreadSlot(CurrentUi(window,pid)),foreground && front==window?1:0});
            if(blockedWindow!=window) {blocked=-1;stage=0;blockedWindow=window;}
            bool stall=shown && status>0 && (status==1460 || ping>=125000 || (blocked>=0 && status==1));
            if(stall) {
                if(blocked<0) blocked=now;
                long duration=now-blocked;
                if(stage==0 && duration>=3000) {stage=1;crash.Hang(1);}
                if(stage==1 && duration>=7000) {stage=2;crash.Hang(2);}
            } else {blocked=-1;stage=0;}
            if(now>=nextGauge) {Gauge(now,counters,facts);nextGauge=now+1000;}
            if(stall || ping>=100000) Threads(now,stall?2:1);
            else if(now>=nextThreads) Threads(now,0);
            if(now>=nextDriver) {DisplayHistory(now);nextDriver=now+60000;}
        }
        internal int marks;
        internal void Write(long now,WindowFacts facts,Presents framesIn,bool atEnd) {
            var presents=framesIn.Drain();
            foreach(var r in presents) {
                if(firstDxgi<0) firstDxgi=r[0];
                long d=r[1]-r[0];
                peakPresent=Math.Max(peakPresent,d);
                if(d>16667) longPresents++;
                if(r[3]<0) presentErrors++;
                if(r[3]!=0) presentNotOk++;
                long previous;
                if(lastEnter.TryGetValue(r[2],out previous)) {
                    if(r[0]-previous>=50000) gpuOver50++;
                    if(previous>=r[0]) continue;
                } else if(lastEnter.Count>=4096) lastEnter.Clear();
                lastEnter[r[2]]=r[0];
            }
            frames+=presents.Count;
            marks+=facts.Count;
            if(atEnd)resources.Flush();
            var payload=new {minuteMin=resources.slices,stages=stages.Drain(),pings,gauges,screens,threads,clock,driver,dumps=crash.Drain(),presents,windows=facts.Drain(),
                dumpReady=crash.NoticeReady,clockDelta=WallNow()-storage.Wall-now,atEnd};
            storage.Commit(now,payload,atEnd);
            resources.slices.Clear();pings.Clear();gauges.Clear();screens.Clear();threads.Clear();clock.Clear();driver.Clear();
        }
        internal object Final() {
            return new {firstVisible,firstActive,visibleMs,foregroundMs,pingCount,successful,slow,timeoutCount,badCalls,peakPing,
                bins,cutoffs,peakSchedule,hitches,firstDxgi,frames,presentErrors,presentNotOk,peakPresent,longPresents,
                presentGapsOver50IncludingIdle=gpuOver50,peakMemory,peakPrivate,peakCpu,gaugesTaken,gpu,
                stateErrors,failedQueries,marks,resources=resources.Final()};
        }
    }
}