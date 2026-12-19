"""Atomic files and PID-checked run lock."""
import contextlib
import sys
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import uuid

import psutil
import pyarrow.parquet as pq


def sha(path):
    with path.open("rb") as h:
        return hashlib.file_digest(h,"sha256").hexdigest()


def load(path, default=None):
    if not path.is_file():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


@contextlib.contextmanager
def atomic(path):
    path.parent.mkdir(exist_ok=True,parents=True)
    if path.absolute()!=path.resolve():
        raise ValueError("路径发生重定向")
    temp=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        yield temp
        for attempt in range(8):
            try:
                os.replace(temp,path)
                break
            except PermissionError:
                if attempt==7:
                    raise
                time.sleep(.1)
    finally:
        temp.unlink(missing_ok=True)


def save(path,obj):
    with atomic(path) as temp:
        with temp.open("x",encoding="utf-8") as h:
            json.dump(obj,h,ensure_ascii=False,allow_nan=False,separators=(",",":"))
            h.flush()
            os.fsync(h.fileno())


def parquet(path,df):
    with atomic(path) as temp:
        df.to_parquet(temp,engine="pyarrow",compression="zstd",compression_level=3,index=False,row_group_size=500000)
        if pq.ParquetFile(temp).metadata.num_rows!=len(df):
            raise IOError("分区行数不一致")


class Lock:
    def __init__(self,root,timeout=0):
        self.timeout=timeout
        self.path=Path(root)/"_log"/"writer.lock"
        self.identity=dict(pid=os.getpid(),created=psutil.Process().create_time(),nonce=uuid.uuid4().hex)

    def __enter__(self):
        self.path.parent.mkdir(parents=True,exist_ok=True)
        file=self.path.open("a+b")
        self.file=file
        start=time.monotonic()
        log_at=start
        while True:
            try:
                if os.name=="nt":
                    import msvcrt
                    file.seek(0)
                    msvcrt.locking(file.fileno(),msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(file.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
                break
            except OSError as e:
                now=time.monotonic()
                remaining=self.timeout-(now-start)
                if remaining<=0:
                    file.close()
                    raise RuntimeError("已经存在下载进程，写锁等待超时") from e
                if now>=log_at:
                    print(f"等待数据写锁，已等 {int(now-start)} 秒",file=sys.stderr,flush=True)
                    log_at=now+60
                time.sleep(min(.5,remaining))
        file.seek(0)
        file.truncate()
        file.write(json.dumps(self.identity).encode())
        file.flush()
        return self

    def __exit__(self,*exc):
        self.file.seek(0)
        self.file.truncate()
        self.file.close()


def disk(root):
    return shutil.disk_usage(root).free
