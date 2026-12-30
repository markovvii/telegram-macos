using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Globalization;
using System.Diagnostics.Eventing.Reader;
using System.IO;
using System.Management;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Web.Script.Serialization;

internal static partial class FrameCheck {
    const long MB=1048576;
    delegate bool Visitor(IntPtr w,IntPtr data);
    [StructLayout(LayoutKind.Sequential)] struct Rectangle { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct Io { public ulong reads,writes,other,readBytes,writeBytes,otherBytes; }
    [StructLayout(LayoutKind.Sequential)] struct Power { public byte ac,flags,charge,saving; public uint seconds,total; }
    [DllImport("user32.dll")] static extern bool EnumWindows(Visitor callback,IntPtr data);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w,out uint process);
    [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr w,out Rectangle rect);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr window);
    [StructLayout(LayoutKind.Sequential)] struct ThreadState {
        public uint Size, Flags;
        public IntPtr Active, Focus, Capture, MenuOwner, MoveSize, Caret;
        public Rectangle CaretBox;
    }
    [DllImport("user32.dll")] static extern bool GetGUIThreadInfo(uint thread, ref ThreadState state);
    static int Sizing(IntPtr w,int pid) {
        uint p;
        uint thread=GetWindowThreadProcessId(w,out p);
        if (thread==0 || p!=pid) return -1;
        ThreadState state=new ThreadState();
        state.Size=(uint)Marshal.SizeOf(typeof(ThreadState));
        if(!GetGUIThreadInfo(thread, ref state)) return -1;
        return (state.Flags & 2)!=0 && state.MoveSize==w ? 1 : 0;
    }
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr w);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr w);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetDpiForWindow(IntPtr w);
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [DllImport("kernel32.dll")] static extern bool GetProcessIoCounters(IntPtr process,out Io io);
    [DllImport("kernel32.dll")] static extern bool GetSystemPowerStatus(out Power p);
    [DllImport("user32.dll",ExactSpelling=true,SetLastError=true)]
    static extern IntPtr SendMessageTimeoutW(IntPtr w,uint message,IntPtr wp,IntPtr lp,uint flags,uint timeout,out UIntPtr result);
    [DllImport("kernel32.dll")] static extern bool SetDefaultDllDirectories(uint paths);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern bool GetDiskFreeSpaceEx(string path,out ulong available,out ulong total,out ulong free);

    [DllImport("kernel32.dll")] static extern IntPtr OpenProcess(uint rights, bool inherit, int pid);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    static bool ReadIo(int pid,out Io value) {
        value=new Io();
        IntPtr h=OpenProcess(0x1000,false,pid);
        if(h==IntPtr.Zero) return false;
        try {return GetProcessIoCounters(h,out value);} finally {CloseHandle(h);}
    }
    static int DisplayEvents() {
        try {
            string filter="*[System[Provider[@Name='Display'] and EventID=4101 and TimeCreated[timediff(@SystemTime) <= 14400000]]]";
            var query=new EventLogQuery("System",PathType.LogName,filter) {ReverseDirection=true};
            using(var reader=new EventLogReader(query)) {
                int count=0;
                while(count<250) { using(var row=reader.ReadEvent()) { if(row==null) break; count++; } }
                return count;
            }
        } catch {return -1;}
    }
    static string Hash(string file) {
        using (var stream=File.Open(file,FileMode.Open,FileAccess.Read,FileShare.Read|FileShare.Delete))
        using (var hash=SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(stream)).Replace("-","").ToLowerInvariant();
    }
    static bool Owned(IntPtr w, int pid) {
        uint p;
        return w!=IntPtr.Zero && GetWindowThreadProcessId(w,out p)!=0 && p==pid;
    }
    static IntPtr Largest(int pid) {
        IntPtr chosen=IntPtr.Zero;
        long max=0;
        Visitor callback=delegate(IntPtr w,IntPtr unused) {
            Rectangle rect;
            if(Owned(w,pid) && IsWindowVisible(w) && !IsIconic(w) && GetClientRect(w,out rect)) {
                long n=(long)rect.Right*rect.Bottom;
                if(n>max) { chosen=w; max=n; }
            }
            return true;
        };
        EnumWindows(callback,IntPtr.Zero);
        return chosen;
    }
    static long Free(string path) {
        try {
            ulong available,total,unused;
            if (!path.StartsWith(@"\\") && GetDiskFreeSpaceEx(path,out available,out total,out unused))
                return (long)(available/MB);
        } catch {}
        return -1;
    }
    static int[] PowerState() {
        Power p;
        return GetSystemPowerStatus(out p)?new int[]{p.ac,p.saving}:new int[]{-1,-1};
    }
    static object Specs(uint dpi) {
        string cpu=""; long memoryMiB=-1, osBuild=-1;
        var devices=new List<object>();
        Query("SELECT Name FROM Win32_Processor",delegate(ManagementBaseObject r){cpu=Text(r["Name"]);});
        Query("SELECT TotalVisibleMemorySize,BuildNumber FROM Win32_OperatingSystem",delegate(ManagementBaseObject r){
            osBuild=Convert.ToInt64(r["BuildNumber"]); memoryMiB=Convert.ToInt64(r["TotalVisibleMemorySize"])/1024;
        });
        Query("SELECT Name,DriverVersion,CurrentRefreshRate,CurrentHorizontalResolution,CurrentVerticalResolution FROM Win32_VideoController",delegate(ManagementBaseObject r) {
            devices.Add(new {gpu=Text(r["Name"]),driver=Text(r["DriverVersion"]),width=Num(r["CurrentHorizontalResolution"]),
                height=Num(r["CurrentVerticalResolution"]),refreshHz=Num(r["CurrentRefreshRate"])});
        });
        return new {osBuild,cpu,logicalCpus=Environment.ProcessorCount,memoryMiB,devices,dpiForWindow=dpi,power=PowerState(),
            systemFreeMiB=Free(Environment.SystemDirectory),profileDriveFreeMiB=Free(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData))};
    }
    static int Num(object v) { return v==null?-1:Convert.ToInt32(v); }
    static string Text(object v) {
        string s=Convert.ToString(v,CultureInfo.InvariantCulture).Trim();
        int at=s.IndexOf(" @ ",StringComparison.Ordinal);if(at>=0) s=s.Substring(0,at);
        if(s.Length>128 || s.IndexOfAny(new char[]{'\\','/','@','\n','\r'})!=-1) return "";
        return s;
    }
    static void Query(string query,Action<ManagementBaseObject> onRow) {
        try {
            using(var q=new ManagementObjectSearcher(query)) {
                q.Options.Timeout=TimeSpan.FromSeconds(3);
                using(var data=q.Get()) foreach(ManagementObject row in data) using(row) {onRow(row);}
            }
        } catch {}
    }
    static long Ms(long zero) { return (long)((Stopwatch.GetTimestamp()-zero)*1000.0/Stopwatch.Frequency); }
    static uint Dpi(IntPtr w) {try {return GetDpiForWindow(w);} catch{return 0;}}
    const long DiskFloor=2048;
    internal static bool RoomFor(string path,long bytes) {
        return bytes>=0 && Free(path)>=DiskFloor+64+bytes/MB+(bytes%MB==0?0:1);
    }
    static bool Ordinary(string dir) {return (File.GetAttributes(dir)&FileAttributes.ReparsePoint)==0;}
    static long NowUs(long start){return (long)((Stopwatch.GetTimestamp()-start)*1000000.0/Stopwatch.Frequency);}
}
