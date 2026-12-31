"""Independent, non-polling counters for a direct Windows child process.

One child only. For programs that spawn a launcher (e.g. the Godot console
wrapper), run the actual executable. Windows I/O is process accounting that
can include pipes and cache hits; these numbers are not physical disk writes.
"""
import ctypes as ct
from ctypes import wintypes as wt
import os
import subprocess as sp
from time import perf_counter_ns

if os.name != "nt":
    raise OSError("Windows-only benchmark helper")

u64 = ct.c_ulonglong
size_t = ct.c_size_t


class Memory(ct.Structure):
    _fields_ = [("cb", wt.DWORD),("faults",wt.DWORD)] + [
        (name,size_t) for name in ("peak_ws","ws","peak_paged","paged",
                                    "peak_nonpaged","nonpaged","commit","peak_commit")]


class IO(ct.Structure):
    _fields_=[(name,u64) for name in
              ("read_ops","write_ops","other_ops","read_bytes","write_bytes","other_bytes")]


kernel = ct.WinDLL("kernel32", use_last_error=True)
def prototype(name, *types):
    fn=getattr(kernel,name)
    fn.argtypes=[wt.HANDLE,*types]
    fn.restype=wt.BOOL
    return fn


times = prototype("GetProcessTimes",*[ct.POINTER(wt.FILETIME)]*4)
cycles = prototype("QueryProcessCycleTime",ct.POINTER(u64))
memory = prototype("K32GetProcessMemoryInfo",ct.POINTER(Memory),wt.DWORD)
io = prototype("GetProcessIoCounters",ct.POINTER(IO))


def checked(ok):
    if not ok:
        raise ct.WinError(ct.get_last_error())


def ticks(ft):
    return (ft.dwHighDateTime<<32) | ft.dwLowDateTime


def measure(argv,cwd=None,stdin=None,timeout=90,env=None):
    start = perf_counter_ns()
    with sp.Popen(list(map(str,argv)),cwd=cwd,stdin=sp.PIPE if stdin is not None else sp.DEVNULL,
                  stdout=sp.PIPE,stderr=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW,
                  shell=False,env=env) as child:
        try:
            out,err = child.communicate(stdin,timeout=timeout)
        except sp.TimeoutExpired:
            child.kill()
            child.communicate()
            raise
        elapsed=(perf_counter_ns()-start)/1e6
        handle=wt.HANDLE(int(child._handle))
        counters=IO()
        mem=Memory()
        mem.cb=ct.sizeof(mem)
        born,ended,sys_time,user_time=(wt.FILETIME() for _ in range(4))
        total=u64()
        checked(times(handle,ct.byref(born),ct.byref(ended),ct.byref(sys_time),ct.byref(user_time)))
        checked(memory(handle,ct.byref(mem),mem.cb))
        checked(io(handle,ct.byref(counters)))
        checked(cycles(handle,ct.byref(total)))
        if not mem.peak_ws or not total.value:
            raise RuntimeError("Windows did not return complete process counters")
        return dict(elapsed_ms=round(elapsed,4),cpu_ms=(ticks(sys_time)+ticks(user_time))/10000,
                    cpu_cycles=total.value,peak_working_set_bytes=mem.peak_ws,
                    peak_commit_bytes=mem.peak_commit,read_bytes=counters.read_bytes,
                    write_bytes=counters.write_bytes,returncode=child.returncode,stdout=out,stderr=err)
