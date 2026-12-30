from pathlib import Path
import tempfile,os,subprocess as sp,sys
from Compile import compile_exe
def replace1(body,x,y):
    assert body.count(x)==1,x
    return body.replace(x,y)

def code():
    s=Path("Start.cs").read_text("utf-8")
    # Keep the existing verifier, separate account directories and DPAPI path.
    s=replace1(s,'static void Verify() {',r'''static bool interactive=true;
    // The small update arrives next to the stock folder. A full ZIP already
    // has all files. Existing files are verified, never overwritten.
    static void Complete(Dictionary<string,string> table) {
        string peer=Path.Combine(Path.GetFullPath(Path.Combine(Base,"..")),Path.GetFileName(App));
        Regular(Base); Regular(App);
        long need=0;
        foreach(var entry in table) {
            var name=entry.Key;
            if(File.Exists(Path.Combine(App,name))) continue;
            Check(name!="Telegram.exe" && name!="loom_gpui.dll");
            Regular(peer);
            var original=Path.Combine(peer,name);
            Regular(original);
            need=checked(need+new FileInfo(original).Length+4096);
        }
        if(need>0) Check(FrameCheck.RoomFor(App,need));
        long untilCheck=0;
        foreach(var entry in table) {
            var name=entry.Key;
            var target=Path.Combine(App,name);
            if(File.Exists(target)) continue;
            Check(name!="Telegram.exe" && name!="loom_gpui.dll");
            Regular(peer);
            string original=Path.Combine(peer,name);
            string dir=Path.GetDirectoryName(name), a=peer,b=App;
            if(!String.IsNullOrEmpty(dir)) foreach(string part in dir.Split('\\')) {
                a=Path.Combine(a,part);b=Path.Combine(b,part);
                Regular(a);
                Directory.CreateDirectory(b);Regular(b);
            }
            Regular(original);
            long amount=checked(new FileInfo(original).Length+4096);
            if(untilCheck<=amount) {
                Check(FrameCheck.RoomFor(App,Math.Max(need,amount)));
                untilCheck=8*1048576;
            }
            untilCheck-=amount;
            need-=amount;
            string scratch=target+"."+Guid.NewGuid().ToString("N")+".work";
            bool made=false;
            try {
                using(var data=File.OpenRead(original))
                using(var sha=SHA256.Create()) {
                    Check(BitConverter.ToString(sha.ComputeHash(data)).Replace("-","").ToLowerInvariant()==entry.Value);
                    data.Position=0;
                    using(var output=new FileStream(scratch,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                        made=true;
                        data.CopyTo(output);
                    }
                }
                File.Move(scratch,target);
            } finally { if(made && File.Exists(scratch)) File.Delete(scratch); }
        }
    }

    static void Verify() {''')
    s=replace1(s,'using (var sha = SHA256.Create()) {','Complete(table);\n        using (var sha = SHA256.Create()) {')
    a=s.index("            using (var child = Process.Start(p)) {")
    b=s.index("        } finally {",a)
    s=s[:a]+'            FrameCheck.Launch(p,Root,trial,interactive);\n'+s[b:]
    s=replace1(s,'"Loom  ·  Windows x64  ·  "', '"Telegram · Диагностика · "')
    s=replace1(s,'const int width = 446;', 'const int width = 456;')
    s=replace1(s,'msg("Неофициальная тестовая сборка Telegram. Профиль хранится отдельно. Сообщения отправляются по-настоящему.");','''msg("Неофициальный Telegram с исправлением графики B. Сообщения отправляются по-настоящему.");
            msg("При запуске до выхода через трей ведётся локальная запись работы клиента. При сбое сохраняется отдельный минидамп. В нём могут остаться личные данные. Ничего не отправляется автоматически.");''')
    s=replace1(s,'Проверь данные приложения и распакуй исходную папку целиком. Если это старые ключи, их может открыть только тот же пользователь Windows.', 'Полностью закрой тестовый Telegram через трей. Проверь распаковку, ключи приложения и место на диске пользователя. Нужен запас от 2,1 ГиБ.')
    s=replace1(s,'Свойства приложения можно найти на my.telegram.org в API development tools. Номер телефона, код и пароль от Telegram здесь не нужны.', 'Ключи приложения с my.telegram.org нужны только при первом запуске. Телефон и пароль здесь не вводи.')
    s=replace1(s,'button("Открыть Telegram",','button("Запустить с диагностикой",')
    s=replace1(s,'bool verify = args.Length == 1', '''FrameCheck.Init();
            if(args.Length==1 && args[0]=="--signed-out") {
                interactive=false;
                Run(true,null,null);
                return FrameCheck.Observe();
            }
            bool verify = args.Length == 1''')
    s=replace1(s,"MainPanel(verify);\n            return 0;", "MainPanel(verify);\n            return FrameCheck.Observe();")
    return s

parts=["Stages.cs","Counters.cs","CrashNote.cs","PresentStream.cs","SessionFormat.cs","SessionSamples.cs","Storage.cs","WindowsNative.cs","WindowStream.cs"]
def compile_qa(file,table,tag,*,observer_source=None):
    with tempfile.TemporaryDirectory() as d:
        folder=Path(d)
        source=folder/"Study.cs"
        source.write_text(code(),encoding="utf-8")
        payload=folder/"Payload"
        payload.write_text("".join(v+"  "+k+"\n" for k,v in sorted(table.items())),encoding="utf-8")
        observer=folder/"StudyObserver.cs"
        body=Path("Session.cs").read_text("utf-8") if observer_source is None else observer_source
        for key,value in (("STUDYCLIENTHASH",table["Telegram.exe"]),("STUDYGPUHASH",table["loom_gpui.dll"]),("STUDYTAG",tag)):
            assert value and set(value)<=set("0123456789abcdef-")
            body=replace1(body,key,value)
        observer.write_text(body,encoding="utf-8")
        extra=["/r:System.Management.dll","/r:System.Web.Extensions.dll","/r:System.IO.Compression.dll","/r:System.IO.Compression.FileSystem.dll",
               "/resource:"+str(payload)+",Payload",str(observer),*parts]
        compile_exe(file,source,extra)
