"""Testable monitoring calculations, independent of Qt and external integrations."""
import csv
import io
import math
import time
from collections import deque
import psutil


class FrameTracker:
    """Rolling displayed-frame measurements for the busiest current swap chain."""
    def __init__(self):
        self.header = None
        self.chains = {}
        self.buffer = ''
        self.last_frame = 0

    def feed(self, text, now=None):
        now = time.monotonic() if now is None else now
        self.buffer += text
        lines = self.buffer.split('\n')
        self.buffer = lines.pop()[-16384:]
        for line in lines:
            fields = next(csv.reader(io.StringIO(line.strip())), [])
            if 'ProcessID' in fields and 'Application' in fields:
                self.header = fields
                continue
            if not self.header or len(fields) != len(self.header):
                continue
            row = dict(zip(self.header, fields))
            try:
                # DisplayedTime is PresentMon 2.x's displayed-frame interval.
                raw = row.get('DisplayedTime', row.get('msBetweenDisplayChange'))
                value = float(raw)
                if not math.isfinite(value) or not 0 < value < 10000:
                    continue
                key = (row.get('ProcessID'),row.get('SwapChainAddress','main'))
                frames = self.chains.setdefault(key, deque(maxlen=5000))
                frames.append((now,value))
                self.last_frame = now
            except (TypeError,ValueError):
                continue
        self.chains = {key:frames for key,frames in self.chains.items() if frames and now-frames[-1][0]<5}

    def metrics(self, now=None):
        now=time.monotonic() if now is None else now
        chains = [[ms for at,ms in frames if now-at<=5] for frames in self.chains.values()]
        values=max(chains,key=len,default=[])
        if not values or now-self.last_frame>3:
            return dict(fps=None,low=None,frame_ms=None,frames=0)
        slow=sorted(values,reverse=True)[:max(1,math.ceil(len(values)*.01))]
        return dict(fps=1000/(sum(values)/len(values)),low=1000/(sum(slow)/len(slow)) if len(values)>=100 else None,frame_ms=sum(values)/len(values),frames=len(values))


class ProcessSampler:
    """Prime CPU samples; track PID identity and interval-based I/O rates."""
    def __init__(self):
        self.cache={}
        self.io={}
        self.net=None

    def sample(self):
        now=time.monotonic()
        rows=[]
        seen=set()
        cores=max(1,psutil.cpu_count() or 1)
        for candidate in psutil.process_iter(['pid','name','create_time']):
            try:
                pid=candidate.pid
                if pid==0:
                    continue  # Windows Idle CPU is unused capacity, not application load.
                identity=(pid,candidate.info['create_time'])
                seen.add(identity)
                process=self.cache.get(identity)
                first=process is None
                if first:
                    process=candidate
                    process.cpu_percent(None)
                    self.cache[identity]=process
                cpu=None if first else min(100,process.cpu_percent(None)/cores)
                memory=process.memory_info().rss/1024**2
                rate=None
                try:
                    count=process.io_counters()
                    total=count.read_bytes+count.write_bytes
                    previous=self.io.get(identity)
                    if previous:
                        rate=max(0,total-previous[1])/max(.001,now-previous[0])/1024**2
                    self.io[identity]=(now,total)
                except (psutil.Error,AttributeError):
                    pass
                rows.append(dict(pid=pid,name=candidate.info['name'] or 'Unknown',cpu=cpu,memory=memory,io=rate,uptime=max(0,time.time()-candidate.info['create_time']),threads=process.num_threads()))
            except (psutil.Error,OSError,TypeError):
                continue
        self.cache={key:value for key,value in self.cache.items() if key in seen}
        self.io={key:value for key,value in self.io.items() if key in seen}
        network=dict(down=None,up=None)
        try:
            count=psutil.net_io_counters()
            if count and self.net:
                elapsed=max(.001,now-self.net[0])
                network=dict(down=max(0,count.bytes_recv-self.net[1])/elapsed,up=max(0,count.bytes_sent-self.net[2])/elapsed)
            if count:
                self.net=(now,count.bytes_recv,count.bytes_sent)
        except (psutil.Error,OSError):
            pass
        return dict(processes=rows,network=network)


def session_summary(samples):
    result={}
    for key in ('CPU','RAM','GPU','VRAM','fps','low','down','up','ping'):
        values=[row[key] for row in samples if isinstance(row.get(key),(int,float)) and math.isfinite(row[key])]
        result[key]=dict(average=sum(values)/len(values),peak=max(values),samples=len(values)) if values else None
    return result
