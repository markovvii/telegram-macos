// An isolated, temporary offline demo. This launcher has no login or desktop recording mode.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;

internal static class Demo {
    const string Name="Telegram-windows-x86_64", Product="Telegram.exe", Library="loom_gpui.dll";
    const string Original="2041baa0fb0ce2e959ffa4a8030086e95e68cbf3b4a0134b82a6264dbf1d07e5";
    const string Repaired="e3001c38d6dab54db245b394f73bfa15771d8c1a2862651b17bc34f3fb8d5ac1";
    const string Retail="53626e936c26eb89575b4f68ffb0ba608c84407ecb96da386b93ecfa78c4b966";
    const string Film="c89acf692df9c05417d53d47f0b60363c0960e5b126273a5f927078fc7b43716";
    static readonly string Root=AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
    static readonly string Runtime=Path.Combine(Root,"DemoRuntime2");
    static readonly string Stage=Path.Combine(Runtime,Name);
    static readonly string Client=Path.Combine(Stage,Product);
    static readonly string Capture=Path.Combine(Root,"WindowFilm2.dll");
    static readonly string Stock=Path.Combine(Directory.GetParent(Root).FullName,Name);
    static readonly List<FileStream> locks=new List<FileStream>();
    static readonly List<string> created=new List<string>();
    static readonly HashSet<string> dirs=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
    static volatile bool cancel;
    static bool owned;
    static Process viewer;
    static string variant;
    static readonly string[] allowed={"ALLUSERSPROFILE","COMMONPROGRAMFILES","COMSPEC","SYSTEMROOT","WINDIR","SYSTEMDRIVE","PROGRAMFILES","PROGRAMDATA","PATHEXT","PROCESSOR_ARCHITECTURE","PROCESSOR_IDENTIFIER","NUMBER_OF_PROCESSORS","PUBLIC","OS","USERNAME","COMPUTERNAME","USERDOMAIN"};
    [StructLayout(LayoutKind.Sequential)] struct Report {
        public int width,height,samples,captured,replaced,idle,skipped,elapsed,reason;
    }
    [DllImport("kernel32.dll")] static extern bool SetDefaultDllDirectories(uint paths);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateHardLink(string link,string source,IntPtr reserved);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateDirectory(string path,IntPtr reserved);
    [DllImport("kernel32.dll",CharSet=CharSet.Unicode)] static extern IntPtr LoadLibraryEx(string path,IntPtr file,uint flags);
    [DllImport("kernel32.dll",CharSet=CharSet.Ansi,ExactSpelling=true)] static extern IntPtr GetProcAddress(IntPtr lib,string symbol);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr w);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr w);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr w);
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr w,out uint pid);
    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr value);
    [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int CaptureMethod(IntPtr w,uint pid,int fps,int version,ulong stamp,ref Report r);

    static void Check(bool value,string label) {if(!value)throw new InvalidOperationException(label);}
    static void Plain(string p) {
        Check((File.GetAttributes(p)&FileAttributes.ReparsePoint)==0,"Для теста нужна обычная локальная папка.");
    }
    static string Sum(FileStream s) {
        using(var hash=SHA256.Create()) return BitConverter.ToString(hash.ComputeHash(s)).Replace("-","").ToLowerInvariant();
    }
    static string Hash(string path) {
        using(var file=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.Read))return Sum(file);
    }
    static void Lock(string p,string expected) {
        var f=File.Open(p,FileMode.Open,FileAccess.Read,FileShare.Read);
        locks.Add(f);
        Check(Sum(f)==expected,"Содержимое файла не совпадает с проверенной сборкой.");
    }
    static void Mkdir(string p) {
        if(dirs.Contains(p))return;
        if(!String.Equals(p,Runtime,StringComparison.OrdinalIgnoreCase))Mkdir(Path.GetDirectoryName(p));
        Check(CreateDirectory(p,IntPtr.Zero),"Папка DemoRuntime2 занята. Закрой предыдущий тест или распакуй демо в новую папку.");
        if(p==Runtime) owned=true;
        Plain(p);dirs.Add(p);
    }
    static Dictionary<string,string> Catalog() {
        var files=new Dictionary<string,string>(StringComparer.OrdinalIgnoreCase);
        using(var f=Assembly.GetExecutingAssembly().GetManifestResourceStream("Payload"))
        using(var t=new StreamReader(f,Encoding.UTF8)) {
            string l;
            while((l=t.ReadLine())!=null) {
                var name=l.Substring(66).Replace('/','\\');
                Check(!Path.IsPathRooted(name) && !name.Contains(':') && !name.Split('\\').Any(s=>s=="."||s==".."||s==""),"Ошибка карты файлов.");
                files.Add(name,l.Substring(0,64));
            }
        }
        Check(files.Count==3880 && files[Product]!=Retail && files[Library]==Original && files.ContainsKey("Info.plist"),"Нужна тестовая версия.");
        return files;
    }
    static void Materialize(string rel,string expected,string from) {
        string p=Path.Combine(Stage,rel);
        Mkdir(Path.GetDirectoryName(p));
        Plain(from);
        if(new FileInfo(from).Length>=512*1024 && CreateHardLink(p,from,IntPtr.Zero)) {
            // Hold the original against writes for the whole demo, including writes via the new link.
            created.Add(p);Lock(p,expected);
        } else {
            if(new FileInfo(from).Length>=512*1024)
                Check(new DriveInfo(Path.GetPathRoot(p)).AvailableFreeSpace>new FileInfo(from).Length+(270L<<20),"На диске мало свободного места для копии.");
            File.Copy(from,p,false);created.Add(p);
            Check(Hash(p)==expected,"Установленная версия отличается от 1ab8929f.");
        }
    }
    static void Prepare() {
        Check(!Root.StartsWith(@"\\") && new DriveInfo(Path.GetPathRoot(Root)).DriveType==DriveType.Fixed,"Распакуй на локальный диск.");
        Check(new DriveInfo(Path.GetPathRoot(Root)).AvailableFreeSpace>335L*1048576,"Для запуска оставь не меньше 335 МиБ свободного места.");
        Plain(Root);Plain(Directory.GetParent(Root).FullName);
        Check(Directory.Exists(Stock) && File.Exists(Path.Combine(Stock,Product)),"Положи папку с Demo2.exe рядом с прежним Start.exe. Не внутрь Telegram-windows-x86_64.");
        Plain(Stock); Plain(Path.Combine(Stock,Product));
        Check(Hash(Path.Combine(Stock,Product))==Retail,"Нужна прежняя портативная версия 1ab8929f для Windows x64.");
        foreach(var other in Process.GetProcessesByName("Telegram")) {
            bool conflict=false;
            using(other) {
                try {conflict=String.Equals(other.MainModule.FileName,Path.Combine(Stock,Product),StringComparison.OrdinalIgnoreCase);}
                catch {}
            }
            Check(!conflict,"Сначала выйди из старой тестовой сборки через её меню в трее. Выходить из аккаунта не нужно.");
        }
        if(variant=="B")Check(File.Exists(Path.Combine(Root,"Engine-B.bin")),"Не хватает компонента B.");
        Plain(Capture);Lock(Capture,Film);
        var files=Catalog();Mkdir(Stage);
        var seen=new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach(var kv in files) {
            if(cancel)throw new OperationCanceledException();
            string rel=kv.Key;
            if(rel==Product)Materialize(rel,kv.Value,Path.Combine(Root,"Sample.bin"));
            else if(rel==Library)Materialize(rel,variant=="B"?Repaired:Original,Path.Combine(Root,"Engine-"+variant+".bin"));
            else {
                string p=Path.Combine(Stock,rel);
                for(string d=Path.GetDirectoryName(p);d!=Stock && seen.Add(d);d=Path.GetDirectoryName(d))Plain(d);
                Materialize(rel,kv.Value,p);
            }
        }
        Check(Directory.GetFiles(Stage,"*",SearchOption.AllDirectories).Length==files.Count,"В тестовой папке есть лишние файлы.");
    }
    static string Make(string name) {string path=Path.Combine(Runtime,name);Mkdir(path);return path;}
    static Process Open() {
        string home=Make("home"), data=Make("profile"),fixtures=Make("examples");
        string args="--sample \""+fixtures+"\" --day --root \""+data+"\" --size 1160,650";
        var s=new ProcessStartInfo(Client,args){
            WorkingDirectory=Stage,UseShellExecute=false,CreateNoWindow=true
        };
        s.EnvironmentVariables.Clear();
        foreach(var k in allowed) {
            string v=Environment.GetEnvironmentVariable(k);
            if(!String.IsNullOrEmpty(v)) s.EnvironmentVariables[k]=v;
        }
        s.EnvironmentVariables["PATH"]=Environment.SystemDirectory+";"+Environment.GetEnvironmentVariable("SYSTEMROOT");
        s.EnvironmentVariables["USERPROFILE"]=home;
        s.EnvironmentVariables["HOMEDRIVE"]=Path.GetPathRoot(home).TrimEnd('\\');
        s.EnvironmentVariables["HOMEPATH"]=home.Substring(2);
        s.EnvironmentVariables["APPDATA"]=Make(@"home\AppData\Roaming");
        s.EnvironmentVariables["LOCALAPPDATA"]=Make(@"home\AppData\Local");
        s.EnvironmentVariables["TEMP"]=s.EnvironmentVariables["TMP"]=Make(@"home\Temp");
        s.EnvironmentVariables["TG_OFFLINE_SEED_CHATS"]="100";
        return Process.Start(s);
    }
    static IntPtr ActiveWindow() {
        viewer.Refresh();
        var w=viewer.MainWindowHandle;
        uint owner;
        return w!=IntPtr.Zero && IsWindowVisible(w) && !IsIconic(w) && GetWindowThreadProcessId(w,out owner)!=0 &&
            owner==viewer.Id ? w : IntPtr.Zero;
    }
    static string Read() {return (Console.ReadLine()??"").Trim().ToUpperInvariant();}
    static void SaveReport(string file,Report r,int fps,long cpu,long seconds,int code) {
        string json=String.Format(System.Globalization.CultureInfo.InvariantCulture,
            "{{\"format\":2,\"version\":\"1ab8929f\",\"variant\":\"{0}\",\"targetFps\":{1},\"width\":{2},\"height\":{3},\"encoderSamples\":{4},\"received\":{5},\"replaced\":{6},\"held\":{7},\"limited\":{8},\"lastSampleMs\":{9},\"stopReason\":{10},\"callerCpuMs\":{11},\"callerElapsedMs\":{12},\"result\":{13}}}",
            variant,fps,r.width,r.height,r.samples,r.captured,r.replaced,r.idle,r.skipped,r.elapsed,r.reason,cpu,seconds,code);
        using(var f=new FileStream(Path.ChangeExtension(file,"json"),FileMode.CreateNew,FileAccess.Write,FileShare.None))
        using(var t=new StreamWriter(f,new UTF8Encoding(false))) t.WriteLine(json);
    }
    static void Record(IntPtr w,int fps) {
        Check(ActiveWindow()==w && w!=IntPtr.Zero,"Окно тестовой версии скрыто.");
        Check(new DriveInfo(Path.GetPathRoot(Root)).AvailableFreeSpace>196L*1048576,"Недостаточно места для видео.");
        var loaded=LoadLibraryEx(Capture,IntPtr.Zero,0x800);
        Check(loaded!=IntPtr.Zero,"Запись окна недоступна на этой версии Windows.");
        var fn=GetProcAddress(loaded,"CaptureFixture");
        Check(fn!=IntPtr.Zero,"Нет функции записи.");
        var take=(CaptureMethod)Marshal.GetDelegateForFunctionPointer(fn,typeof(CaptureMethod));
        string stamp=DateTime.UtcNow.ToString("yyyyMMddHHmmssfff",System.Globalization.CultureInfo.InvariantCulture);
        string file=Path.Combine(Root,"Telegram-demo-"+variant+"-"+stamp+".mp4");
        string part=file+".part";
        Check(!File.Exists(file) && !File.Exists(part),"Попробуй ещё раз через секунду.");
        Console.WriteLine("Через 2 секунды начнётся запись окна Telegram "+variant+" на 24 с. Не меняй размер и не закрывай окно.");
        Console.WriteLine("Готовый ролик появится после проверки. Дождись строки «Сохранено» или «Восстановлено».");
        SetForegroundWindow(w);
        Thread.Sleep(2100);
        Check(!cancel && GetForegroundWindow()==w && ActiveWindow()==w,"Не удалось вернуть фокус тестовому окну. Вернись в него и повтори запуск.");
        var r=new Report();
        using(var self=Process.GetCurrentProcess()) {
            var cpu=self.TotalProcessorTime;
            var t=Stopwatch.StartNew();
            int code=take(w,(uint)viewer.Id,fps,variant=="A"?0:1,UInt64.Parse(stamp,System.Globalization.CultureInfo.InvariantCulture),ref r);
            var real=t.ElapsedMilliseconds;
            var busy=(long)(self.TotalProcessorTime-cpu).TotalMilliseconds;
            Console.WriteLine("Запись остановлена. Код {0:X8}.",code);
            string done=null;
            if(File.Exists(part)) {
                if(code==0 && r.samples>=10 && new FileInfo(part).Length>4096)done=ClipParts.Complete(part);
                if(done==null)done=ClipParts.Recover(part);
            }
            try {SaveReport(done??file,r,fps,busy,real,code);} catch(IOException) {
                Console.WriteLine("Не удалось сохранить отдельные параметры записи.");
            }
            if(done!=null) {
                if(done==file) {
                    Console.WriteLine("Сохранено в папке демо — {0}",Path.GetFileName(done));
                    Console.WriteLine("Запись {0:F1} с, {1}×{2}, на кодирование передано {3} кадров.",r.elapsed/1000.0,r.width,r.height,r.samples);
                    if(r.reason!=0 || r.elapsed<22500)Console.WriteLine("Ролик короче ожидаемого. Проверь его перед отправкой.");
                    if(r.replaced>r.samples/10)Console.WriteLine("Часть кадров не дошла до кодировщика. Повтори при 30 кадрах/с.");
                } else Console.WriteLine("Восстановлено начало записи — {0}. Конец мог не сохраниться.",Path.GetFileName(done));
                return;
            }
        }
        throw new InvalidOperationException("Запись не завершена. Полных частей видео пока нет. Если появился файл .part, оставь его рядом с Demo2.exe.");
    }
    static int Run() {
        Plain(Root);
        ClipParts.Older(Root);
        Console.WriteLine("Telegram   /   Демо 2   /   Windows x64   /   1ab8929f");
        Console.WriteLine("Отдельное демо с вымышленными чатами. Не вводи телефон, пароли или коды.");
        Console.WriteLine("Закрой тестовый клиент, в том числе в трее. Другие программы не затрагиваются.");
        Console.WriteLine("A — исходная версия, B — исправление. Введи A или B и нажми Enter.");
        string input=Read();
        if(input=="А")input="A";if(input=="В")input="B";
        if(input!="A" && input!="B")return 2;
        variant=input;
        Console.Title="Telegram  /  Демо "+variant;
        Console.WriteLine("Проверяю файлы и создаю отдельный профиль. Не закрывай это окно.");
        Prepare();
        viewer=Open();
        Check(viewer!=null,"Не удалось открыть демо.");
        var timer=Stopwatch.StartNew();
        IntPtr w=IntPtr.Zero;
        while(timer.ElapsedMilliseconds<60000 && !viewer.HasExited && !cancel) {
            w=ActiveWindow();if(w!=IntPtr.Zero)break;
            Thread.Sleep(200);
        }
        Check(w!=IntPtr.Zero && !viewer.HasExited,"Окно не появилось. Проверь, что основной клиент закрыт.");
        Console.WriteLine("Перед записью убедись, что видишь Lab Channel, Lab Group и вымышленные чаты.");
        Console.WriteLine("Если их нет, просто нажми Enter и ничего не вводи в сам Telegram.");
        Console.WriteLine("Нужный размер окна задай до записи. Снимется только это окно, без звука.");
        Console.WriteLine("После проверки вернись сюда через Alt+Tab. Введи 30 или 60 и нажми Enter для записи.");
        Console.WriteLine("Чтобы пропустить запись, нажми только Enter.");
        string action=Read();
        if(!viewer.HasExited && !cancel && (action=="30" || action=="60"))
            Record(w,action=="30"?30:60);
        return 0;
    }
    static void ClearFixture(string dir) {
        if(!Directory.Exists(dir))return;
        Plain(dir);
        foreach(string p in Directory.EnumerateFileSystemEntries(dir)) {
            Plain(p);
            if(Directory.Exists(p))ClearFixture(p);
            else File.Delete(p);
        }
        Directory.Delete(dir);
    }
    static void Cleanup() {
        if(viewer!=null){
            try {
                if(!viewer.HasExited) {
                    try { viewer.CloseMainWindow(); }catch{}
                    if(!viewer.WaitForExit(2200)) {
                        // This process was launched by this run, using the temporary sample profile.
                        if(String.Equals(viewer.MainModule.FileName,Client,StringComparison.OrdinalIgnoreCase)) {
                            viewer.Kill();viewer.WaitForExit(5000);
                        }
                    }
                }
            }catch{}
        }
        foreach(var f in locks)f.Dispose();
        if(!owned || !Directory.Exists(Runtime))return;
        try {
            Plain(Runtime);
            foreach(string path in created) {
                if(!File.Exists(path)) continue;
                for(string top=Path.GetDirectoryName(path);top!=Runtime;top=Path.GetDirectoryName(top))Plain(top);
                Plain(path);File.Delete(path);
            }
            foreach(string n in new[]{"profile","home","examples"}) {
                string d=Path.Combine(Runtime,n);
                if(dirs.Contains(d)) {
                    for(int i=0;i<6 && Directory.Exists(d);i++) {
                        try {ClearFixture(d);}
                        catch(IOException){Thread.Sleep(250);}
                    }
                }
            }
            foreach(string path in dirs.OrderByDescending(x=>x.Length)) {
                if(Directory.Exists(path) && !Directory.EnumerateFileSystemEntries(path).Any())Directory.Delete(path);
            }
        } catch { }
    }
    [MTAThread]
    public static int Main(string[] args) {
        int code=1;
        if(args.Length!=0 || !Environment.Is64BitProcess || !SetDefaultDllDirectories(0x800))return 1;
        try {SetProcessDpiAwarenessContext(new IntPtr(-4));}catch{}
        Console.OutputEncoding=new UTF8Encoding(false);
        Console.CancelKeyPress+=delegate(object sender,ConsoleCancelEventArgs e){cancel=true;e.Cancel=true;};
        try {code=Run();}
        catch(InvalidOperationException e){Console.WriteLine(e.Message);}
        catch(Exception e){Console.WriteLine("Тест остановлен. Код {0:X8}. Проверь расположение папки демо и свободное место.",e.HResult);}
        finally {
            if(viewer!=null && !viewer.HasExited){
                Console.WriteLine("Нажми Enter, чтобы закрыть только это тестовое окно и закончить демонстрацию.");
                Console.ReadLine();
            }
            Cleanup();
            if(owned && Directory.Exists(Runtime)) Console.WriteLine("Временная папка ещё занята. Для следующего дубля можно распаковать демо в соседнюю папку.");
        }
        if(code!=0 && !Console.IsInputRedirected){Console.WriteLine("Нажми Enter для выхода.");Console.ReadLine();}
        return code;
    }
}