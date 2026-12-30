"""Verify the frozen Windows package and test the same ZIP that is handed to QA."""
from pathlib import Path, PureWindowsPath
import hashlib, json, os, shutil, struct, subprocess as sp, sys, tempfile, zipfile

SOURCE = "1ab8929f2a201db4b37409d8fddf9116258a576a"
LOOM = "1be4d1119016d35a259ba3063980c4d4f13bc825"
CORE = "4deeba4cc81a86e8358f359b431b8cfd9bd17845"
BUILD = "52754095530"
NAME = "Telegram-windows-x86_64"
OUT = "Telegram-Loom-1ab8929f-win64"

def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def validate_inputs(src):
    meta = (src / "Build.txt").read_text(encoding="utf-8-sig").splitlines()
    assert meta == ["Client "+SOURCE, "Loom "+LOOM, "Telegram-iOS (public loom-macos-pin) "+CORE,
                    "Windows x64, Swift 6.4.4, Release, unsigned, unofficial test build", "Workflow "+BUILD], meta
    records = (src / "SHA256SUMS").read_text(encoding="ascii").strip().splitlines()
    names = [NAME+".zip", NAME+"-setup.exe"]
    assert records == [digest(src / name)+"  "+name for name in names]
    return records

def catalog(package):
    with zipfile.ZipFile(package) as archive:
        names = [e.filename for e in archive.infolist()]
        assert names and len(names) == len(set(n.casefold() for n in names))
        assert not any(e.flag_bits & 1 or ((e.external_attr >> 16) & 0o170000)==0o120000 for e in archive.infolist())
        assert sum(e.file_size for e in archive.infolist()) < 4 * (1<<30)
        for n in names:
            assert n.startswith(NAME + "/") and not ("\\" in n or ":" in n or "//" in n)
            assert all(p not in ("..", ".") and p.rstrip(". ") == p for p in n.rstrip("/").split("/"))
            assert not PureWindowsPath(n).is_absolute()
        assert {NAME+"/Telegram.exe", NAME+"/Info.plist"}.issubset(names)
        with archive.open(NAME+"/Telegram.exe") as f:
            head = f.read(2048)
            offset, = struct.unpack_from("<I",head,60)
            assert head[:2] == b"MZ" and head[offset:offset+6] == b"PE\0\0\x64\x86"
        paths = {}
        for e in archive.infolist():
            if not e.is_dir():
                with archive.open(e) as f:
                    paths[e.filename[len(NAME)+1:]] = hashlib.file_digest(f,"sha256").hexdigest()
        return paths

def readme():
    return ("\r\n".join([
        "Telegram на Loom  ·  Windows x64  ·  30 декабря 2026",
        "13.5.0 (283875)  ·  1ab8929f  ·  Release  ·  без цифровой подписи",
        "",
        "Первый запуск",
        "1. Распакуй весь ZIP в отдельную папку, например C:\\LoomTest. Установка не нужна.",
        "2. Открой Start.exe. Используй его и для следующих запусков.",
        "3. Если на этом ПК уже есть ключи тестового приложения, выбери сохранённые данные.",
        "   Иначе возьми API ID и API hash своего приложения из my.telegram.org → API development tools.",
        "   Без ключей можно открыть «Сочетания клавиш без входа». Это отдельный тестовый профиль.",
        "4. В самом клиенте отсканируй QR через Telegram на телефоне → Настройки → Устройства → Подключить устройство.",
        "",
        "Ключи приложения и вход в аккаунт",
        "Если вы тестируете на одном компьютере, откройте программу каждый под своим пользователем Windows.",
        "Start.exe не просит код, номер телефона и облачный пароль. Не отправляй никому ключи, коды и QR.",
        "Если выбрать сохранение ключей, Windows защитит их для твоего пользователя на этом компьютере.",
        "Если ошибся в ключах, введи их вручную. Чтобы сохранить исправленные, закрой клиент и переименуй",
        "только %LOCALAPPDATA%\\TelegramLoomTest\\app.dat в app-old.dat. Не отправляй этот файл другим.",
        "Профиль для входа — %LOCALAPPDATA%\\TelegramLoomTest\\1ab8929f. Для проверки сочетаний клавиш используется другая папка.",
        "У каждого свой вход. Сообщения отправляются по-настоящему. Удаление папки программы не завершает сеанс.",
        "Чтобы выйти, закрой клиент и заверши эту сессию в разделе «Устройства» на телефоне.",
        "Прямой запуск вложенного Telegram.exe, автозапуск и системные ссылки могут открыть другой профиль.",
        "Windows может добавить пункт «Отправить» и изменить обработчик ссылок tg:. Для изоляции подойдёт отдельный пользователь Windows.",
        "Не выбирай стирание всех данных, если есть другие профили Loom. Данные встроенного браузера могут быть общими.",
        "",
        "Что попробовать за пять минут",
        "В «Избранном» отправь фото с подписью и короткое видео. Проверь их на телефоне.",
        "Поставь видео на паузу, перемотай и подвигай мышью. Проверь кадр, звук и кнопки.",
        "В длинном списке нажми End. Посмотри, какой чат подсвечен, и нажми Enter. Открылся именно он?",
        "Повтори с Home и Page Down. При масштабе 125 % проверь, виден ли весь заголовок над нижней панелью.",
        "Полностью закрой приложение, запусти снова и проверь, что вход и переписка сохранились.",
        "",
        "Если что-то пошло не так, повтори те же шаги ещё раз и сравни с привычным клиентом.",
        "Для отчёта укажи 1ab8929f, версию Windows, масштаб, шаги, что ожидал, что увидел и как часто это повторяется.",
        "Скрой личные данные и переписку на скриншотах. Не передавай файлы профиля.",
        "",
        "Это неофициальная сборка для личной проверки. Все исходные файлы клиента сохранены без изменений.",
        "Исходники  https://github.com/TelegramMessenger/telegram-macos/commit/"+SOURCE,
        "Loom       "+LOOM,
        "Telegram-iOS (публичная версия)  "+CORE,
        "Сборка  https://github.com/markovvii/telegram-macos/actions/runs/"+BUILD,
        "Запуск  https://github.com/markovvii/telegram-macos/actions/runs/"+os.environ["GITHUB_RUN_ID"],
        ""])).encode("utf-8-sig")

def stage(original, dest, files, temporary):
    from Compile import compile_starter
    starter=temporary/"Start.exe"
    compile_starter(starter,files)
    # Copy compressed records, including the unmodified executable and runtime.
    shutil.copyfile(original,dest)
    with zipfile.ZipFile(dest,"a",compression=zipfile.ZIP_DEFLATED) as out:
        out.write(starter,"Start.exe")
        out.writestr("README-RU.txt",readme())
    with zipfile.ZipFile(dest) as out:
        assert len(out.namelist()) == len(set(n.casefold() for n in out.namelist()))
        assert out.read("Start.exe")==starter.read_bytes()
        assert out.read("README-RU.txt")==readme()
        assert {k[len(NAME)+1:] for k in out.namelist() if k.startswith(NAME+"/") and not k.endswith("/")}==set(files)
        assert not {k for k in out.namelist() if not k.startswith(NAME+"/")} - {"Start.exe","README-RU.txt"}
        extract=temporary/"Тест программы & game!"
        out.extractall(extract)
    app=extract/NAME
    assert all(digest(app/f)==expected for f,expected in files.items())
    exe=extract/"Start.exe"
    sp.run([str(exe),"--verify"], check=True, timeout=100)
    return app,digest(exe)

def launches(app, temporary, check):
    import package
    system=package.system_folder()
    env=dict(os.environ,PATH=os.pathsep.join(map(str,[system,system.parent])))
    # Never use a signed-in profile. The screenshot and profile stay on the disposable runner.
    root=temporary/"Пустой тестовый профиль"
    assert not root.exists()
    directory=temporary/"Other working directory"
    directory.mkdir()
    client=app/"Telegram.exe"
    rec={}
    marker=root/"telegram.folder"
    for label,mode in [("signin",["--production"]),("second",["--production"]),("shortcuts",["--open","settings.shortcuts"])]:
        shot=temporary/(label+".png")
        storage=root if label!="shortcuts" else temporary/"No login"
        tree=temporary/"keys.json"
        extra=["--tree",str(tree)] if label=="shortcuts" else []
        p=sp.run([str(client),*mode,"--root",str(storage),"--wait","10","--shot",str(shot),*extra], env=env, cwd=directory, capture_output=True, timeout=200)
        assert p.returncode==0 and shot.is_file(), (label,p.returncode,shot.exists())
        w,h,colours=package.picture(shot.read_bytes())
        if label=="shortcuts":
            shutil.copyfile(shot, check/"keys.png")
            nodes=json.loads(tree.read_text(encoding="utf-8-sig"))
            assert isinstance(nodes,list)
            words={item.get("text") for item in nodes if item.get("text")}
            ids={item.get("id") for item in nodes if item.get("id")}
            evidence={"nodes":len(nodes),"labels":len(words),"knownActions":sorted(ids & {"chat_open_info","reply_to_message","edit_message","toggle_camera"})}
            (check/"keys.json").write_text(json.dumps(evidence),encoding="ascii")
            print("Shortcuts page",evidence,flush=True)
            assert len(words)>5 and len(nodes)>12
        assert len(colours)>=16 and colours.most_common(1)[0][1] <= .99*w*h
        assert (storage/"telegram.folder").is_file()
        if label=="signin":
            stamp=marker.stat().st_ino
            (root/"qa-marker.bin").write_bytes(b"untouched")
        assert marker.stat().st_ino == stamp and (root/"qa-marker.bin").read_bytes()==b"untouched"
        if label != "shortcuts":
            assert (storage/"accounts-metadata").exists(), (label,"account store not opened")
        rec[label]={"width":w,"height":h,"colours":len(colours),"marker":True,"window_data":(storage/"window.json").exists(),
                    "account_store":(storage/"accounts-metadata").exists()}
        print(label,rec[label], flush=True)
    sp.run([str(app.parent/"Start.exe"),"--verify"], check=True, timeout=100)
    return rec

def main():
    assert sys.platform=="win32" and os.environ.get("GITHUB_ACTIONS")=="true"
    assert os.environ["GITHUB_REPOSITORY"]=="markovvii/telegram-macos" and os.environ["RUNNER_OS"]=="Windows"
    source=Path(sys.argv[1]).resolve()
    release=Path(sys.argv[2]).resolve()
    check=Path(sys.argv[3]).resolve()
    release.mkdir()
    check.mkdir()
    sys.path.insert(0,str(Path("source/tools/package-app").resolve()))
    receipt=validate_inputs(source)
    raw=source/(NAME+".zip")
    files=catalog(raw)
    print("Validated both original archives, x64 executable and",len(files),"payload files")
    with tempfile.TemporaryDirectory(dir=os.environ["RUNNER_TEMP"],prefix="Win QA ") as place:
        temporary=Path(place)
        candidate=temporary/(OUT+".zip")
        app,starter=stage(raw,candidate,files,temporary)
        summary=launches(app,temporary,check)
        data={"workflow":os.environ["GITHUB_RUN_ID"],"original":receipt,"start":starter,"exe":files["Telegram.exe"],"total":len(files),
              "package":digest(candidate),"bytes":candidate.stat().st_size,"launches":summary}
        (check/"verified.json").write_text(json.dumps(data,indent=2)+"\n",encoding="utf-8")
        (check/"files.json").write_text(json.dumps(files,sort_keys=True,indent=2)+"\n",encoding="utf-8")
        (release/"SHA256SUMS").write_text(data["package"]+"  "+candidate.name+"\n",encoding="ascii")
        shutil.move(candidate,release/candidate.name)
        print("Checked all files before and after copying. Final ZIP",data["package"],data["bytes"])
if __name__=="__main__":
    main()
