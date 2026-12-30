using System;
using System.IO;
using System.Linq;
using System.Text;
class Arguments {
    static int Main(string[] argv) {
        string mode=Environment.GetEnvironmentVariable("TEST_MODE");
        if (Environment.GetEnvironmentVariable("GITHUB_ACTIONS")!="true" || mode==null) return 1;
        string folder=Path.GetDirectoryName(System.Reflection.Assembly.GetExecutingAssembly().Location);
        bool test=mode=="general";
        string local=Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
        string data=Path.Combine(local,"TelegramLoomTest",(test ? "general-" : "")+"1ab8929f");
        var expected=test ? new[]{"--open","settings.general","--root",data} : new[]{"--production","--root",data};
        if (!argv.SequenceEqual(expected) || Directory.GetCurrentDirectory()!=folder) return 2;
        if (Environment.GetEnvironmentVariable("PATH")!=Environment.SystemDirectory+";"+Environment.GetFolderPath(Environment.SpecialFolder.Windows)) return 3;
        if (Environment.GetEnvironmentVariable("TELEGRAM_API_ID") != (test ? null : "42")) return 4;
        if (Environment.GetEnvironmentVariable("TELEGRAM_API_HASH") != (test ? null : Environment.GetEnvironmentVariable("TEST_VALUE"))) return 5;
        File.WriteAllText(Environment.GetEnvironmentVariable("TEST_OUTPUT"),"OK",Encoding.ASCII);
        return 0;
    }
}
