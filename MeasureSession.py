#!/usr/bin/env python3
"""Read only QA 6 numeric timelines locally. No extraction, network or raw log output."""
from __future__ import annotations

import argparse
import bisect
import collections as co
import heapq
import json
import math
from pathlib import Path
import sys
import zipfile

MB = 1024 ** 2
VALID = {"start.json", "end.json", "columns.json", "Summary.txt", "timeline.ndjson", "interrupted.txt"}
RPC = "other state difference channel_difference dialogs history send media_or_forward filters_or_topics search typing_or_read edit_or_react upload file auth help account messages channels people stories call".split()
STAGES = "frame draw tiles encode acquire submit present".split()
MODES = "none empty full one sparse".split()
STATUS = "online waiting connecting updating".split()
ERRORS = "other 303 400 401 403 404 406 420 5xx negative".split()

def require(ok, reason="invalid numeric report"):
    if not ok:
        raise ValueError(reason)

def numeric(v, lo=-(2**63), hi=2**63-1):
    require(type(v) is int and lo <= v <= hi)
    return v

def member(obj, k, default=None):
    v=obj.get(k,default)
    require(isinstance(v,dict))
    return v

def rows(ob, key, width=None):
    data=ob.get(key,[])
    require(type(data) is list)
    for r in data:
        if width is None:
            yield numeric(r)
        else:
            require(type(r) is list and len(r)==width and all(type(v) is int and -(2**63)<=v<2**63 for v in r), "mismatched columns: "+key)
            yield r

def pairs(raw):
    obj={}
    for k,v in raw:
        require(k not in obj,"duplicate field")
        obj[k]=v
    return obj

def parsed(raw):
    obj=json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _: require(False))
    require(isinstance(obj,dict))
    return obj

def report_meta(z):
    files=z.infolist()
    names={x.filename for x in files}
    require(len(names)==len(files) and names <= VALID, "expected the recorder ZIP only")
    require({"start.json","columns.json","timeline.ndjson"}<=names)
    require("end.json" in names or "interrupted.txt" in names)
    require(all(x.file_size<=(32*1024*MB if x.filename=="timeline.ndjson" else 8*MB) and not x.flag_bits&1 for x in files))
    begin=parsed(z.read("start.json"))
    nameset=parsed(z.read("columns.json"))
    require(numeric(begin.get("format"))==6 and numeric(nameset.get("version"))==6,"expected QA format 6")
    for key,first,count in (("app","us",4),("stages","begin_us",31),("pings","ms",13),("presents","enter_us",6),("gauges","ms",30)):
        fields=nameset.get(key)
        require(type(fields) is list and len(fields)==count and fields[0]==first,"unexpected fields: "+key)
    return (parsed(z.read("end.json")) if "end.json" in names else {}), "interrupted.txt" in names

def packets(z):
    with z.open("timeline.ndjson") as f:
        last=-1
        for seq in range(10_000_000):
            line=f.readline(32*MB+2)
            if not line: return
            require(line.endswith(b"\n") and len(line)<=(32*MB+1),"incomplete or oversized packet")
            ob=parsed(line)
            t=numeric(ob.get("t"),0)
            require(numeric(ob.get("part"))==seq and t>=last,"packet order")
            last=t
            yield ob
    raise ValueError("too many packets")

# Report a percentile as an upper bucket edge in us. 1/32 subdivision for long
# durations keeps memory independent of how many frames were measured.
class Durations:
    def __init__(self):
        self.bins=co.Counter()
        self.n=self.maximum=self.total=0
    def add(self,value):
        if value<0:return
        shift=max(0,value.bit_length()-6)
        bucket=(value+(1<<shift)-1)>>shift
        self.bins[bucket<<shift]+=1
        self.n+=1
        self.total+=value
        self.maximum=max(self.maximum,value)
    def p(self,f):
        if not self.n:return None
        remaining=math.ceil(self.n*f)
        for k in sorted(self.bins):
            remaining-=self.bins[k]
            if remaining<=0:return min(k,self.maximum)
    def stats(self):
        return dict(n=self.n,p50_upper_us=self.p(.5),p95_upper_us=self.p(.95),p99_upper_us=self.p(.99),max_us=self.maximum if self.n else None)

def push(top,item,capacity):
    if len(top)<capacity:heapq.heappush(top,item)
    elif item>top[0]:heapq.heapreplace(top,item)

class Badge:
    def __init__(self):
        self.current=self.t0=None
        self.updates=self.total=self.repeat=self.censored=self.cut_us=0
        self.starts=co.Counter()
        self.top=[]
        self.latest=-1
    def update(self,t,state):
        require(0<=state<=3)
        if t<self.latest:self.censored+=1
        self.latest=max(t,self.latest)
        self.starts[STATUS[state]]+=1
        if state==self.current:
            self.repeat+=1
            return
        self.close(t,False)
        self.current,self.t0=state,t
    def close(self,t,censored=True):
        if self.current==3:
            dt=max(0,t-self.t0)
            self.total+=dt
            self.updates+=1
            self.censored+=int(censored)
            if censored:self.cut_us+=dt
            push(self.top,(dt,self.t0,int(censored)),12)
        self.current=self.t0=None
    def finish(self,duration_us):
        self.close(duration_us)
        return dict(publications=dict(self.starts),updating_segments=self.updates,repeated=self.repeat,
                    updating_us=self.total,completed_updating_us=self.total-self.cut_us,
                    censored_updating_us=self.cut_us,censored_or_out_of_order=self.censored,
                    longest=[dict(start_us=t,length_us=dt,cut=bool(c)) for dt,t,c in sorted(self.top,reverse=True)])

class Application:
    starts={34:"history",36:"project",38:"apply",40:"rpc",47:"parse",53:"transition",55:"list",59:"batch"}
    stops={35:34,37:36,39:38,41:40,42:40,48:47,54:53,56:55,60:59,61:59}
    def __init__(self):
        self.count=co.Counter()
        self.states={k:Badge() for k in (3,4,5,8,9,13,14)}
        self.busy=co.Counter()
        self.bad=co.Counter()
        self.fail=co.Counter()
        self.calls=co.Counter()
        self.pending=co.OrderedDict()
        self.cost=co.defaultdict(Durations)
        self.samples=[]
        self.drift_min=self.drift_max=None
        self.last=0
        self.skipped=0
        self.queue_max=None
        self.terminal_operation=co.Counter()
        self.retries=co.Counter()
        self.last_clock=None
        self.seq=None
        self.coverage=co.Counter()
    def gap(self):
        for state in self.states.values():
            state.close(self.last)
        self.bad["open_pairs_at_gap"]+=len(self.pending)
        self.pending.clear()
    def batch(self,block,stamp):
        # The Swift app seals a batch with 240 and optionally 241/242.
        # 241 can include either preceding lost writes or overflow in this
        # batch. Keep raw counters; never pair operations across either side.
        dropped=any(row[1]==241 and row[2]>0 for row in block)
        if stamp is None:
            self.coverage["unsealed_batch"]+=1
        else:
            now,_,wall,seq=stamp
            expected=0 if self.seq is None else self.seq+1
            if seq!=expected:
                self.coverage["discontinuous_sequence"]+=1
                self.gap()
            if self.last_clock is not None and not 0<=now-self.last_clock<=15000000:
                self.coverage["discontinuous_heartbeat"]+=1
                self.gap()
            self.last_clock,self.seq=now,seq
        if dropped or stamp is None:
            if dropped:self.coverage["gap_batches"]+=1
            self.gap()
        for row in block:
            self.add(*row,uncertain=dropped or stamp is None)
        if dropped or stamp is None:self.gap()
    def feed(self,items):
        start=0
        marker=None
        for i,row in enumerate(items):
            if marker is not None and row[1] not in (241,242):
                self.batch(items[start:i],marker)
                start,marker=i,None
            if row[1]==240:marker=row
        if start<len(items):self.batch(items[start:],marker)
    def add(self,us,code,value,op,uncertain=False):
        require(us>=0 and 0<=op<=4294967295 and (1<=code<=199 and 0<=value<=255 or code in (240,241,242)))
        if code in (4,5,9):require(0<=value<=3)
        self.last=max(self.last,us)
        self.count[code]+=1
        if code==240:
            d=us-value
            if len(self.samples)<200:self.samples.append(d)
            self.drift_min=d if self.drift_min is None else min(d,self.drift_min)
            self.drift_max=d if self.drift_max is None else max(d,self.drift_max)
        elif code==241:self.skipped+=max(0,value)
        elif code==242:self.cost["writer"].add(value)
        elif uncertain:
            self.bad["rows_in_uncertain_batches"]+=1
        elif code==45:
            self.retries[value]+=1
        elif code in self.states:
            mapped=(3 if value else 0) if code in {3,8,13,14} else value
            self.states[code].update(us,mapped)
        elif code in {18,19,20,21,22,62,63,64}:
            self.terminal_operation[code]+=1
            if self.states[5].current==3:self.busy[code]+=1
        elif code==17:
            self.queue_max=max(value,self.queue_max or 0)
        elif code in self.starts:
            if not op:
                self.bad["missing_operation"]+=1;return
            key=(code,op)
            if key in self.pending:self.bad["reused_pair"]+=1
            self.pending[key]=(us,value)
            if len(self.pending)>65536:
                self.pending.popitem(last=False)
                self.bad["evicted"]+=1
            if code==40:self.calls[RPC[value] if value<len(RPC) else "unknown"]+=1
        elif code in self.stops or code in (43,44):
            origin=self.stops.get(code,40)
            key=origin,op
            start=self.pending.pop(key,None) if code in self.stops else self.pending.get(key)
            if start is None:
                self.bad["orphan_"+str(code)]+=1;return
            t,group=start
            if us<t:
                self.bad["negative_duration"]+=1;return
            name=self.starts[origin]
            if origin in (40,47,59):name+="/"+(RPC[group] if group<len(RPC) else "unknown")
            if code in (42,61):
                self.fail[name+"/"+(ERRORS[value] if value<len(ERRORS) else "unknown")]+=1
                name+="/error"
            elif code in (43,44):
                name+={43:"/ack",44:"/gate"}[code]
            self.cost[name].add(us-t)
    def finish(self,elapsed):
        waiting=co.Counter(self.starts[key] for key,_ in self.pending)
        return dict(codes=dict(self.count),row_loss=self.skipped,request_count=dict(self.calls),unfinished=dict(waiting),
                    ambiguity=dict(self.bad),failures=dict(self.fail),timings={k:v.stats() for k,v in self.cost.items()},
                    maximum_pending_capped_255=self.queue_max,outgoing_events=dict(self.terminal_operation),
                    outgoing_events_while_updating=dict(self.busy),clock_pairs=self.count[240],
                    app_minus_wall_us=[self.drift_min,self.drift_max],retry_categories=dict(self.retries),
                    last_heartbeat_us=self.last_clock,
                    states={str(code):state.finish(elapsed) for code,state in self.states.items()})

class Timeline:
    """Compare QPC with QPC, never interpret ordinary idle periods as FPS loss."""
    def __init__(self):
        self.stats=co.defaultdict(Durations)
        self.bad=co.Counter()
        self.windows=co.Counter()
        self.modes=co.Counter()
        self.trace=co.Counter()
        self.peak={}
        self.changes=[]
        self.slow=[]
        self.worst=[]
        self.presents=[]
        self.markers=[]
        self.stalls=[]
        self.gaps=[]
        self.spans=co.defaultdict(co.Counter)
        self.last_seq=None
        self.previous_state=None
        self.last_display=None
        self.sum_recorder=0
        self.retained_max=90
        self.last_minimum=None
        self.first_minimum=None
        self.incidents=[]
        self.driver=set()
    def add(self,t,key,value=1,greatest=False):
        second=t//1000
        stat=self.spans[second]
        if greatest:stat[key]=max(stat[key],value)
        else:stat[key]+=value
    def mark(self,t):
        self.trace["marks"]+=1
        if len(self.markers)<1000:self.markers.append(t)
        else:self.bad["too_many_pending_markers"]+=1
    def sample(self,data):
        for tick in rows(data,"driver"):
            if len(self.driver)<50000:self.driver.add(tick)
            else:self.bad["driver_events_truncated"]+=1
        for r in rows(data,"stages",31):
            require(r[0]<=r[1] and 0<=r[2]<=7 and 0<=r[15]<5)
            t=r[0]//1000
            elapsed=r[1]-r[0]
            if self.last_seq is not None and r[29]!=self.last_seq+1:self.bad["stage_sequence_breaks"]+=1
            self.last_seq=r[29]
            if r[2]==7:
                self.trace["stage_notes"]+=1
            else:
                self.trace["stage_rows"]+=1
                self.add(t,"cpu_span_us",elapsed,True)
                self.stats["stage_scope_us"].add(elapsed)
                for i,key in enumerate(STAGES):
                    if r[i+3]>0:self.stats["exclusive_"+key].add(r[i+3])
                if r[19]:
                    self.stats["with_present"].add(elapsed)
                    self.add(t,"native_calls",r[19])
                    self.trace["native_calls"]+=r[19]
                    self.modes[MODES[r[15]]]+=1
                    self.trace["native_errors"]+=int(r[21]<0)
                    self.trace["native_nonzero"]+=int(r[21]!=0)
                    if r[25]>=r[24]>0:self.stats["last_native_present"].add(r[25]-r[24])
                    if r[28]>0:self.stats["prepare_before_draw"].add(r[28])
                    if r[23]>0:self.stats["compute_damage"].add(r[23])
                    if elapsed>50000:
                        worst_index=max(range(7),key=lambda j:r[j+3])
                        push(self.worst,(elapsed,r[0],r[2],r[15],worst_index,r[worst_index+3]),12)
            for bit,label in ((1,"draw_skipped"),(2,"frame_held"),(4,"damage_reset"),(8,"device_loss"),(16,"resize_request"),(64,"software"),(256,"depth_exceeded")):
                if r[22]&bit:
                    self.trace[label]+=1
                    if bit!=64:self.add(t,label)
        for start,end,chain,result,flags,sync in rows(data,"presents",6):
            require(0<=start<=end)
            self.presents.append((end,start))
            self.stats["dxgi_call"].add(end-start)
            self.trace["dxgi_calls"]+=1
            self.add(start//1000,"dxgi_max_us",end-start,True)
            if result<0:self.trace["dxgi_errors"]+=1
            elif result!=0:self.trace["dxgi_nonzero_status"]+=1
        for r in rows(data,"pings",13):
            t,shown,front,w,h,ping,code,maximized,sizing,late,start,slot,focused=r
            self.trace["window_polls"]+=1
            if late>=0:self.stats["poll_delay"].add(late*1000)
            if not shown:
                self.trace["hidden_polls"]+=1
                continue
            if ping<0 or code<0:
                self.bad["invalid_probe"]+=1
                continue
            self.trace["probes"]+=1
            bad=(code==1460 or code>0 and ping>=125000)
            if code==0:
                self.stats["wm_null_success"].add(ping)
                if front:self.stats["wm_null_foreground"].add(ping)
                if ping<=50000:continue
            elif not bad:
                self.trace["probe_failed"]+=1
                # ERROR_INVALID_WINDOW_HANDLE is a recorded window lifetime event,
                # e.g. while the process exits between discovery and the probe.
                if code==1400:self.trace["invalidated_window"]+=1
                else:self.bad["other_window_probe_errors"]+=1
                continue
            self.trace["probe_timeout" if bad else "slow_probe"]+=1
            self.add(t,"probe_timeout" if bad else "slow_probe")
            self.slow.append((start,start+ping,int(bad)))
            push(self.stalls,(ping,start,code,front,sizing,late),12)
        for r in rows(data,"screens",26):
            t=r[0]
            if r[20]>=0:self.low("ram_mib",r[20])
            if r[25]>=0:self.low("system_drive_mib",r[25])
            if r[1]>=0:self.stats["abs_wall_offset"].add(abs(r[1]-t)*1000)
            if self.last_display is not None:
                prior=self.last_display
                if r[18]!=prior[18]:self.windows["dpi_changed"]+=1
                if (r[7:14]!=prior[7:14]):self.windows["work_area_changed"]+=1
                if r[23]!=prior[23]:self.windows["network_availability_changed"]+=1
                if r[2]>=0 and prior[2]>=0 and (t-prior[0])-(r[2]-prior[2])>2000:
                    self.add(t,"possible_sleep")
                    self.windows["possible_sleep"]+=1
            self.last_display=r
        for r in rows(data,"gauges",30):
            for i,key in ((2,"app_cpu_permille"),(3,"working_mib"),(4,"private_mib"),(11,"gpu_max_engine_permille"),(12,"gpu_3d_permille"),(15,"system_cpu_permille")):
                if r[i]>=0:
                    if i in (2,3,12):self.add(r[0],key,r[i],True)
                    self.high(key,r[i])
        for r in rows(data,"minuteMin",13):
            if r[2]<30:continue
            if self.first_minimum is None:self.first_minimum=r
            self.last_minimum=r
        for r in rows(data,"clock",5):
            if r[1]>1000:push(self.gaps,(r[1],r[0]),12)
        for r in rows(data,"dumps",8):
            self.trace["dump_ok" if r[2]==0 else "dump_failed"]+=1
            self.add(r[0],"dump_delay_ms",r[3])
        w=member(data,"windows",{})
        for t in rows(w,"markerMs"):self.mark(t)
        for r in rows(w,"details",19):
            if r[15]>0:self.sum_recorder+=r[15]
            if r[16]>=0:self.high("recorder_mib",r[16])
            if r[3]>=0 and r[4]>=0:self.add(r[0],"ui_cpu_us",r[3]+r[4])
        for r in rows(w,"windowChanges",11):
            self.windows["event_"+str(r[1])]+=1
            if r[5] and not r[6] and r[3]>0 and r[4]>0:
                state=(r[2],r[7])
                if self.previous_state is not None and self.previous_state[0]==state[0] and self.previous_state[1]!=state[1]:
                    self.windows["maximized_transitions"]+=1
                    if len(self.changes)<60:self.changes.append([r[0],r[7],r[3],r[4],r[9]])
                self.previous_state=state
    def high(self,name,x):
        self.peak[name]=max(x,self.peak.get(name,x))
    def low(self,name,x):
        name="min_"+name
        self.peak[name]=min(x,self.peak.get(name,x))
    def advance(self,ms,final=False):
        # ETW may deliver a few seconds late. Use Present return timestamps only
        # for successful probe correlation. Neither implies a causal relationship.
        until=ms*1000-15000000
        self.presents.sort()
        later=[]
        earliest=[]
        if self.slow:
            first=2**63
            for _,begin in reversed(self.presents):
                first=min(first,begin)
                earliest.append(first)
            earliest.reverse()
        for start,end,timeout in self.slow:
            if not final and end>until:
                later.append((start,end,timeout))
                continue
            i=bisect.bisect_left(self.presents,(end,))
            if not timeout and any(abs(stop-end)<=2000 for stop,_ in self.presents[max(i-1,0):i+1]):
                self.trace["slow_probe_near_dxgi_return_2ms"]+=1
            i=bisect.bisect_left(self.presents,(start,))
            if i<len(earliest) and earliest[i]<=end:
                self.trace["delayed_probe_overlaps_dxgi"]+=1
        self.slow=later
        self.presents=self.presents[bisect.bisect_left(self.presents,(until-2000000,)):]
        if len(self.presents)>196608:
            self.bad["presentation_history_truncated"]+=1
            self.presents=self.presents[-196608:]
        keep=[]
        for t in self.markers:
            if not final and t>ms-16000:
                keep.append(t)
                continue
            self.incidents.append(dict(mark_ms=t,seconds={k-t//1000:dict(self.spans[k]) for k in range(t//1000-4,t//1000+3) if k in self.spans}))
        self.markers=keep
        if len(self.incidents)>1000:
            self.incidents=self.incidents[-1000:]
            self.bad["older_markers_omitted"]+=1
        for k in list(self.spans):
            if k<ms//1000-self.retained_max or k>ms//1000+90:del self.spans[k]
    def finish(self,duration):
        self.advance(duration,True)
        return dict(counts=dict(self.trace),windows=dict(self.windows),sample_issues=dict(self.bad),timing_us={k:v.stats() for k,v in self.stats.items()},
                    paint=dict(self.modes),recorder_cpu_us=self.sum_recorder,resources=self.peak,markers=self.incidents,
                    first_and_last_minute_minima=[self.first_minimum,self.last_minimum],change_ms_maximized_width_height_sizing=self.changes,
                    largest_poll_gaps_ms_then_at=sorted(self.gaps,reverse=True),longest_delayed_probes_us_at_code_foreground_resize_lateness=sorted(self.stalls,reverse=True),
                    longest_presenting_spans=[dict(start_us=t,total_us=dt,outer=STAGES[k],mode=MODES[m],max_stage=STAGES[p],max_stage_us=amount)
                                      for dt,t,k,m,p,amount in sorted(self.worst,reverse=True)])

def add_marked_app_events(archive,incidents,delta):
    # Application writes may arrive well after the 5 s window packet.
    # Scan numeric rows again only for sessions with markers, using one
    # stable offset and at most eight seconds per retained marker.
    if not incidents:return
    by_second=co.defaultdict(co.Counter)
    for incident in incidents:
        center=incident["mark_ms"]//1000
        for tick in range(center-4,center+4):by_second[tick]
    for packet in packets(archive):
        for us,code,value,op in rows(packet,"app",4):
            t=(us-delta)//1000000
            if t not in by_second:continue
            if code in (3,4,5,8,13,14,18,19,20,21,22,31,32,34,35,38,39,40,41,42,45,57,58):
                tag="app_"+str(code)
                if code in (3,4,5,8,13,14,31,40,42):tag+="_"+str(value)
                by_second[t][tag]+=1
    for incident in incidents:
        center=incident["mark_ms"]//1000
        for tick in range(center-4,center+4):
            if by_second[tick]:
                incident["seconds"].setdefault(tick-center,{}).update(by_second[tick])

def analyze(path):
    app=Application()
    ui=Timeline()
    last=packet_count=delta=lost=0
    anomalies=co.Counter()
    with zipfile.ZipFile(path,"r") as f:
        end,interrupted=report_meta(f)
        for packet in packets(f):
            last=packet["t"]
            packet_count+=1
            if numeric(packet.get("skipped",lost),0)>lost:
                lost=packet["skipped"]
                anomalies["observer_gap"]+=1
                app.gap()
            data=member(packet,"data")
            ui.sample(data)
            # Use relative app time for durations. A 240 marker contains a
            # monotonic/wall sample. Permit-file queries add some delay, so
            # marker-aligned seconds are approximate. Never adjust RPC durations.
            app.feed(list(rows(packet,"app",4)))
            ui.advance(last)
        if app.samples:delta=max(app.samples)
        ui.advance(last,True)
        add_marked_app_events(f,ui.incidents,delta)
    run=numeric(end.get("elapsedMs",last),0)
    if run<last and not interrupted:anomalies["last_packet_after_end"]+=1
    run=max(run,last)
    archive=member(end,"archive",{})
    native=member(end,"native",{})
    stats=member(end,"stats",{})
    trace=member(end,"trace",{})
    windows=member(end,"windows",{})
    if not interrupted:
        if archive.get("Packets")!=packet_count:anomalies["packet_count"]+=1
        if archive.get("eventCounts")!=[app.count[i] for i in range(256)]:anomalies["event_counts"]+=1
        if archive.get("Events")!=sum(v for k,v in app.count.items() if k<200):anomalies["app_events"]+=1
        for counter,actual in (("marks","marks"),("pingCount","probes"),("frames","dxgi_calls")):
            if stats.get(counter)!=ui.trace[actual]:anomalies[counter]+=1
        for field,computed in (("badCalls","probe_failed"),("timeoutCount","probe_timeout")):
            if field in stats and stats[field]!=ui.trace[computed]:anomalies[field]+=1
        if native.get("calls")!=ui.trace["native_calls"]:anomalies["native_calls"]+=1
    for d,keys in ((archive,("Rejected","WriteErrors","LostPackets","CoreErrors","CoreSkips")),
                   (end,("waiting","observerErrors")),(windows,("droppedChanges","droppedMarks")),
                   (native,("contention","malformed","readerFailures","overwritten"))):
        for key in keys:
            number=numeric(d.get(key,0))
            if number:anomalies[key]+=number
    if end.get("tracing") is True:
        for key in ("orphan","unpaired","abandoned","truncated","bad","dropped","readerLost","lostBuffers","pendingOnExit"):
            amount=numeric(trace.get(key,0))
            if amount:anomalies["trace_"+key]+=amount
    final_driver_scan=isinstance(windows.get("display4101Ms"),list)
    if final_driver_scan:ui.driver.update(rows(windows,"display4101Ms"))
    driver_events=sorted(ui.driver) if ui.driver or final_driver_scan else None
    anomalies.update(app.coverage)
    app_end=app.last_clock if app.last_clock is not None else 0
    tail=max(0,run*1000+delta-app_end)
    if app.last_clock is None:anomalies["missing_heartbeat"]+=1
    elif tail>15000000:anomalies["app_stream_stopped"]+=1
    blocked=interrupted or end.get("partial") is not False or bool(anomalies) or bool(ui.bad)
    return dict(duration_ms=run,packets=packet_count,partial=blocked,interrupted=interrupted,
                app_heartbeat=bool(app.count[240]),native_present=bool(ui.trace["native_calls"]),
                dxgi_registered=end.get("tracing") is True,observed_system_display_resets_ms=driver_events,
                marker_app_clock_offset_us=delta if app.samples else None,coverage_flags=dict(anomalies),
                unobserved_app_tail_us=tail if app.last_clock is not None else None,
                final_display_scan_available=final_driver_scan,
                scope={"status":"combined state publications, not observed UI duration or account specific",
                       "send":"RPC submission to callback only, unpaired message events are counts",
                       "window":"process-wide DXGI calls near a window probe, no causal or HWND match"},
                app=app.finish(app_end),window=ui.finish(run))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive",type=Path)
    args=parser.parse_args()
    try:
        result=analyze(args.archive)
    except (OSError,ValueError,TypeError,KeyError,IndexError,RecursionError,EOFError,OverflowError,zipfile.BadZipFile,RuntimeError) as err:
        print("Not a readable QA 6 session report ("+type(err).__name__+").",file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=True,sort_keys=True,indent=2,allow_nan=False))
    return 0

if __name__=="__main__":
    sys.exit(main())
