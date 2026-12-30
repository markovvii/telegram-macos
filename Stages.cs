// Read-only consumer of numeric timings produced by the instrumented build.
// The code never asks for screen pixels or traverses the user's UI tree.
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO.MemoryMappedFiles;
using System.Threading;
internal static partial class FrameCheck {
    sealed class Stages : IDisposable {
        const int Capacity=8192,Stride=32,Header=8;
        readonly long zero;
        MemoryMappedFile file;
        MemoryMappedViewAccessor view;
        int target;
        long seen,overwritten,contention,malformed,readerFailures,packets;
        long calls,slow,flipFailed,declined,software,deviceLoss;
        readonly long[] modes=new long[5];
        readonly long[] stageUs=new long[7];
        bool connected;
        internal Stages(string run,long stamp) {
            zero=stamp;
            try {
                file=MemoryMappedFile.CreateNew(@"Local\LoomTrace-"+run+"G",(Capacity*Stride+Header)*8L,MemoryMappedFileAccess.ReadWrite);
                view=file.CreateViewAccessor();
                view.Write(24,0x51544636L);
            } catch { readerFailures++;Dispose(); }
        }
        internal void Start(int pid) {target=pid;}
        long Micros(long ticks) {return (long)Math.Round(ticks*(1000000.0/Stopwatch.Frequency));}
        internal bool Connected {get{return connected;}}
        internal bool Loss {get{return overwritten!=0 || contention!=0 || malformed!=0 || readerFailures!=0;}}
        internal long Calls {get{return calls;}}
        internal long Multi {get{return modes[4];}}
        internal long Software {get{return software;}}
        internal List<long[]> Drain() {
            var rows=new List<long[]>();
            if(view==null || target<=0) return rows;
            try {
                if(view.ReadInt64(16)!=target) return rows;
                connected=true;
                var available=view.ReadInt64(0);
                contention=view.ReadInt64(8);
                if(available<=seen) return rows;
                if(available-seen>Capacity) {
                    overwritten+=available-seen-Capacity;
                    seen=available-Capacity;
                }
                for(int step=0;seen<available && step<Capacity;step++) {
                    var offset=(Header+(seen%Capacity)*Stride)*8L;
                    var row=new long[31];
                    long seq=seen+1;
                    if(view.ReadInt64(offset)!=seq) {overwritten++; seen++;continue;}
                    Thread.MemoryBarrier();
                    int n=view.ReadArray<long>(offset+8,row,0,row.Length);
                    Thread.MemoryBarrier();
                    seen++;
                    if(view.ReadInt64(offset)!=seq) {overwritten++;continue;}
                    if(n!=31 || row[0]<zero || row[1]<row[0] || row[2]<0 || row[2]>7 || row[15]<0 || row[15]>=5 || row[19]<0 || row[19]>16384) {
                        malformed++;continue;
                    }
                    row[0]=Micros(row[0]-zero);row[1]=Micros(row[1]-zero);
                    for(int i=3;i<10;i++) {row[i]=Micros(row[i]);stageUs[i-3]+=row[i];}
                    row[23]=Micros(row[23]);row[28]=Micros(row[28]);
                    if(row[24]>0) row[24]=Micros(row[24]-zero);
                    if(row[25]>0) row[25]=Micros(row[25]-zero);
                    if(row[19]>0) {
                        calls+=row[19];
                        if(row[25]-row[24]>16667) slow++;
                        if(row[21]<0) flipFailed++;
                    }
                    if((row[22]&8)!=0) deviceLoss++;
                    if((row[22]&64)!=0) software++;
                    if((row[22]&3)!=0) declined++;
                    modes[row[15]]++;
                    row[29]=seq;
                    packets++;
                    rows.Add(row);
                }
            } catch {readerFailures++;}
            return rows;
        }
        internal object Final() {
            return new {connected,seen,packets,overwritten,contention,malformed,readerFailures,calls,slow,
                flipFailed,software,declined,deviceLoss,modes,stageUs};
        }
        public void Dispose() {
            if(view!=null) {try {view.Write(24,0L);} catch {}view.Dispose();view=null;}
            if(file!=null) {file.Dispose();file=null;}
        }
    }
}