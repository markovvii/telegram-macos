// Private QA bundle. The app ID and hash never belong in the download.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.Globalization;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Security.Cryptography;
using System.Text;
using System.Windows.Forms;

internal static class Start {
    const string Id = "TELEGRAM_API_ID", Hash = "TELEGRAM_API_HASH";
    const string Edition = "1ab8929f";
    static readonly string Base = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string App = Path.Combine(Base, "Telegram-windows-x86_64");
    static readonly string Client = Path.Combine(App, "Telegram.exe");
    static readonly string Local = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
    static readonly string Root = Path.Combine(Local, "TelegramLoomTest");
    static readonly string Saved = Path.Combine(Root, "app.dat");
    static readonly string Previous = Path.Combine(Local, "TelegramLoomVideo", "app.dat");

    static void Check(bool condition) {
        if (!condition) throw new InvalidDataException();
    }

    static void Regular(string path) {
        Check((File.GetAttributes(path) & FileAttributes.ReparsePoint) == 0);
    }

    static IEnumerable<string> Walk(string dir) {
        Regular(dir);
        foreach (var member in Directory.GetFileSystemEntries(dir)) {
            Regular(member);
            if (Directory.Exists(member)) {
                foreach (var file in Walk(member)) yield return file;
            } else yield return member;
        }
    }

    static void Verify() {
        var table = new Dictionary<string, string>(StringComparer.OrdinalIgnoreCase);
        using (var stream = Assembly.GetExecutingAssembly().GetManifestResourceStream("Payload"))
        using (var reader = new StreamReader(stream, Encoding.UTF8)) {
            string entry;
            while ((entry = reader.ReadLine()) != null)
                table.Add(entry.Substring(66).Replace('/', '\\'), entry.Substring(0,64));
        }
        Check(table.ContainsKey("Telegram.exe") && table.ContainsKey("Info.plist"));
        using (var sha = SHA256.Create()) {
            foreach (var file in Walk(App)) {
                string name = file.Substring(App.Length + 1);
                string expected;
                if (!table.TryGetValue(name, out expected)) {
                    // Ignore Windows folder view settings and metadata copied by macOS, never executable files.
                    string leaf = Path.GetFileName(name);
                    Check(leaf == ".DS_Store" || leaf == "desktop.ini" || leaf == "Thumbs.db");
                    continue;
                }
                using (var f = File.OpenRead(file))
                    Check(String.Equals(BitConverter.ToString(sha.ComputeHash(f)).Replace("-",""), expected, StringComparison.OrdinalIgnoreCase));
                table.Remove(name);
            }
        }
        Check(table.Count == 0);
    }

    internal static bool Valid(string id, string hash) {
        int n;
        return id != null && !String.IsNullOrEmpty(hash) && hash.Length == 32 && hash.All(Uri.IsHexDigit)
            && Int32.TryParse(id, NumberStyles.None, CultureInfo.InvariantCulture, out n) && n > 0 && n != 9;
    }

    static ProcessStartInfo Prepare(bool trial, string id, string hash) {
        Check(Path.IsPathRooted(Local));
        string dir = Path.Combine(Root, (trial ? "shortcuts-" : "") + Edition);
        if (Directory.Exists(Root)) Regular(Root);
        if (Directory.Exists(dir)) Regular(dir);
        var p = new ProcessStartInfo(Client, (trial ? "--open settings.shortcuts" : "--production") + " --root \"" + dir + "\"");
        p.WorkingDirectory = App;
        p.UseShellExecute = false;
        p.CreateNoWindow = true;
        var env = p.EnvironmentVariables;
        env.Remove(Id);
        env.Remove(Hash);
        if (!trial) {
            Check(Valid(id,hash));
            env[Id] = id;
            env[Hash] = hash;
        }
        env["PATH"] = Environment.SystemDirectory + ";" + Environment.GetFolderPath(Environment.SpecialFolder.Windows);
        return p;
    }

    static void Run(bool trial, string id, string hash) {
        Verify();
        var p = Prepare(trial, id, hash);
        try {
            using (var child = Process.Start(p)) {
                Check(child != null);
                if (child.WaitForExit(1000)) Check(child.ExitCode == 0);
            }
        } finally {
            p.EnvironmentVariables.Remove(Id);
            p.EnvironmentVariables.Remove(Hash);
        }
    }

    static void UseSaved(string path) {
        Regular(Path.GetDirectoryName(path));
        Regular(path);
        Check(new FileInfo(path).Length < 8192);
        var bytes = ProtectedData.Unprotect(File.ReadAllBytes(path), null, DataProtectionScope.CurrentUser);
        try {
            var pair = Encoding.ASCII.GetString(bytes).Split(' ');
            Check(pair.Length == 2);
            Run(false, pair[0], pair[1]);
        } finally { Array.Clear(bytes, 0, bytes.Length); }
    }

    static void Remember(string id, string hash) {
        Check(Valid(id, hash));
        Directory.CreateDirectory(Root);
        Regular(Root);
        byte[] raw = Encoding.ASCII.GetBytes(id + " " + hash);
        try {
            var encrypted = ProtectedData.Protect(raw,null,DataProtectionScope.CurrentUser);
            using (var file = new FileStream(Saved, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                file.Write(encrypted,0,encrypted.Length);
        } finally { Array.Clear(raw,0,raw.Length); }
    }

    static void MainPanel(bool checkOnly) {
        using (var dialog = new Form()) {
            dialog.Text = "Loom  ·  Windows x64  ·  " + Edition;
            dialog.StartPosition = FormStartPosition.CenterScreen;
            dialog.AutoScaleMode = AutoScaleMode.Font;
            dialog.FormBorderStyle = FormBorderStyle.FixedDialog;
            dialog.MaximizeBox = false;
            dialog.Font = new Font("Segoe UI", 10);
            dialog.AutoSize = true;
            dialog.AutoSizeMode = AutoSizeMode.GrowAndShrink;
            var panel = new FlowLayoutPanel { AutoSize=true, AutoSizeMode=AutoSizeMode.GrowAndShrink, FlowDirection=FlowDirection.TopDown, WrapContents=false, Padding=new Padding(18) };
            dialog.Controls.Add(panel);
            const int width = 446;
            Action<string> msg = text => panel.Controls.Add(new Label { AutoSize=true, MaximumSize=new Size(width,0), Text=text, Margin=new Padding(3,5,3,7) });
            Action<string, Action> button = (label, action) => {
                var b = new Button { AutoSize=true, MinimumSize=new Size(width,38), Text=label, UseVisualStyleBackColor=true };
                b.Click += delegate {
                    dialog.UseWaitCursor = true;
                    try { action(); dialog.Close(); }
                    catch { MessageBox.Show(dialog,"Проверь данные приложения и распакуй исходную папку целиком. Если это старые ключи, их может открыть только тот же пользователь Windows.", "Запуск не удался"); }
                    finally { dialog.UseWaitCursor = false; }
                };
                panel.Controls.Add(b);
            };
            msg("Неофициальная тестовая сборка Telegram. Профиль хранится отдельно. Сообщения отправляются по-настоящему.");
            string saved = File.Exists(Saved) ? Saved : File.Exists(Previous) ? Previous : null;
            if (saved != null)
                button("Запустить с сохранёнными ключами приложения", () => UseSaved(saved));
            string envId = Environment.GetEnvironmentVariable(Id), envHash = Environment.GetEnvironmentVariable(Hash);
            if (Valid(envId,envHash))
                button("Запустить с ключами из среды Windows", () => Run(false, envId, envHash));
            msg("Свойства приложения можно найти на my.telegram.org в API development tools. Номер телефона, код и пароль от Telegram здесь не нужны.");
            msg("App api_id");
            var idBox = new TextBox { Width=width, MaxLength=10 };
            panel.Controls.Add(idBox);
            msg("App api_hash");
            var hashBox = new TextBox { Width=width, UseSystemPasswordChar=true, MaxLength=64 };
            panel.Controls.Add(hashBox);
            var remember = new CheckBox { AutoSize=true, Text="Сохранить для этого пользователя Windows" };
            if (!File.Exists(Saved)) panel.Controls.Add(remember);
            button("Открыть Telegram", delegate {
                var id = idBox.Text.Trim();
                var hash = hashBox.Text.Trim();
                if (!Valid(id, hash)) throw new InvalidDataException();
                Run(false,id,hash);
                if (remember.Checked) {
                    try { Remember(id,hash); }
                    catch { MessageBox.Show(dialog,"Клиент открыт. Реквизиты для следующего запуска сохранить не удалось."); }
                }
            });
            button("Сочетания клавиш без входа", () => Run(true,null,null));
            if (checkOnly) {
                dialog.Shown += delegate {
                    Check(panel.Controls.Cast<Control>().All(x => panel.ClientRectangle.Contains(x.Bounds)));
                    Check(dialog.ClientRectangle.Contains(panel.Bounds));
                    dialog.Close();
                };
            }
            Application.Run(dialog);
        }
    }

    [STAThread]
    public static int Main(string[] args) {
        try {
            bool verify = args.Length == 1 && args[0] == "--verify";
            if (!verify && args.Length != 0) return 2;
            if (verify) {
                Verify();
                string dummy = Guid.NewGuid().ToString("N");
                var live = Prepare(false,"42",dummy);
                Check(live.EnvironmentVariables[Id]=="42" && live.EnvironmentVariables[Hash]==dummy);
                Check(live.Arguments=="--production --root \""+Path.Combine(Root,Edition)+"\"");
                Check(!live.Arguments.Contains(dummy) && !Valid("9",dummy) && !Valid("1","") && !Valid("-1",dummy));
                var trial = Prepare(true,null,null);
                Check(!trial.EnvironmentVariables.ContainsKey(Id) && !trial.EnvironmentVariables.ContainsKey(Hash));
            }
            Application.SetUnhandledExceptionMode(UnhandledExceptionMode.ThrowException);
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            MainPanel(verify);
            return 0;
        } catch { return 1; }
    }
}
