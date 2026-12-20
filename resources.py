"""Read-only, bounded Linux resource sampling; unavailable metrics remain null."""
import os, time, shutil, threading
from pathlib import Path

class ResourceMonitor:
    def __init__(self, db, folder):
        self.db=Path(db); self.folder=Path(folder); self.lock=threading.Lock(); self.previous=None; self.started=time.monotonic(); self.cached=None; self.last=0
    @staticmethod
    def read(path):
        try: return Path(path).read_text()
        except OSError: return ''
    def sample(self):
        with self.lock:
            now=time.monotonic()
            if self.cached is not None and now-self.last<1: return self.cached
            mem={}
            for line in self.read('/proc/meminfo').splitlines():
                parts=line.split()
                if len(parts)>=3 and parts[1].isdigit() and parts[2]=='kB': mem[parts[0].rstrip(':')]=int(parts[1])*1024
            cpu=None; ticks=None
            try:
                fields=self.read('/proc/stat').splitlines()[0].split(); vals=list(map(int,fields[1:9])); ticks=(sum(vals),sum(vals[3:5]))
                if self.previous and ticks[0]>self.previous[0]: cpu=round(max(0,min(100,100*(1-(ticks[1]-self.previous[1])/(ticks[0]-self.previous[0])))),1)
            except (ValueError,IndexError): pass
            self.previous=ticks
            rss=None
            for line in self.read('/proc/self/status').splitlines():
                if line.startswith('VmRSS:'):
                    try: rss=int(line.split()[1])*1024
                    except (ValueError,IndexError): pass
            disks={}
            for name,path in [('database',self.db.parent),('photos',self.folder)]:
                try:
                    d=shutil.disk_usage(path); disks[name]={'total':d.total,'used':d.used,'free':d.free}
                except OSError: disks[name]=None
            self.cached={'cpu_percent':cpu,'cpu_count':os.cpu_count(),'ram_total':mem.get('MemTotal'),'ram_available':mem.get('MemAvailable'),'swap_total':mem.get('SwapTotal'),'swap_free':mem.get('SwapFree'),'process_rss':rss,'uptime_seconds':int(now-self.started),'disks':disks,'timestamp':time.time()}; self.last=now
            return self.cached
