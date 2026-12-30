// Local, bounded, numeric observer for two specific builds and their matching launchers.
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
    const string Exe = "53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966";
    const string Engine = "2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5";
    const string Other = "RENDERERHASH";
    static string label;
    const string Folder = "Telegram-windows-x86_64";
    const long MB=1048576;
    static readonly string Output=AppDomain.CurrentDomain.BaseDirectory;
    static volatile bool cancel;
    static volatile Presents active;
    static readonly Ctrl handler=OnControl;
    delegate bool Ctrl(uint code);
    delegate bool Visitor(IntPtr w,IntPtr data);
    [StructLayout(LayoutKind.Sequential)] struct Rectangle { public int Left,Top,Right,Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct Io { public ulong reads,writes,other,readBytes,writeBytes,otherBytes; }
    [StructLayout(LayoutKind.Sequential)] struct Power { public byte ac,flags,charge,saving; public uint seconds,total; }
    [DllImport("kernel32.dll")] static extern bool SetConsoleCtrlHandler(Ctrl callback,bool add);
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
    static bool OnControl(uint code) {
        cancel=true;
        if (code>1) { try { var a=active; if(a!=null) a.Dispose(); } catch {} }
        return true;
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
    static bool Candidate(Process p) {
        try {
            string path=p.MainModule.FileName;
            string root=Path.GetDirectoryName(path);
            if(!String.Equals(Path.GetFileName(root),Folder,StringComparison.OrdinalIgnoreCase)) return false;
            if(!String.Equals(Path.GetFileName(path),"Telegram.exe",StringComparison.OrdinalIgnoreCase)) return false;
            if(path.StartsWith(@"\\") || new DriveInfo(Path.GetPathRoot(path)).DriveType!=DriveType.Fixed) return false;
            bool beside=Directory.Exists(Path.Combine(Output,Folder));
            if(beside && !String.Equals(Path.GetFullPath(root),Path.GetFullPath(Path.Combine(Output,Folder)),StringComparison.OrdinalIgnoreCase)) {
                availableElsewhere=true;return false;
            }
            if(Largest(p.Id)==IntPtr.Zero) { if(beside) availableElsewhere=true;return false; }
            string lib=Path.Combine(root,"loom_gpui.dll");
            bool found=false;
            foreach(ProcessModule m in p.Modules)
                if(String.Equals(m.FileName,lib,StringComparison.OrdinalIgnoreCase)) { found=true; break; }
            if(!found || Hash(path)!=Exe || p.HasExited) return false;
            string dll = Hash(lib);
            if(dll!=Engine && dll!=Other) return false;
            label = dll==Engine ? "A" : "B";
            return true;
        } catch { return false; }
    }
    const string NewStart="STARTCHECKSUM";
    const string OldStart="1b1d6cb9aac43437b92aad33417c7e8dbe54b9a677b89561f138f466bd1fd0db";
    static bool Plain(string path) {
        return (File.GetAttributes(path)&FileAttributes.ReparsePoint)==0;
    }
    static bool availableElsewhere;
    static Process OpenOne(bool existingOnly) {
        Process p=Find();
        if(p!=null || existingOnly || cancel || availableElsewhere) return p;
        string start=Path.Combine(Output,"Start.exe");
        string app=Path.Combine(Output,Folder);
        if(!File.Exists(start) || !Directory.Exists(app)) return null;
        if(!Plain(start) || !Plain(app) || !Plain(Output)) return null;
        // Pin both launchers. Hold the file against changes through CreateProcess.
        Process child;
        using(var stable=new FileStream(start,FileMode.Open,FileAccess.Read,FileShare.Read)) {
            string sha=Hash(start);
            if(sha!=NewStart && sha!=OldStart) {
                Console.WriteLine("Незнакомый Start.exe. Проверь версию папки. Ничего не запущено.");
                return null;
            }
            Console.WriteLine("Открываю проверенный Start.exe. В нём выбери свой обычный способ запуска.");
            child=Process.Start(new ProcessStartInfo(start) { WorkingDirectory=Output, UseShellExecute=false });
        }
        if(child==null) return null;
        using(child) {
            var clock=Stopwatch.StartNew();
            long until=120000;
            bool left=false;
            while(!cancel && clock.ElapsedMilliseconds<until) {
                if(child.HasExited && !left) {
                    if(child.ExitCode!=0) return null;
                    left=true;
                    until=Math.Min(until,clock.ElapsedMilliseconds+25000);
                }
                Thread.Sleep(500);
                p=Find();
                if(p!=null) return p;
                // The new client may still be starting before it shows the first image.
                availableElsewhere=false;
            }
        }
        return null;
    }
    static Process Find() {
        Process match=null; int count=0;
        using(var current=Process.GetCurrentProcess()) {
            foreach(var p in Process.GetProcessesByName("Telegram")) {
                bool keep=false;
                try { keep=p.SessionId==current.SessionId && Candidate(p); } catch {}
                if(keep) { count++; if(match==null) { match=p; continue; } }
                p.Dispose();
            }
        }
        if(count==1) return match;
        if(count>1) availableElsewhere=true;
        if(match!=null) match.Dispose();
        return null;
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
    static object Measure(Process p,int seconds,bool basic) {
        int pid=p.Id;
        IntPtr window=Largest(pid);
        object system=Specs(Dpi(window));
        var samples=new List<long[]>();
        var resource=new List<long[]>();
        Console.WriteLine("Найдено окно Telegram на Loom, версия 1ab8929f, вариант "+label+".");
        bool ended=false;
        long elapsed=0;
        object timeline,observations;
        using(var gauges=new Counters(pid)) {
            long zero=Stopwatch.GetTimestamp();
            using (var facts=new WindowFacts(p,zero))
            using (var trace=new Presents(pid,zero)) {
                active=trace;
                bool events=false;
                if (!basic) try { events=trace.Start(); } catch { events=false; }
                if (!events) trace.Dispose();
                Console.WriteLine(events?"DXGI включён. События остаются в памяти до завершения замера.":"Расширенные события DXGI недоступны. Идёт базовый замер.");
                Console.WriteLine("Вернись в Telegram. При сбое нажми Ctrl+Shift+9 в Telegram. Нужна цифра сверху.");
                Console.WriteLine("Для проверки клавиш можно сразу поставить первую отметку.");
                Console.WriteLine("Не закрывай это окно до конца замера. Для остановки нажми Ctrl+C здесь.");
                long next=0, lastCpu=(long)p.TotalProcessorTime.TotalMilliseconds;
                long lastGauge=Ms(zero), start=lastGauge, nextGauge=start+1000;
                Io io; bool had=ReadIo(pid,out io);
                long lastRead=had?(long)io.readBytes:-1,lastWrite=had?(long)io.writeBytes:-1;
                while(!cancel && (elapsed=Ms(zero))<seconds*1000+start) {
                    if (p.HasExited) { ended=true; break; }
                    facts.Pump();
                    if(elapsed<next) { Thread.Sleep((int)Math.Min(85,next-elapsed)); continue; }
                    next=elapsed+200;
                    if(!Owned(window,pid)||!IsWindowVisible(window)||IsIconic(window)) window=Largest(pid);
                    Rectangle size=new Rectangle();
                    bool visible=Owned(window,pid) && GetClientRect(window,out size);
                    int maximized=visible ? (IsZoomed(window)?1:0) : -1;
                    int sizing=visible ? Sizing(window,pid) : -1;
                    long ping=-1, code=-1;
                    bool foreground=Owned(GetForegroundWindow(),pid);
                    if (visible) {
                        UIntPtr ignored;
                        long t=Stopwatch.GetTimestamp();
                        IntPtr ok=SendMessageTimeoutW(window,0,IntPtr.Zero,IntPtr.Zero,2|32,150,out ignored);
                        code=ok==IntPtr.Zero?Math.Max(1,Marshal.GetLastWin32Error()):0;
                        ping=(long)((Stopwatch.GetTimestamp()-t)*1000000.0/Stopwatch.Frequency);
                    }
                    samples.Add(new long[]{elapsed,visible?1:0,foreground?1:0,size.Right,size.Bottom,ping,code,maximized,sizing});
                    if (elapsed<nextGauge) continue;
                    nextGauge=elapsed+1000;
                    try {
                        p.Refresh();
                        long cpu=(long)p.TotalProcessorTime.TotalMilliseconds, stamp=Ms(zero);
                        long busy=(long)Math.Round((cpu-lastCpu)*1000.0/Math.Max(1,stamp-lastGauge)/Environment.ProcessorCount);
                        bool has=ReadIo(pid,out io);
                        long read=has?(long)io.readBytes:-1,write=has?(long)io.writeBytes:-1;
                        int[] g=gauges.Take();
                        resource.Add(new long[]{stamp,stamp-lastGauge,busy,p.WorkingSet64/MB,p.PrivateMemorySize64/MB,
                            read>=0&&lastRead>=0?(read-lastRead)/1024:-1,write>=0&&lastWrite>=0?(write-lastWrite)/1024:-1,
                            g[0],g[1],g[2],g[3],g[4],g[5],Ms(zero)-elapsed});
                        lastCpu=cpu;lastRead=read;lastWrite=write;lastGauge=stamp;
                        try { facts.Tick(p,window); } catch {}
                    } catch { if(p.HasExited) {ended=true;break;} }
                    if(!Console.IsOutputRedirected) Console.Write("\rОсталось {0,3} с. Отметок {1,3}. Клавиши {2}    ",Math.Max(0,seconds-(elapsed-start)/1000),facts.Count,facts.CanMark?"активны    ":"недоступны ");
                }
                facts.Pump();
                elapsed=Ms(zero);
                timeline=trace.Result();
                if(p.HasExited) ended=true;
                observations=facts.Data(p,ended,elapsed);
                Console.WriteLine("\nСохранено отметок — "+facts.Count+".");
                active=null;
            }
        }
        Console.WriteLine();
        return new {format=4,observations,build="1ab8929f",variant=label,system,display4101Previous4h=DisplayEvents(),basic,elapsedMs=elapsed,interrupted=cancel,processEnded=ended,timeline,
            pingFields=new[]{"ms","visible","foreground","window_w","window_h","wm_null_us","error","maximized","move_or_resize"},
            pings=samples,
            gaugeFields=new[]{"ms","period_ms","app_cpu_permille","working_mib","private_mib","read_kib","write_kib","gpu_max_engine_permille","gpu_3d_permille","gpu_dedicated_mb","gpu_shared_mb","system_cpu_permille","free_ram_mib","observer_ms"},
            gauges=resource};
    }
    static int Work(string[] args) {
        bool quick=args.Length==1 && args[0]=="--quick";
        bool basic=args.Length==1 && args[0]=="--basic";
        bool shortLaunch=args.Length==1 && args[0]=="--short";
        if(args.Length>0 && !quick && !basic && !shortLaunch) return 6;
        int duration=quick ? 12 : basic ? 18 : shortLaunch ? 22 : 120;
        if (!Environment.Is64BitProcess || !SetDefaultDllDirectories(0x800)) return 3;
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch {}
        string folder=Output.TrimEnd('\\');
        if(folder.StartsWith(@"\\") || new DriveInfo(Path.GetPathRoot(folder)).DriveType!=DriveType.Fixed ||
           String.Equals(Path.GetFileName(folder),Folder,StringComparison.OrdinalIgnoreCase) || Free(Output)<15) {
            Console.WriteLine("Распакуй утилиту в отдельную папку на локальном диске. Нужны 15 МиБ свободного места.");return 4;
        }
        Console.WriteLine("Диагностика Telegram на Loom  •  1ab8929f  •  {0} секунд",duration);
        Console.WriteLine("Только локальный JSON. Без снимков, содержимого окон и сетевой отправки.");
        Console.WriteLine("Оставь окно этой версии Telegram открытым. Настоящие данные входа для диагностики не нужны.");
        if(!SetConsoleCtrlHandler(handler,true)) { Console.WriteLine("Не удалось включить безопасную остановку замера.");return 5; }
        using (Process p=OpenOne(quick||basic)) {
            if(p==null) {
                Console.WriteLine("Не вижу одного открытого окна этой версии. Запусти её через Start.exe, разверни окно и повтори.");
                return 2;
            }
            object report=Measure(p,duration,basic);
            string json=new JavaScriptSerializer {MaxJsonLength=8000000}.Serialize(report);
            string file="Loom-"+Guid.NewGuid().ToString("N").Substring(0,8)+".json";
            using(var output=new FileStream(Path.Combine(Output,file),FileMode.CreateNew,FileAccess.Write,FileShare.None))
            using(var writer=new StreamWriter(output,new UTF8Encoding(false))) writer.WriteLine(json);
            Console.WriteLine("Готово. В папке рядом с утилитой сохранился файл {0}",file);
            return 0;
        }
    }
    public static int Main(string[] args) {
        int result=1;
        try {
            Console.OutputEncoding=new UTF8Encoding(false);
            result=Work(args);
        } catch { Console.WriteLine("Замер не завершился. Проверь доступ к папке и окно приложения."); }
        finally { if (active!=null) active.Dispose(); }
        if (!Console.IsInputRedirected && !Console.IsOutputRedirected) {
            try { Console.WriteLine("Нажми Enter, чтобы закрыть окно.");Console.ReadLine(); } catch {}
        }
        return result;
    }
}