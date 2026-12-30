using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.IO.Compression;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using System.Globalization;
using System.Web.Script.Serialization;

internal static partial class FrameCheck {
    static readonly UTF8Encoding utf8=new UTF8Encoding(false);
    static string Json(object o) {
        return new JavaScriptSerializer {MaxJsonLength=32*1024*1024, RecursionLimit=32}.Serialize(o);
    }
    static void ClearFile(string file) { try { File.Delete(file); } catch {} }
    static void Empty(string folder) { try { Directory.Delete(folder,false); } catch {} }
    static void CreateReal(string dir) {
        Directory.CreateDirectory(dir);
        if(!Ordinary(dir)) throw new InvalidDataException();
    }
    static string AtUtc(DateTime stamp) {return stamp.ToString("yyyyMMdd-HHmmss",CultureInfo.InvariantCulture);}
    sealed class Archive {
        internal readonly string Token, Dir, Reports, Native, Core, Pieces, Flag, Bundle;
        internal readonly long Wall, Zero;
        internal readonly DateTime Start;
        internal bool Paused;
        bool sealedRun;
        internal void StopCore() {
            sealedRun=true;
            ClearFile(Flag);
        }
        internal int CoreErrors, CoreSkips, WriteErrors, Rejected, QuotaStops, HighWater;
        internal long Packets, Events, Bytes, LostPackets, PendingMs=-1, GapsMs, LastSeenUs=-1, LargestBatchUs, LastBatchUs;
        internal int LastError;
        internal readonly long[] Frequencies=new long[256];
        internal long LastClockUs, MaxDriftUs, LastActionUs=-1, LastWorkUs=-1, ActiveSince=-1, UpdatingUs, MaxUpdatingUs, ToggleCount, SentDuringUpdate, AnsweredDuringUpdate;
        internal int Badge=-1;
        long coreSequence=-1;
        internal bool Discontinuous;
        internal bool Continuous(long now) {
            return coreSequence>=0 && !Discontinuous && !Paused && LostPackets==0 && Rejected==0 && CoreSkips==0
                && CoreErrors==0 && WriteErrors==0 && now*1000-LastClockUs<=15000000;
        }
        internal void CountEvent(long[] row) {
            var us=row[0];
            int code=(int)row[1];
            if(code==31 || code==32) LastActionUs=Math.Max(LastActionUs,us);
            if(code<200 && code!=32) LastWorkUs=Math.Max(LastWorkUs,us);
            if(code==5) {
                if(Badge!=(int)row[2]) ToggleCount++;
                if(row[2]==3 && ActiveSince<0) ActiveSince=us;
                if(row[2]!=3 && ActiveSince>=0) {
                    var elapsed=Math.Max(0,us-ActiveSince);
                    UpdatingUs+=elapsed;MaxUpdatingUs=Math.Max(MaxUpdatingUs,elapsed);ActiveSince=-1;
                }
                Badge=(int)row[2];
            } else if(ActiveSince>=0) {
                if(code==18) SentDuringUpdate++;
                if(code==20) AnsweredDuringUpdate++;
            }
        }
        internal long OpenStatusUs {get {return ActiveSince>=0?Math.Max(0,LastClockUs-ActiveSince):0;}}
        internal long Updating(){return UpdatingUs+OpenStatusUs;}
        internal long LongestUpdating(){return Math.Max(MaxUpdatingUs,OpenStatusUs);}
        internal int LastCoreFile=-1;
        internal long LatestCore=-1;
        readonly string anchor;
        long lastPermit=-60000;
        internal long DiskMiB;
        static bool GoodFile(string file) {
            return File.Exists(file) && Ordinary(file) && new FileInfo(file).Length<=3000000;
        }
        internal Archive(string root,string token,long zero,DateTime begin) {
            Guid value;
            if(!Guid.TryParseExact(token,"N",out value)) throw new InvalidDataException();
            Token=token;Zero=zero;Start=begin;
            Wall=(begin.Ticks-621355968000000000L)/10000;
            CreateReal(root);
            DiskMiB=Free(root);
            if(DiskMiB<DiskFloor+64) throw new IOException();
            Reports=Path.Combine(root,"Reports");
            anchor=Path.Combine(root,"Sessions");
            Native=Path.Combine(root,"PrivateDumps");
            Dir=Path.Combine(anchor,Token);
            Core=Path.Combine(Dir,"core");
            Pieces=Path.Combine(Dir,"packets");
            Flag=Path.Combine(Dir,"permit");
            CreateReal(Reports);
            CreateReal(anchor);
            if(Directory.Exists(Dir)) throw new IOException();
            CreateReal(Dir); CreateReal(Core); CreateReal(Pieces);
            Bundle=Path.Combine(Reports,"Telegram-"+AtUtc(begin)+"-"+Token.Substring(0,8)+".zip");
            File.WriteAllText(Flag,"1",utf8);
            lastPermit=Ms(Zero);
        }
        internal void Configure(ProcessStartInfo psi) {
            psi.EnvironmentVariables["LOOM_TIMES_DIRECTORY"]=Dir;
            psi.EnvironmentVariables["LOOM_TIMES_ZERO"]=Wall.ToString(CultureInfo.InvariantCulture);
            psi.EnvironmentVariables["LOOM_TIMES_RUN"]=Token;
        }
        internal void StartFiles(object header,object fields) {
            File.WriteAllText(Path.Combine(Dir,"start.json"),Json(header)+"\n",utf8);
            File.WriteAllText(Path.Combine(Dir,"columns.json"),Json(fields)+"\n",utf8);
        }
        internal void Pause(long now) {
            if(!Paused) {
                QuotaStops++;PendingMs=now;Paused=true;
                ClearFile(Flag);
            }
        }
        internal bool Check(long now) {
            DiskMiB=Free(Dir);
            if(DiskMiB<DiskFloor+(Paused?96:0)) {Pause(now);return false;}
            try {
                if(Paused || now-lastPermit>=8000) {
                    if(!Ordinary(Dir)||!Ordinary(Core)||!Ordinary(Pieces)) throw new IOException();
                    if(!sealedRun) {
                        if(File.Exists(Flag)) {
                            if(!Ordinary(Flag)) throw new IOException();
                            File.SetLastWriteTimeUtc(Flag,DateTime.UtcNow);
                        } else { using(File.Open(Flag,FileMode.CreateNew,FileAccess.Write)){} }
                    }
                    if(Paused) GapsMs+=Math.Max(0,now-PendingMs);
                    PendingMs=-1;Paused=false;lastPermit=now;
                }
                return true;
            } catch {Pause(now);return false;}
        }
        static int Index(string s) {
            int v;
            return int.TryParse(Path.GetFileNameWithoutExtension(s),NumberStyles.None,CultureInfo.InvariantCulture,out v)?v:-1;
        }
        static bool Decode(string line,out long[] values) {
            values=null;
            if(line.Length<7||line.Length>91) return false;
            string[] parts=line.Split(' ');
            if(parts.Length!=4) return false;
            var v=new long[4];
            for(int j=0;j<4;j++) if(!long.TryParse(parts[j],NumberStyles.AllowLeadingSign,CultureInfo.InvariantCulture,out v[j])) return false;
            if(v[1]>=1&&v[1]<=199) {
                if(v[2]<0||v[2]>255||v[3]<0||v[3]>uint.MaxValue) return false;
            } else if(v[1]>=240 && v[1]<=242) {
                if(v[3]<0 || v[3]>int.MaxValue) return false;
            } else return false;
            values=v;return true;
        }
        internal void Commit(long now,object payload, bool final) {
            long work=Stopwatch.GetTimestamp();
            if(final) StopCore();
            if(!Check(now)) {LostPackets++;return;}
            string path=Path.Combine(Pieces,Packets.ToString("D10",CultureInfo.InvariantCulture)+".json.gz");
            var consumed=new List<string>();
            var rows=new List<long[]>();
            try {
                foreach(string file in Directory.GetFiles(Core,"*.rows").OrderBy(Index)) {
                    if(rows.Count>=65536 || consumed.Count>=160) break;
                    int n=Index(file);
                    if(n<0||!GoodFile(file)) {Rejected++;continue;}
                    if(n<=LastCoreFile) {ClearFile(file);continue;}
                    int lineCount=0;
                    foreach(string line in File.ReadLines(file,utf8)) {
                        long[] values;
                        if(++lineCount>32771) {Rejected++;break;}
                        if(Decode(line,out values)) rows.Add(values);
                        else Rejected++;
                    }
                    consumed.Add(file);
                }
                int through=consumed.Count==0?LastCoreFile:Index(consumed[consumed.Count-1]);
                string body=Json(new {t=now, part=Packets, through, freeMiB=DiskMiB, skipped=LostPackets, missingMs=GapsMs,
                    lastWriteUs=LastBatchUs,previousUserActionUs=LastActionUs,previousClientEventUs=LastWorkUs,
                    activityInApp=rows.Any(e=>e[1]==31 || e[1]==32),
                    badgePreviouslyPublished=Badge,app=rows, data=payload})+"\n";
                byte[] raw=utf8.GetBytes(body);
                using(var fs=new FileStream(path+".work",FileMode.CreateNew,FileAccess.Write,FileShare.None)) {
                    using(var z=new GZipStream(fs,CompressionLevel.Fastest,true)) z.Write(raw,0,raw.Length);
                    fs.Flush(true);
                }
                File.Move(path+".work",path);
                Packets++;
                foreach(var e in rows) {
                    Frequencies[e[1]]++;
                    CountEvent(e);
                    if(e[1]==240) {
                        if(e[3]!=coreSequence+1 || (coreSequence>=0 && (e[0]<LastClockUs || e[0]-LastClockUs>15000000))) Discontinuous=true;
                        coreSequence=e[3];
                        LastClockUs=e[0];
                        long delta=e[0]-e[2];
                        if(delta!=long.MinValue) MaxDriftUs=Math.Max(MaxDriftUs,Math.Abs(delta));
                    } else if(e[1]==241) CoreSkips+=(int)Math.Min(int.MaxValue,Math.Max(0,e[2]));
                    else if(e[1]<200) {LastSeenUs=e[0];Events++;}
                }
                if(consumed.Count!=0) {
                    LatestCore=now;
                    LastCoreFile=Index(consumed[consumed.Count-1]);
                }
                foreach(string file in consumed) ClearFile(file);
                HighWater=Math.Max(HighWater,rows.Count);
                try {Bytes+=new FileInfo(path).Length;} catch {}
            } catch(Exception e) {
                ClearFile(path+".work");
                LastError=e.HResult;WriteErrors++;LostPackets++;Pause(now);
            }
            LastBatchUs=NowUs(work);
            LargestBatchUs=Math.Max(LargestBatchUs,LastBatchUs);
        }
        internal int FlushTail(long now) {
            StopCore();
            int waiting=-1;
            try {
                waiting=Directory.GetFiles(Core,"*.rows").Length;
                for(int k=0;k<256 && waiting>0 && !Paused;k++) {
                    int old=waiting;
                    Commit(now,new {late=true},true);
                    waiting=Directory.GetFiles(Core,"*.rows").Length;
                    if(waiting>=old) break;
                }
                waiting+=Directory.GetFiles(Core,"*.part").Length;
            } catch {CoreErrors++;waiting=-1;}
            return waiting;
        }
        internal object Final(long now) {
            return new {Packets,Events,Bytes,Paused,LostPackets,QuotaStops,WriteErrors,LastError,Rejected,CoreErrors,CoreSkips,LatestCore,LastCoreFile,
                HighWater, LastSeenUs, MaxDriftUs,LargestBatchUs,missingMs=GapsMs+(Paused?Math.Max(0,now-PendingMs):0),
                coreObserved=Frequencies[240]!=0, eventCounts=Frequencies, diskFloorMiB=DiskFloor,
                badge=new {Badge,ToggleCount,SentDuringUpdate,AnsweredDuringUpdate,updatingUs=Updating(),longestUs=LongestUpdating(),openEnded=ActiveSince>=0,openUs=OpenStatusUs,continuous=Continuous(now)}};
        }
        static string Signature(Stream data) {
            using(var sha=SHA256.Create()) return Convert.ToBase64String(sha.ComputeHash(data));
        }
        const int BufferSize=65536;
        static readonly string[] Keep={"start.json","columns.json","end.json","Summary.txt"};
        // If Windows stops the recorder before its next five-second flush,
        // the application may already have sealed some shorter batches.
        // Include only complete, strictly numeric, not-yet-checkpointed rows.
        static IEnumerable<byte[]> LastBatches(string dir,List<string> ordered) {
            var core=Path.Combine(dir,"core");
            if(!Ordinary(core)) yield break;
            int through=-1;
            long time=0;
            if(ordered.Count>0) {
                string prefix;
                using(var raw=File.OpenRead(ordered[ordered.Count-1]))
                using(var gzip=new GZipStream(raw,CompressionMode.Decompress))
                using(var input=new StreamReader(gzip,utf8)) {
                    var first=new char[192];
                    prefix=new string(first,0,input.ReadBlock(first,0,first.Length));
                }
                var head=System.Text.RegularExpressions.Regex.Match(prefix,
                    "^\\{\"t\":([0-9]+),\"part\":[0-9]+,\"through\":(-?[0-9]+),");
                if(!head.Success || !long.TryParse(head.Groups[1].Value,out time) ||
                    !int.TryParse(head.Groups[2].Value,out through))yield break;
            }
            int part=ordered.Count;
            foreach(string path in Directory.GetFiles(core,"*.rows").OrderBy(Index)) {
                int n=Index(path);
                if(n<=through || !GoodFile(path))continue;
                if(Free(dir)<DiskFloor) throw new IOException();
                var batch=new List<long[]>();
                bool sealedFile=false;
                foreach(string line in File.ReadLines(path,utf8)) {
                    long[] v;
                    if(!Decode(line,out v) || batch.Count>=32771 || v[0]<0 || v[0]>long.MaxValue-1000) {
                        sealedFile=false;break;
                    }
                    if(v[1]==240) {
                        if(sealedFile || v[3]!=n) {sealedFile=false;break;}
                        sealedFile=true;
                    }
                    batch.Add(v);
                }
                if(!sealedFile)continue;
                through=n;
                time=Math.Max(time,(batch.Max(x=>x[0])+999)/1000);
                yield return utf8.GetBytes(Json(new {t=time,part=part++,through,app=batch,data=new {late=true,recovered=true}})+"\n");
            }
        }
        static bool BundleFiles(string dir,string zip,bool interrupted) {
            var packets=Path.Combine(dir,"packets");
            if(!Ordinary(dir)||!Ordinary(packets)||File.Exists(zip)) return false;
            var ordered=Directory.GetFiles(packets,"*.json.gz").Where(f=>Ordinary(f)&&Path.GetFileName(f).Length==18 &&
                Path.GetFileName(f).Substring(0,10).All(c=>c>='0'&&c<='9')).OrderBy(f=>f,StringComparer.Ordinal).ToList();
            var size=ordered.Sum(f=>new FileInfo(f).Length);
            if(Free(dir)<DiskFloor+Math.Max(24,2*size/MB)) return false;
            string pending=zip+(interrupted?"."+Guid.NewGuid().ToString("N"):"")+".partial";
            bool made=false;
            var hashes=new Dictionary<string,string>();
            var saved=new Dictionary<string,string>();
            try {
            // No directory-wide zip. Only the numeric packets and the four
            // metadata files produced here are eligible for the shareable report.
            using(var outFile=new FileStream(pending,FileMode.CreateNew,FileAccess.Write,FileShare.None))
            using(var archive=new ZipArchive(outFile,ZipArchiveMode.Create)) {
                made=true;
                foreach(string leaf in Keep) {
                    string f=Path.Combine(dir,leaf);
                    if(!File.Exists(f)) continue;
                    if(!Ordinary(f)) throw new InvalidDataException();
                    var entry=archive.CreateEntry(leaf,CompressionLevel.Fastest);
                    using(var stream=entry.Open()) using(var source=File.OpenRead(f)) {
                        hashes[leaf]=Signature(source);source.Position=0;source.CopyTo(stream);
                    }
                }
                if(interrupted) {
                    var note=utf8.GetBytes("Recording interrupted. The last packet may be missing. Only completed segments were recovered.\n");
                    using(var stream=archive.CreateEntry("interrupted.txt").Open()) stream.Write(note,0,note.Length);
                }
                var series=archive.CreateEntry("timeline.ndjson",CompressionLevel.Fastest);
                using(var outStream=series.Open())
                using(var sha=SHA256.Create()) {
                    byte[] b=new byte[BufferSize];
                    foreach(string f in ordered) {
                        if(Free(dir)<DiskFloor) throw new IOException();
                        using(var source=File.OpenRead(f)) {
                            if(!interrupted) {saved.Add(f,Signature(source));source.Position=0;}
                            using(var z=new GZipStream(source,CompressionMode.Decompress,true)) {
                                int n;
                                while((n=z.Read(b,0,b.Length))>0) {
                                    sha.TransformBlock(b,0,n,b,0);
                                    outStream.Write(b,0,n);
                                }
                            }
                        }
                    }
                    // Includes sealed rows left between the last commit and exit.
                    // The high-water mark prevents duplicating a packet after a power cut.
                    foreach(var tail in LastBatches(dir,ordered)) {
                        sha.TransformBlock(tail,0,tail.Length,tail,0);
                        outStream.Write(tail,0,tail.Length);
                    }
                    sha.TransformFinalBlock(b,0,0);
                    hashes["timeline.ndjson"]=Convert.ToBase64String(sha.Hash);
                }
            }
            using(var check=ZipFile.OpenRead(pending)) {
                foreach(var pair in hashes) using(var stream=check.GetEntry(pair.Key).Open()) {
                    if(Signature(stream)!=pair.Value) throw new IOException();
                }
            }
            File.Move(pending,zip);
            } catch {
                if(made) ClearFile(pending);
                throw;
            }
            if(!interrupted) {
                // Keep the checkpoint and metadata for a subsequent recovery if a
                // writer finished late. Partial files alone have no sealed content.
                if(Directory.GetFiles(Path.Combine(dir,"core"),"*.rows").Length!=0) return true;
                foreach(var pair in saved) {
                    bool ok;
                    using(var source=File.OpenRead(pair.Key)) ok=Signature(source)==pair.Value;
                    if(ok) ClearFile(pair.Key);
                }
                foreach(string leaf in Keep) {
                    string sig;
                    if(!hashes.TryGetValue(leaf,out sig)) continue;
                    string path=Path.Combine(dir,leaf);
                    using(var source=File.OpenRead(path)) {if(Signature(source)!=sig) continue;}
                    ClearFile(path);
                }
                Empty(packets);Empty(Path.Combine(dir,"core"));Empty(dir);
            } else File.WriteAllText(Path.Combine(dir,"recovered"),"1");
            return true;
        }
        internal string Finish(object finish,string summary) {
            StopCore();
            try {
                File.WriteAllText(Path.Combine(Dir,"end.json"),Json(finish)+"\n",utf8);
                File.WriteAllText(Path.Combine(Dir,"Summary.txt"),summary,new UTF8Encoding(true));
                if(BundleFiles(Dir,Bundle,false)) return Bundle;
            } catch {
                if(File.Exists(Bundle)) return Bundle;

            }
            return Dir;
        }
        internal int RecoverOlder() {
            int count=0;
            try {
                foreach(var d in Directory.EnumerateDirectories(anchor)) {
                    try {
                        Guid g;
                        if(d==Dir||!Guid.TryParseExact(Path.GetFileName(d),"N",out g)||!Ordinary(d)||
                            File.Exists(Path.Combine(d,"recovered"))||!File.Exists(Path.Combine(d,"start.json"))) continue;
                        var name="Recovered-"+Path.GetFileName(d).Substring(0,8)+".zip";
                        var zip=Path.Combine(Reports,name);
                        if(!File.Exists(zip) && BundleFiles(d,zip,true)) count++;
                    } catch {}
                }
            } catch {}
            return count;
        }
    }
}