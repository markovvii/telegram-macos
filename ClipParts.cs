// Only window captures produced by Demo2. Never promote an unfinished movie or touch older files.
using System;
using System.IO;
using System.Text;
using System.Text.RegularExpressions;

internal static class ClipParts {
    static uint Read32(Stream file) {
        uint value=0;
        for(int i=0;i<4;i++) {
            int b=file.ReadByte();
            if(b<0) throw new EndOfStreamException();
            value=(value<<8)|(uint)b;
        }
        return value;
    }
    // Return the end of the last complete video fragment, not a byte pattern inside a frame.
    static long Through(FileStream file,out int count) {
        count=0;
        if(file.Length>256L*1024*1024)return 0;
        long safe=0;
        bool first=true, video=false, waiting=false;
        for(int ix=0;ix<8192 && file.Length-file.Position>=8;ix++) {
            long pos=file.Position,len=Read32(file);
            uint kind=Read32(file);
            if(len==1) {
                if(file.Length-file.Position<8 || Read32(file)!=0)break;
                len=Read32(file);
            }
            if(len<file.Position-pos || len>file.Length-pos)break;
            if(first && kind!=0x66747970)return 0; // ftyp
            first=false;
            if(kind==0x6d6f6f76) { // moov
                if(video || len>2*1024*1024)break;
                var header=new byte[(int)(pos+len-file.Position)];
                if(file.Read(header,0,header.Length)!=header.Length)break;
                var desc=Encoding.ASCII.GetString(header);
                if(!desc.Contains("avcC") || !desc.Contains("mvex") || !desc.Contains("vide")) return 0;
                video=true;
            } else if(kind==0x6d6f6f66) { // moof
                if(!video || waiting || len<40)break;
                waiting=true;
            } else if(kind==0x6d646174) { // mdat
                if(!waiting || len<=file.Position-pos)break;
                waiting=false;safe=pos+len;count++;
            } else if(kind==0x6d667261) { // optional mfra
                if(!waiting && count>0 && pos+len==file.Length) safe=file.Length;
                break;
            } else if(kind!=0x66747970 && kind!=0x75756964 && kind!=0x7064696e && kind!=0x66726565 &&
                      kind!=0x73696478 && kind!=0x73747970 && kind!=0x736b6970) break;
            file.Position=pos+len;
        }
        return safe;
    }
    static bool Own(string file) {
        return Regex.IsMatch(Path.GetFileName(file),@"\ATelegram-demo-[AB]-[0-9]{17}\.mp4\.part\z") &&
            (File.GetAttributes(file)&(FileAttributes.ReparsePoint|FileAttributes.Directory))==0;
    }
    static bool Whole(string path) {
        using(var source=File.Open(path,FileMode.Open,FileAccess.Read,FileShare.None)) {
            int fragments;
            return Through(source,out fragments)==source.Length && fragments>0;
        }
    }
    internal static string Complete(string part) {
        if(!Own(part) || !Whole(part))return null;
        string path=Path.ChangeExtension(part,null);
        File.Move(part,path);
        return path;
    }
    internal static string Recover(string part) {
        if(!Own(part))return null;
        string final=part.Substring(0,part.Length-9)+"-recovered.mp4";
        if(File.Exists(final))return null;
        var work=final+"."+Guid.NewGuid().ToString("N")+".work";
        bool made=false;
        try {
            using(var src=File.Open(part,FileMode.Open,FileAccess.Read,FileShare.None)) {
                int fragments;
                long length=Through(src,out fragments);
                if(length==0 || fragments==0)return null;
                if(new DriveInfo(Path.GetPathRoot(part)).AvailableFreeSpace<length+200L*1024*1024)return null;
                src.Position=0;
                using(var dst=new FileStream(work,FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    made=true;
                    var buf=new byte[65536];
                    for(long n=length;n>0;) {
                        int got=src.Read(buf,0,(int)Math.Min(buf.Length,n));
                        if(got==0) throw new EndOfStreamException();
                        dst.Write(buf,0,got);
                        n-=got;
                    }
                    dst.Flush(true);
                }
            }
            if(!Whole(work))return null;
            File.Move(work,final);made=false;
            return final;
        } finally {if(made)try {File.Delete(work);} catch{}}
    }
    internal static void Older(string root) {
        foreach(var part in Directory.EnumerateFiles(root,"Telegram-demo-*.mp4.part")) {
            try {
                string saved=Recover(part);
                if(saved!=null)Console.WriteLine("Восстановлена предыдущая запись — "+Path.GetFileName(saved));
            } catch(IOException){} catch(UnauthorizedAccessException){}
        }
    }
#if FILM_TEST
    static int Main(string[] args) {
        var root=Environment.GetEnvironmentVariable("RUNNER_TEMP");
        if(Environment.GetEnvironmentVariable("RUNNER_ENVIRONMENT")!="github-hosted" || args.Length!=0)return 5;
        var cut=Path.Combine(root,"Telegram-demo-A-20000101000000000.mp4.part");
        Console.WriteLine("Interrupted byte count {0}",new FileInfo(cut).Length);
        var recovered=Recover(cut);
        if(recovered==null || !File.Exists(cut) || Recover(cut)!=null)return 1;
        Console.WriteLine("Sealed fragments {0} bytes",new FileInfo(recovered).Length);
        var path=Path.Combine(root,"Telegram-demo-B-20000101000000001.mp4.part");
        byte[] all=File.ReadAllBytes(Path.Combine(root,"test60.mp4"));
        var shortTail=new byte[(int)(all.Length*.81)];
        Array.Copy(all,shortTail,shortTail.Length);
        File.WriteAllBytes(path,shortTail);
        if(Complete(path)!=null || Recover(path)==null)return 2;
        var blocked=Path.Combine(root,"Telegram-demo-A-20000101000000002.mp4.part");
        File.WriteAllText(blocked,"not a capture");
        if(Complete(blocked)!=null || Recover(blocked)!=null)return 3;
        var ok=Path.Combine(root,"Telegram-demo-A-20000101000000003.mp4.part");
        File.WriteAllBytes(ok,all);
        if(Complete(ok)==null || File.Exists(ok))return 4;
        return 0;
    }
#endif
}