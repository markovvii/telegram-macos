// .NET Framework 4.7.2+, x64. No ETL file. The provider and both filters are mandatory.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Threading;

internal sealed class Presents : IDisposable {
    static readonly Guid Provider = new Guid("ca11c036-0102-4a2d-a6ad-f03cfed5d3c9");
    [StructLayout(LayoutKind.Sequential)] struct Filter {
        public long Address;
        public uint Size, Kind;
        public Filter(IntPtr address, uint size, uint kind) {
            Address = address.ToInt64(); Size = size; Kind = kind;
        }
    }
    [StructLayout(LayoutKind.Sequential)] struct Parameters {
        public uint Version, Properties, Flags;
        public Guid Source;
        public IntPtr Filters;
        public uint Count;
    }
    [StructLayout(LayoutKind.Explicit, Size=448)] struct Log {
        [FieldOffset(8)] public IntPtr Logger;
        [FieldOffset(28)] public uint Mode;
        [FieldOffset(376)] public long Hz;
        [FieldOffset(392)] public uint Clock;
        [FieldOffset(416)] public uint Lost;
        [FieldOffset(424)] public IntPtr Callback;
    }
    [StructLayout(LayoutKind.Explicit, Size=112)] struct Record {
        [FieldOffset(4)] public ushort Flags;
        [FieldOffset(8)] public uint Tid;
        [FieldOffset(12)] public uint Pid;
        [FieldOffset(16)] public long Qpc;
        [FieldOffset(24)] public Guid Provider;
        [FieldOffset(40)] public ushort Id;
        [FieldOffset(42)] public byte Version;
        [FieldOffset(86)] public ushort Size;
        [FieldOffset(96)] public IntPtr Data;
    }
    [UnmanagedFunctionPointer(CallingConvention.Winapi)] delegate void RecordFn(ref Record r);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
    static extern uint StartTraceW(out ulong session, string name, IntPtr properties);
    [DllImport("advapi32.dll",CharSet=CharSet.Unicode,ExactSpelling=true)]
    static extern uint ControlTraceW(ulong session, string name, IntPtr properties, uint control);
    [DllImport("advapi32.dll")] static extern uint EnableTraceEx2(ulong session, ref Guid provider, uint control, byte level, ulong keywords, ulong all, uint timeout, ref Parameters options);
    [DllImport("advapi32.dll",SetLastError=true,ExactSpelling=true)] static extern ulong OpenTraceW(ref Log log);
    [DllImport("advapi32.dll")] static extern uint CloseTrace(ulong reader);
    [DllImport("advapi32.dll")] static extern uint ProcessTrace(ref ulong reader, uint count, IntPtr start, IntPtr end);

    struct Begin { public long Qpc, Swap; public int Flags, Sync; }
    readonly Dictionary<uint,Begin> open = new Dictionary<uint,Begin>();
    readonly Dictionary<long,int> indices = new Dictionary<long,int>();
    List<long[]> timings = new List<long[]>(512);
    readonly object eventsLock=new object();
    int nextIndex, abandoned;
    public List<long[]> Drain() {
        lock(eventsLock) {var old=timings;timings=new List<long[]>(Math.Min(1024,old.Count+32));return old;}
    }
    readonly object gate = new object();
    readonly int target;
    readonly long zero;
    RecordFn callback;
    IntPtr props, logger;
    Log log;
    Thread thread;
    bool started, reading, closed;
    ulong session, reader;
    int bad, foreign, truncated, orphan, test, unknown;
    uint startCode=9999, enableCode=9999, openCode=9999, stopCode=9999, parseCode=9999;
    int dropped, lostBuffers;
    public Presents(int pid, long timestamp) { target=pid; zero=timestamp; }
    long Us(long tick) { return (long)Math.Round((tick-zero)*(1000000.0/Stopwatch.Frequency)); }
    void Event(ref Record r) { lock(eventsLock) { Observe(ref r); } }
    void Observe(ref Record r) {
        try {
            if (r.Provider!=Provider) return;
            if (r.Pid!=target) { foreign++; return; }
            if (r.Id!=42 && r.Id!=43) { unknown++; return; }
            if (r.Version!=0 || r.Data==IntPtr.Zero || (r.Flags&32)!=0 || r.Size<(r.Id==42?16:4)) { bad++; return; }
            if (r.Id==42) {
                if(open.Count>=4096) {abandoned+=open.Count; open.Clear();}
                if (open.ContainsKey(r.Tid)) orphan++;
                open[r.Tid]=new Begin{Qpc=r.Qpc, Swap=Marshal.ReadInt64(r.Data), Flags=Marshal.ReadInt32(r.Data,8), Sync=Marshal.ReadInt32(r.Data,12)};
                return;
            }
            Begin b;
            if (!open.TryGetValue(r.Tid,out b)) { orphan++; return; }
            open.Remove(r.Tid);
            if ((b.Flags&1)!=0) { test++; return; }
            if (b.Qpc<zero || r.Qpc<b.Qpc) { bad++; return; }
            if (timings.Count>=65536) { truncated++; return; }
            int index;
            if (!indices.TryGetValue(b.Swap,out index)) { if(indices.Count>=4096) indices.Clear(); index=nextIndex++; indices[b.Swap]=index; }
            timings.Add(new long[]{Us(b.Qpc), Us(r.Qpc), index, Marshal.ReadInt32(r.Data), b.Flags,b.Sync});
        } catch { bad++; }
    }
    public bool Start() {
        lock(gate) {
            if (closed || IntPtr.Size!=8 || Marshal.SizeOf(typeof(Parameters))!=48 || !Stopwatch.IsHighResolution) return false;
            string name="LoomFrameCheck-"+Guid.NewGuid().ToString("N");
            const int size=120+2048+2048;
            props=Marshal.AllocHGlobal(size);
            Marshal.Copy(new byte[size],0,props,size);
            Marshal.WriteInt32(props,0,size);
            Marshal.WriteInt32(props,40,1);
            Marshal.WriteInt32(props,44,0x20000);
            Marshal.WriteInt32(props,48,64);
            Marshal.WriteInt32(props,64,0x10000100); // one shared buffer pool, real-time only
            Marshal.WriteInt32(props,68,1);
            Marshal.WriteInt32(props,116,120);
            startCode=StartTraceW(out session,name,props);
            if (startCode!=0) return false;
            started=true;
            logger=Marshal.StringToHGlobalUni(name);
            callback=Event;
            log=new Log{Logger=logger,Mode=0x10001100,Callback=Marshal.GetFunctionPointerForDelegate(callback)};
            reader=OpenTraceW(ref log);
            if (reader==ulong.MaxValue) { openCode=(uint)Marshal.GetLastWin32Error(); return false; }
            openCode=0; reading=true;
            thread=new Thread(new ThreadStart(Read));
            thread.IsBackground=true; thread.Start();
            IntPtr mem=Marshal.AllocHGlobal(48);
            try {
                Marshal.WriteInt32(mem,0,target);
                Marshal.Copy(new short[]{1,2,42,43},0,IntPtr.Add(mem,8),4);
                IntPtr f=IntPtr.Add(mem,16);
                Marshal.StructureToPtr(new Filter(mem,4,0x80000004),f,false);
                Marshal.StructureToPtr(new Filter(IntPtr.Add(mem,8),8,0x80000200),IntPtr.Add(f,16),false);
                Parameters options=new Parameters{Version=2,Filters=f,Count=2};
                Guid provider=Provider;
                enableCode=EnableTraceEx2(session, ref provider,1,5,0x8000000000000002UL,0,2000,ref options);
                return enableCode==0;
            } finally { Marshal.FreeHGlobal(mem); }
        }
    }
    void Read() {
        try { ulong handle=reader; parseCode=ProcessTrace(ref handle,1,IntPtr.Zero,IntPtr.Zero); }
        catch { parseCode=9998; }
    }
    public void Dispose() {
        lock (gate) {
            if (closed) return;
            if (started) {
                stopCode=ControlTraceW(session,null,props,1);
                if (stopCode!=0 && stopCode!=4201) stopCode=ControlTraceW(session,null,props,1);
                dropped=Marshal.ReadInt32(props,88);
                lostBuffers=Marshal.ReadInt32(props,100);
            }
            bool ended=thread==null || thread.Join(2200);
            if (reading) CloseTrace(reader);
            if (!ended) ended=thread.Join(1500);
            if (ended && logger!=IntPtr.Zero) Marshal.FreeHGlobal(logger);
            if (props!=IntPtr.Zero) Marshal.FreeHGlobal(props);
            closed=true;
            GC.KeepAlive(callback);
        }
    }
    internal int Loss {get{return enableCode==0 && stopCode==0 ? Math.Max(0,dropped)+truncated : -1;}}
    internal bool Incomplete {get{return truncated!=0 || bad!=0 || lostBuffers!=0 || dropped!=0 ||
            orphan!=0 || abandoned!=0 || log.Lost!=0 ||
            (enableCode==0 && (parseCode!=0 || stopCode!=0 || thread==null || thread.IsAlive ||
            open.Count!=0 || timings.Count!=0));}}
    public object Result() {
        Dispose();
        bool finished=thread!=null && !thread.IsAlive;
        return new {
            startCode, openCode, enableCode, stopCode, parseCode, finished,
            qpcHz=Stopwatch.Frequency, traceHz=log.Hz, clock=log.Clock, dropped, lostBuffers, readerLost=log.Lost,
            bad, foreign, truncated, orphan, test, unknown, abandoned, unpaired=finished?open.Count:-1,
            columns=new[]{"enter_us","return_us","chain","result","flags","sync_interval"},
            pendingOnExit=finished?timings.Count:-1
        };
    }
}