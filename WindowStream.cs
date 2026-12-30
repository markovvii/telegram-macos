// Numeric diagnostics of the selected window only. There are no input hooks.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Diagnostics.Eventing.Reader;
using System.Runtime.InteropServices;

// Compiled as part of FrameCheck so it can share P/Invoke declarations.
internal static partial class FrameCheck {
    [StructLayout(LayoutKind.Sequential)] struct Message {
        public IntPtr window;
        public uint kind;
        public UIntPtr key;
        public IntPtr data;
        public uint when;
        public int x,y;
        public uint extra;
    }
    [StructLayout(LayoutKind.Sequential, Pack=1)] struct Dwm {
        public uint size, rateN, rateD;
        public ulong period;
        public uint composeN, composeD;
        public ulong blank, refresh;
        public uint dxRefresh;
        public ulong composeTime, frame;
        public uint dxPresent;
        public ulong refreshFrame, submitted;
        public uint dxSubmission;
        public ulong confirmed;
        public uint dxConfirmation;
        public ulong refreshConfirmed;
        public uint dxRefreshConfirmed;
        public ulong late;
        public uint outstanding;
        public ulong displayed, displayedTime, displayedRefresh, complete, completeTime, pending, pendingTime;
        public ulong displayedN, completeN, pendingN, availableN, dropped, missed;
        public ulong nextDisplayed, nextPresented, timesDisplayed, timesPresented, refreshStarted, pixelsReceived, pixelsDrawn, empty;
    }
    [StructLayout(LayoutKind.Sequential)] struct MemoryInfo {
        public uint size,load;
        public ulong physical, available, limit, spare, address, freeAddress, extra;
    }
    [DllImport("dwmapi.dll")] static extern int DwmGetCompositionTimingInfo(IntPtr unused,ref Dwm timing);
    [DllImport("kernel32.dll")] static extern bool GlobalMemoryStatusEx(ref MemoryInfo info);
    [DllImport("user32.dll")] static extern bool RegisterHotKey(IntPtr w,int id,uint mods,uint vk);
    [DllImport("user32.dll")] static extern bool UnregisterHotKey(IntPtr w,int id);
    [DllImport("user32.dll", ExactSpelling=true)] static extern bool PeekMessageW(out Message msg,IntPtr w,uint min,uint max,uint remove);
    [DllImport("user32.dll", ExactSpelling=true)] static extern IntPtr DispatchMessageW(ref Message msg);
    [DllImport("user32.dll")] static extern IntPtr GetAncestor(IntPtr w,uint flags);
    [DllImport("user32.dll")] static extern uint GetGuiResources(IntPtr h,uint what);
    [DllImport("kernel32.dll")] static extern IntPtr OpenThread(uint rights,bool inherit,uint thread);
    [DllImport("kernel32.dll")] static extern uint GetProcessIdOfThread(IntPtr thread);
    [DllImport("kernel32.dll")] static extern bool GetThreadTimes(IntPtr thread,out ulong since,out ulong until,out ulong kernel,out ulong user);
    delegate void WinEvent(IntPtr hook,uint kind,IntPtr w,int obj,int child,uint tid,uint when);
    [DllImport("user32.dll")] static extern IntPtr SetWinEventHook(uint first,uint last,IntPtr module,WinEvent callback,uint pid,uint tid,uint options);
    [DllImport("user32.dll")] static extern bool UnhookWinEvent(IntPtr hook);
    static long At(long now, uint tick, uint msg) {
        uint age=unchecked(tick-msg);
        return (long)age>now ? 0 : now-age;
    }
    static long Change(ulong now,ulong before) { return now>=before ? (long)(now-before) : -1; }
    static long[] UiTime(IntPtr w,int pid) {
        uint p;
        uint thread=GetWindowThreadProcessId(w,out p);
        if(thread!=0 && p==pid) {
            IntPtr h=OpenThread(0x0800,false,thread);
            if(h!=IntPtr.Zero) {
                try {
                    ulong a,b,k,u;
                    if(GetProcessIdOfThread(h)==pid && GetThreadTimes(h,out a,out b,out k,out u))
                        return new long[]{(long)(a>>16),(long)(k/10),(long)(u/10)};
                } finally {CloseHandle(h);}
            }
        }
        return null;
    }
    static long[] ResetTimes(DateTime begin, long elapsed) {
        try {
            string filter="*[System[Provider[@Name='Display'] and EventID=4101 and TimeCreated[timediff(@SystemTime) <= "+Math.Min(86400000L,Math.Max(600000L,elapsed+30000)) +"]]]";
            var query=new EventLogQuery("System",PathType.LogName,filter) {ReverseDirection=true};
            var times=new List<long>();
            using(var reader=new EventLogReader(query)) {
                for(int i=0;i<250;i++) {
                    using(var row=reader.ReadEvent()) {
                        if(row==null) break;
                        if(!row.TimeCreated.HasValue) continue;
                        long t=(long)(row.TimeCreated.Value.ToUniversalTime()-begin).TotalMilliseconds;
                        if(t<0) break;
                        if(t<=elapsed) times.Add(t);
                    }
                }
            }
            times.Reverse();
            return times.ToArray();
        } catch {return null;}
    }
    sealed class WindowFacts : IDisposable {
        const int MarkId=0x5a31;
        readonly long zero;
        readonly int pid;
        readonly DateTime begin;
        readonly WinEvent callback;
        readonly List<IntPtr> hooks=new List<IntPtr>();
        readonly Dictionary<IntPtr,int> windows=new Dictionary<IntPtr,int>(); 
        int nextSlot;
        readonly List<long[]> changes=new List<long[]>();
        readonly List<long[]> details=new List<long[]>();
        readonly List<long[]> desktop=new List<long[]>();
        readonly List<long> marks=new List<long>();
        readonly Process self=Process.GetCurrentProcess();
        int received, rejected, droppedChanges, droppedMarks, callbackErrors, dwmCode=-1, mask, lastSlot;
        bool registered, everRegistered, canDwm, closed;
        long[] prevUi;
        long prevTime, prevCpu, kernel, user;
        Dwm prev;
        internal WindowFacts(Process p, long origin) {
            zero=origin; pid=p.Id;
            begin=DateTime.UtcNow.AddMilliseconds(-Ms(zero));
            callback=Notify;
            Listen(3,3,16); // foreground changed to an app window
            Listen(10,11,1);       // user32 move/size start and end
            Listen(22,23,2);       // minimize start and end
            Listen(0x8002,0x8003,4); // top-level show and hide
            Listen(0x800b,0x800b,8); // top-level location or size
            Pump();
            try {
                prevCpu=self.TotalProcessorTime.Ticks/10;
                user=p.UserProcessorTime.Ticks/10; kernel=p.PrivilegedProcessorTime.Ticks/10;
                prevTime=Ms(zero); prevUi=UiTime(Largest(pid),pid);
                Composition(prevTime);
            } catch {}
        }
        void Listen(uint first,uint last,int bit) {
            if(pid<=0) return;
            try {
                IntPtr h=SetWinEventHook(first,last,IntPtr.Zero,callback,(uint)pid,0,0);
                if(h!=IntPtr.Zero) {hooks.Add(h); mask|=bit;}
            } catch {callbackErrors++;}
        }
        int Slot(IntPtr w) {
            if(w==IntPtr.Zero) return -1;
            int k;
            if(windows.TryGetValue(w,out k)) return k;
            if(windows.Count>=2048) windows.Clear();
            windows.Add(w,nextSlot);
            return nextSlot++;
        }
        long Relative(uint tick) {return At(Ms(zero),unchecked((uint)Environment.TickCount),tick);}
        void Notify(IntPtr hook,uint kind,IntPtr w,int obj,int child,uint tid,uint when) {
            try {
                received++;
                if(closed || (obj!=0 && obj!=-4) || child!=0 || !Owned(w,pid) || GetAncestor(w,2)!=w) {rejected++;return;}
                if(changes.Count>=32768) {droppedChanges++; return;}
                Rectangle size;
                if(!GetClientRect(w,out size)) return;
                changes.Add(new long[]{Relative(when),kind,Slot(w),size.Right,size.Bottom,
                    IsWindowVisible(w)?1:0,IsIconic(w)?1:0,IsZoomed(w)?1:0,Dpi(w),Sizing(w,pid),GetForegroundWindow()==w?1:0});
            } catch {callbackErrors++;}
        }
        internal void Pump() {
            if(closed) return;
            Message m;
            for(int i=0;i<96 && PeekMessageW(out m,IntPtr.Zero,0,0,1);i++) {
                if(m.kind!=0x312) { if(m.window!=IntPtr.Zero) DispatchMessageW(ref m);continue; }
                if(m.kind!=0x312 || m.key.ToUInt64()!=MarkId || !registered || !Owned(GetForegroundWindow(),pid)) continue;
                if(marks.Count>=1024) {droppedMarks++;continue;}
                marks.Add(Relative(m.when));
            }
            bool front=Owned(GetForegroundWindow(),pid);
            if(front && !registered) {
                registered=RegisterHotKey(IntPtr.Zero,MarkId,0x4006,0x39);
                if(registered) everRegistered=true;
            } else if(!front && registered) {
                UnregisterHotKey(IntPtr.Zero,MarkId); registered=false;
            }
        }
        internal int Count {get{return marks.Count;}}
        internal bool CanMark {get{return registered;}}
        void Composition(long t) {
            // DWM numbers describe the whole desktop, not missed presents for this application.
            try {
                Dwm data=new Dwm();
                data.size=(uint)Marshal.SizeOf(typeof(Dwm));
                if(data.size!=292) { dwmCode=-2;return; }
                dwmCode=DwmGetCompositionTimingInfo(IntPtr.Zero,ref data);
                if(dwmCode!=0) {canDwm=false;return;}
                if(canDwm) desktop.Add(new long[]{t,data.rateN,data.rateD,Change(data.refresh,prev.refresh),
                    Change(data.frame,prev.frame),Change(data.late,prev.late),Change(data.dropped,prev.dropped),
                    Change(data.missed,prev.missed),data.outstanding});
                prev=data; canDwm=true;
            } catch {canDwm=false;dwmCode=-3;}
        }
        internal long[] Tick(Process p,IntPtr w) {
            long t=Ms(zero);
            Composition(t);
            var ui=UiTime(w,pid);
            int slot=Slot(w);
            bool same=ui!=null && prevUi!=null && ui[0]==prevUi[0] && lastSlot==slot && prevUi[1]<=ui[1] && prevUi[2]<=ui[2];
            long clock=self.TotalProcessorTime.Ticks/10;
            long total=clock-prevCpu;
            long k=p.PrivilegedProcessorTime.Ticks/10, u=p.UserProcessorTime.Ticks/10;
            long gdi=-1,objects=-1;
            var h=OpenProcess(0x1000,false,pid);
            if(h!=IntPtr.Zero) {
                try {gdi=GetGuiResources(h,0);objects=GetGuiResources(h,1);} finally {CloseHandle(h);}
            }
            MemoryInfo mem=new MemoryInfo();
            mem.size=(uint)Marshal.SizeOf(typeof(MemoryInfo));
            bool ok=GlobalMemoryStatusEx(ref mem);
            int[] ac=PowerState();
            self.Refresh();
            details.Add(new long[]{t,t-prevTime,slot,same?ui[1]-prevUi[1]:-1,same?ui[2]-prevUi[2]:-1,
                k>=kernel?k-kernel:-1,u>=user?u-user:-1,p.HandleCount,p.Threads.Count,gdi,objects,
                ok?(long)mem.load:-1,ok?(long)(mem.spare/MB):-1,ac[0],ac[1],total,self.WorkingSet64/MB,
                Dpi(w),registered?1:0});
            prevTime=t;prevCpu=clock;kernel=k;user=u;prevUi=ui;lastSlot=slot;
            return details[details.Count-1];
        }
        internal object Drain() {
            var sample=new {windowChanges=changes.ToArray(),details=details.ToArray(),desktopWide=desktop.ToArray(),markerMs=marks.ToArray()};
            changes.Clear();details.Clear();desktop.Clear();marks.Clear();
            return sample;
        }
        internal long[] Times(){return marks.ToArray();}
        internal object Data(Process p,bool ended,long ms) {
            int? code=null;
            if(ended) try {code=p.ExitCode;} catch {}
            return new {
                exitCode=code,display4101Ms=ResetTimes(begin,ms),markerAvailable=everRegistered,
                received,rejected,droppedMarks,windowHookMask=mask,droppedChanges,callbackErrors,
                eventNames=new[]{"3 focused","10 move_start","11 move_end","22 minimize_start","23 minimize_end","32770 show","32771 hide","32779 geometry"},
                changeFields=new[]{"ms","event","window","w","h","visible","iconic","maximized","dpi","sizing","foreground"},
                
                detailFields=new[]{"ms","period_ms","window","ui_kernel_us","ui_user_us","app_kernel_us","app_user_us",
                    "handles","threads","gdi","user_objects","memory_load_pct","commit_spare_mib","ac","battery_saver",
                    "recorder_cpu_us","recorder_working_mib","dpi","marker_ready"},
                desktopResult=dwmCode,
                desktopFields=new[]{"ms","hz_n","hz_d","refresh_delta","frames_delta","late_delta","dropped_delta","missed_delta","outstanding"},
                freeMiBAfter=Free(Environment.SystemDirectory)
            };
        }
        public void Dispose() {
            if(closed)return;
            closed=true;
            if(registered) UnregisterHotKey(IntPtr.Zero,MarkId);
            foreach(var h in hooks) UnhookWinEvent(h);
            self.Dispose();
            GC.KeepAlive(callback);
        }
    }
}