// Local, filtered crash / hang minidumps of the verified child launched by Study.
// Never put a .dmp in the portable distribution or the session ZIP.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Runtime.InteropServices;
using System.Threading;
using Microsoft.Win32.SafeHandles;

internal static partial class FrameCheck {
    sealed class CrashNote : IDisposable {
        // MiniDumpFilterMemory | MiniDumpFilterModulePaths |
        // MiniDumpWithoutOptionalData | MiniDumpWithThreadInfo
        // | MiniDumpWithFullMemoryInfo | MiniDumpWithUnloadedModules.
        // VM layout is metadata only. Never copy the process heap.
        const uint Filtered=0x1ca8;
        const int DumpBudgetMiB=96;
        const long QuietPeriod=60000;
        [StructLayout(LayoutKind.Sequential, Pack=4)] struct ExceptionInfo {
            internal uint Thread;
            internal IntPtr LocalToChild;
            internal int ClientPointers;
        }
        [DllImport("dbghelp.dll",SetLastError=true,ExactSpelling=true)]
        static extern bool MiniDumpWriteDump(IntPtr proc, uint pid, SafeFileHandle output, uint flags, IntPtr frame, IntPtr extra, IntPtr callback);
        readonly object latch=new object();
        readonly List<long[]> status=new List<long[]>();
        readonly string privatePath;
        readonly string token;
        readonly long zero;
        MemoryMappedFile map;
        MemoryMappedViewAccessor view;
        EventWaitHandle fired, done;
        AutoResetEvent hung;
        ManualResetEvent stopping;
        Thread worker;
        Process child;
        long saved, previous=-QuietPeriod,previousManual=-15000;
        int taken, failed, suppressed, round, hint, partialCopyRetries;
        volatile bool crashed, attached;
        volatile bool closed;
        internal CrashNote(string dir, string run, long origin) {
            privatePath=Path.Combine(dir,run);
            token=run;
            zero=origin;
        }
        internal bool Prepare() {
            if(IntPtr.Size!=8 || Marshal.SizeOf(typeof(ExceptionInfo))!=16) return false;
            try {
                string name=@"Local\LoomTrace-"+token;
                map=MemoryMappedFile.CreateNew(name+"M",64,MemoryMappedFileAccess.ReadWrite);
                view=map.CreateViewAccessor();
                bool made;
                fired=new EventWaitHandle(false,EventResetMode.AutoReset,name+"R",out made);
                if(!made) return false;
                done=new EventWaitHandle(false,EventResetMode.AutoReset,name+"D",out made);
                if(!made) return false;
                stopping=new ManualResetEvent(false);
                hung=new AutoResetEvent(false);
                return true;
            } catch {return false;}
        }
        internal void Watch(Process launched) {
            if(hung==null) return;
            child=launched;
            worker=new Thread(new ThreadStart(Listen));
            worker.IsBackground=true;
            worker.Start();
        }
        internal bool NoticeReady {
            get {
                if(attached) return true;
                try {if(child!=null && view.ReadUInt64(0)==(ulong)child.Id) attached=true;} catch {}
                return attached;
            }
        }
        internal void Hang(int index) {
            long now=Ms(zero);
            if(hung==null||worker==null||crashed||closed) return;
            if(index==1) {
                if(now-previous<QuietPeriod) {round=0; suppressed++;return;}
                previous=now;
                round=1;
            } else if(index==2 && round==1) round=2;
            else return;
            Interlocked.Exchange(ref hint,index);
            hung.Set();
        }
        internal bool Snapshot() {
            long now=Ms(zero);
            if(hung==null||worker==null||crashed||closed||now-previousManual<15000||taken>=12||saved>=DumpBudgetMiB*MB)return false;
            if(Interlocked.CompareExchange(ref hint,4,0)!=0)return false;
            previousManual=now;
            hung.Set();return true;
        }
        void Listen() {
            var signals=new WaitHandle[]{fired,stopping,hung};
            try {
                for(;;) {
                    int which=WaitHandle.WaitAny(signals);
                    if(which==1 || closed) return;
                    if(which==0) {
                        try {
                            if(!NoticeReady) {Log(3,-10,0,0,0,-1,0);continue;}
                            crashed=true;
                            Capture(3);
                        } finally {done.Set();}
                        return;
                    }
                    int idx=Interlocked.Exchange(ref hint,0);
                    if(idx!=0) Capture(idx);
                }
            } catch { try { Log(0,-11,0,0,0,-1,0); if(crashed) done.Set(); } catch {} }
        }
        void Log(int kind,int result,long spent,long size,long code,int module,long offset) {
            lock(latch) {
                if(result!=0) failed++;
                status.Add(new long[]{Ms(zero),kind,result,spent,size,code,module,offset});
            }
        }
        internal List<long[]> Drain() {
            lock(latch) {
                var copy=new List<long[]>(status); status.Clear();return copy;
            }
        }
        static readonly string[] Names={"Telegram.exe","loom_gpui.dll","swiftCore.dll","Foundation.dll","dxgi.dll","d3d11.dll","dcomp.dll","KERNELBASE.dll","ntdll.dll","ucrtbase.dll","user32.dll","win32u.dll","igc64.dll","igd10iumd64.dll","igd12umd64.dll","nvwgf2umx.dll","atidxx64.dll","Qt6Core.dll","Probe.exe"};
        void Location(long address,out int module,out long offset) {
            module=-1; offset=0;
            try {
                foreach(ProcessModule image in child.Modules) {
                    long start=image.BaseAddress.ToInt64();
                    if(address<start || address-start>=image.ModuleMemorySize) continue;
                    for(int i=0;i<Names.Length;i++) if(String.Equals(image.ModuleName,Names[i],StringComparison.OrdinalIgnoreCase)) {
                        module=i;offset=address-start;break;
                    }
                    break;
                }
            } catch {}
        }
        // DbgHelp reports HRESULT_FROM_WIN32(ERROR_PARTIAL_COPY) if the target
        // changes during capture. Retry once with exactly the same filtering.
        int WriteFiltered(FileStream output,IntPtr frame) {
            if(MiniDumpWriteDump(child.Handle,(uint)child.Id,output.SafeFileHandle,Filtered,frame,IntPtr.Zero,IntPtr.Zero)) return 0;
            int err=Marshal.GetLastWin32Error();
            return err==0?-7:err;
        }
        void Capture(int kind) {
            long started=Ms(zero), code=0, offset=0, size=0;
            int index=-1, result=-1;
            IntPtr frame=IntPtr.Zero;
            string partial=null;
            bool crash=kind==3, created=false;
            try {
                if(child==null || child.HasExited) {result=-2;return;}
                if(crash) {
                    code=(long)view.ReadUInt64(16);
                    var info=new ExceptionInfo {Thread=(uint)view.ReadUInt64(8),LocalToChild=new IntPtr(view.ReadInt64(32)),ClientPointers=1};
                    if(info.Thread==0 || info.LocalToChild==IntPtr.Zero) {result=-3;return;}
                    frame=Marshal.AllocHGlobal(Marshal.SizeOf(info));
                    Marshal.StructureToPtr(info,frame,false);
                }
                // Reserve space for the application and one final fault.
                if(!crash && (saved>=DumpBudgetMiB*MB || taken>=12)) {result=-4;return;}
                string root=Path.GetDirectoryName(privatePath);
                if(Free(Path.GetDirectoryName(root))<DiskFloor+128) {result=-5;return;}
                Directory.CreateDirectory(privatePath);
                if(!Ordinary(root) || !Ordinary(privatePath)) {result=-6;return;}
                string file=Path.Combine(privatePath,(crash?"Crash-":kind==4?"Snapshot-":"Hang-")+started.ToString("D10")+".dmp");
                partial=file+".work";
                using(var output=new FileStream(partial,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    created=true;
                    result=WriteFiltered(output,frame);
                    if((result==unchecked((int)0x8007012B) || result==299)
                        && Ms(zero)-started<1200 && !child.HasExited && !closed) {
                        partialCopyRetries++;
                        output.SetLength(0);
                        output.Seek(0,SeekOrigin.Begin);
                        Thread.Sleep(12);
                        result=WriteFiltered(output,frame);
                    }
                    if(result!=0)return;
                    result=-9;
                    size=output.Length;
                    if(size<32) {result=-8;return;}
                }
                if(!crash && size>DumpBudgetMiB*MB-saved) {result=-4;return;}
                if(Free(Path.GetDirectoryName(root))<DiskFloor) {result=-5;return;}
                File.Move(partial,file); partial=null;
                saved+=size;
                taken++;
                result=0;
                if(crash) Location(view.ReadInt64(24),out index,out offset);
            } catch {result=-9;}
            finally {
                if(frame!=IntPtr.Zero) Marshal.FreeHGlobal(frame);
                if(created && partial!=null) try { File.Delete(partial); } catch {}
                Log(kind,result,Ms(zero)-started,size,code,index,offset);
            }
        }
        internal int Count { get {return taken;} }
        internal int Errors { get {return failed;} }
        internal object Final() {
            return new {flags=Filtered, noticeReady=attached, crashed,taken,failed,suppressed,partialCopyRetries,bytes=saved,maximumHangMiB=DumpBudgetMiB,images=Names};
        }
        public void Dispose() {
            if(closed) return;
            closed=true;
            if(stopping!=null) stopping.Set();
            // The child keeps its own handle after "stop and leave Telegram open".
            // LastChance is one-shot. Leave its acknowledgement signalled so it
            // never waits for a collector that has already gone away.
            if(done!=null && child!=null && !crashed) done.Set();
            if(worker!=null && worker.IsAlive && !worker.Join(4500)) return;
            foreach(var d in new IDisposable[]{view,map,fired,done,stopping,hung}) if(d!=null) d.Dispose();
        }
    }
}