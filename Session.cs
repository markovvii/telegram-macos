// UI and observation run in the launcher. Only the verified child is observed.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Runtime.InteropServices;
using System.Threading;
using System.Drawing;
using System.Windows.Forms;
using System.Reflection;

internal static partial class FrameCheck {
    const string BuildLabel="1ab8929f · B · QA 6";
    const string ClientHash="STUDYCLIENTHASH";
    const string RendererHash="STUDYGPUHASH";
    const string Delivery="STUDYTAG";
    static Session current;
    internal static string LastReport;
    internal static void Init() {
        try { SetDefaultDllDirectories(0x800); } catch {}
        try { SetProcessDpiAwarenessContext(new IntPtr(-4)); } catch {}
    }
    internal static void Launch(ProcessStartInfo plan, string root, bool trial, bool ui) {
        if(current!=null) throw new InvalidOperationException();
        Session study=new Session();
        try {study.Begin(plan,root,trial,ui);current=study;}
        catch {study.Cancel();throw;}
    }
    internal static int Observe() {
        if(current==null) return 0;
        try { LastReport=current.Listen();return File.Exists(LastReport)?0:4; }
        catch {
            if(current.interactive) try {MessageBox.Show("Запись прервалась. Уже сохранённые части остались в папке Sessions. При следующем запуске попробуем собрать их в архив.", "Telegram · Диагностика");} catch {}
            return 3;
        }
        finally {current.Cancel(); current=null;}
    }
    internal static void ShowFolder(string path) {
        try {
            var viewer=Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows),"explorer.exe");
            var arg=File.Exists(path)?"/select,\""+path+"\"":"\""+path+"\"";
            using(var explorer=Process.Start(new ProcessStartInfo(viewer,arg) {UseShellExecute=false})) {}
        } catch {}
    }

    sealed class Session {
        internal bool interactive;
        string runId;
        Mutex guard;
        Process child;
        Archive archive;
        CrashNote crash;
        Stages stages;
        Presents dx;
        WindowFacts facts;
        Counters loads;
        StateSamples observations;
        bool trial, tracing, prepared, held, warned, closed, served;
        NotifyIcon tray;
        long stamp;
        object machine;
        Thread machineReader;
        int errors, recovered;
        long nextWrite=3500;
        string approved;
        int? endCode;
        bool userStop;
        internal void Begin(ProcessStartInfo plan,string root,bool test,bool show) {
            interactive=show; trial=test;
            if(guard==null) {
                guard=new Mutex(false,@"Local\LoomTrial-SessionV6");
                try { held=guard.WaitOne(0); } catch(AbandonedMutexException) {held=true;}
                if(!held) throw new InvalidOperationException();
            }
            // Verifying the payload is outside the measurement interval.
            approved=Hash(Assembly.GetExecutingAssembly().Location);
            runId=Guid.NewGuid().ToString("N");
            var begin=DateTime.UtcNow;
            stamp=Stopwatch.GetTimestamp();
            archive=new Archive(root,runId,stamp,begin);
            archive.Configure(plan);
            crash=new CrashNote(archive.Native,runId,stamp);
            prepared=crash.Prepare();
            stages=new Stages(runId,stamp);
            archive.StartFiles(new {
                format=6,build=BuildLabel,source="1ab8929f2a201db4b37409d8fddf9116258a576a",
                loom="1be4d1119016d35a259ba3063980c4d4f13bc825",rendererSource="c6f931bb883ef322298628c2870fe50f75e1fe10",
                engine="4deeba4cc81a86e8358f359b431b8cfd9bd17845",release=Delivery,
                sha256=new {client=ClientHash,gpu=RendererHash,observer=approved},
                timeBaseMs=archive.Wall,qpcFrequency=Stopwatch.Frequency,
                testMode=trial,pulseMs=200,hardwareMs=1000,chunkMs=5000,privateDumpChannel=prepared,
                diskFloorMiB=DiskFloor,CLR=Environment.Version.ToString(),cpuCount=Environment.ProcessorCount,
                platformBits=IntPtr.Size*8
            },Format());
            child=Process.Start(plan);
            if(child==null) throw new InvalidOperationException();
            stages.Start(child.Id);
            if(prepared) try {crash.Watch(child);} catch {errors++;}
            dx=new Presents(child.Id,stamp);
            try {tracing=dx.Start();} catch {errors++;}
            if(!tracing) try {dx.Dispose();} catch {errors++;}
            observations=new StateSamples(child,archive,crash,stages);
        }
        void Pop(string title,string text,ToolTipIcon icon) {
            if(tray==null) return;
            try {tray.ShowBalloonTip(4500,title,text,icon);} catch {}
        }
        void AddTray() {
            if(!interactive) return;
            try {
                tray=new NotifyIcon{Icon=SystemIcons.Information,Text="Telegram · Диагностика включена",Visible=true};
                var menu=new ContextMenu();
                menu.MenuItems.Add("Открыть папку отчётов",delegate {ShowFolder(archive.Reports);});
                menu.MenuItems.Add("Снять диагностический дамп Telegram",delegate {
                    if(crash.Snapshot()) {
                        observations.Mark(Ms(stamp));
                        Pop("Запрошен дамп Telegram","Снимок останется в PrivateDumps. Результат будет указан в отчёте.",ToolTipIcon.Info);
                    } else Pop("Дамп сейчас недоступен","Между снимками нужно 15 секунд. Есть ограничение на объём и число файлов.",ToolTipIcon.Warning);
                });
                menu.MenuItems.Add("Остановить запись, оставить Telegram",delegate {userStop=true;});
                tray.ContextMenu=menu;
                tray.DoubleClick+=delegate {ShowFolder(archive.Reports);};
            } catch {errors++;}
        }
        void EndTray() {
            if(tray==null) return;
            try {tray.Visible=false;tray.Dispose();} catch {}
            tray=null;
        }
        void Pulse(long age) {
            bool old=archive.Paused;
            archive.Check(age);
            if(tray!=null && (!served || old!=archive.Paused || warned!=archive.Paused)) {
                if(archive.Paused) {
                    tray.Text="Telegram · Запись приостановлена";
                    Pop("Мало места или ошибка записи","Освободи место на диске. Запись возобновится автоматически.",ToolTipIcon.Warning);
                } else {
                    tray.Text="Telegram · Диагностика включена";
                    if(warned) Pop("Запись продолжена","Пропуск будет указан в отчёте.",ToolTipIcon.Info);
                    else Pop("Telegram · Диагностика",tracing?"Идёт запись. Ctrl+Shift+9 отмечает проблему. Отчёт появится после выхода через трей.":"Запись идёт. Недоступен системный счётчик DXGI. Встроенный замер отдельный.",ToolTipIcon.Info);
                }
                served=true;
            }
            warned=archive.Paused;
        }
        void Install() {
            facts=new WindowFacts(child,stamp);
            loads=new Counters(child.Id);
            AddTray();
            Pulse(Ms(stamp));
            machineReader=new Thread(delegate() {
                try {machine=Specs(Dpi(Largest(child.Id)));} catch {}
            });
            machineReader.IsBackground=true;
            machineReader.Start();
        }
        void Run() {
            long pulseAt=0;
            int lastMarks=0;
            bool missing=false;
            while(!userStop && !child.HasExited) {
                long t=Ms(stamp);
                try {
                    facts.Pump();
                    if(facts.Count>lastMarks) {
                        observations.Mark(t);
                        lastMarks=facts.Count;
                        Pop("Отметка "+(observations.marks+lastMarks).ToString(),"Время сохранено в отчёте.",ToolTipIcon.Info);
                    }
                    if(t>=pulseAt) {
                        Pulse(t);
                        pulseAt=t+1000;
                        if(t>25000 && !archive.Paused && !missing && t-archive.LatestCore>24000) {
                            Pop("Нет ответа от внутреннего сборщика","Внешний замер продолжается. Проверь, что Telegram действительно запущен.",ToolTipIcon.Warning);
                            missing=true;
                        } else if(archive.LatestCore>0 && t-archive.LatestCore<10000) missing=false;
                    }
                    observations.Tick(t,loads,facts);
                    if(t>=nextWrite) {
                        observations.Write(Ms(stamp),facts,dx,false);
                        nextWrite=Ms(stamp)+5000;
                        lastMarks=0;
                    }
                } catch {
                    if(child.HasExited) break;
                    errors++;
                    if(errors>80) throw;
                    Thread.Sleep(150);
                }
                long wait=observations.nextTick-Ms(stamp);
                if(wait>0) child.WaitForExit((int)Math.Min(68,wait));
            }
        }
        internal string Listen() {
            Install();
            Run();
            long duration=Ms(stamp);
            if(child.HasExited) endCode=child.ExitCode;
            archive.StopCore();
            if(!child.HasExited && userStop) Thread.Sleep(350);
            try {dx.Dispose();} catch {errors++;}
            try {crash.Dispose();} catch {errors++;}
            facts.Pump();
            observations.DisplayHistory(duration);
            observations.Write(duration,facts,dx,true);
            var windows=facts.Data(child,child.HasExited,duration);
            facts.Dispose();
            if(machineReader!=null && !machineReader.Join(1800)) errors++;
            int waiting=archive.FlushTail(duration);
            try {recovered=archive.RecoverOlder();} catch {errors++;}
            bool partial=archive.Paused || archive.LostPackets>0 || archive.CoreSkips>0 || archive.Rejected>0 || !archive.Continuous(duration) ||
                dx.Incomplete || stages.Loss || waiting!=0 || errors>0 || crash.Errors>0 || userStop;
            var caption=Summary(archive,observations,duration,endCode,tracing,dx.Loss,partial,trial,waiting,errors,crash.NoticeReady,crash.Count,crash.Errors,stages);
            var finish=new {elapsedMs=duration,exitCode=endCode,partial,userStop,archive=archive.Final(duration),system=machine,stats=observations.Final(),
                native=stages.Final(),trace=dx.Result(),tracing,windows,dumps=crash.Final(),waiting,observerErrors=errors,otherSessionsRecovered=recovered};
            string result=archive.Finish(finish,caption);
            EndTray();
            if(interactive) try {
                if(!File.Exists(result)) MessageBox.Show("Файлы записи на месте. Для архива нужно больше свободного места. После следующего запуска проверим запись снова.","Telegram · Диагностика");
                else if(endCode==0 && observations.firstVisible<0 && duration<9000) MessageBox.Show("Новое окно не появилось. Если Telegram уже работал, закрой его полностью через трей, затем снова запусти диагностику.","Telegram · Диагностика");
                else if(userStop || !endCode.HasValue || endCode.Value!=0 || archive.Frequencies[240]==0 || archive.LostPackets>0)
                    MessageBox.Show("Отчёт собран. Открой Summary.txt в архиве, чтобы увидеть полноту записи. Личные дампы остаются отдельно.","Telegram · Диагностика");
                ShowFolder(result);
            } catch {}
            return result;
        }
        internal void Cancel() {
            if(closed)return;closed=true;
            if(archive!=null) archive.StopCore();
            EndTray();
            foreach(var x in new IDisposable[]{dx,facts,loads,crash,stages,child}) if(x!=null) try{x.Dispose();}catch {}
            if(guard!=null) {if(held)guard.ReleaseMutex();guard.Dispose();}
        }
    }
}