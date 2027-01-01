"""Select and prove a direct CPython process for the S and P groups on Windows."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import runner


def direct_interpreter():
    # CPython's Windows venv python.exe may start a *second* process. A handle to
    # the redirector has unrelated CPU and memory counters. Reproduce the way the
    # redirector communicates its prefix, but launch the interpreter ourselves.
    entry = Path(sys.executable).resolve(strict=True)
    host = Path(getattr(sys, "_base_executable", entry)).resolve(strict=True)
    if not entry.samefile(host):
        os.environ["__PYVENV_LAUNCHER__"] = str(entry)
    probe = (
        "import json,os,sys,sysconfig;"
        "print(json.dumps([os.getpid(),sys.prefix,sys.version,sysconfig.get_path('purelib')]))"
    )
    import sysconfig
    args = [str(host), "-I", "-B", "-c", probe]
    with subprocess.Popen(args, stdout=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW) as p:
        out, _ = p.communicate(timeout=30)
        if p.returncode:
            raise RuntimeError("Interpreter probe failed")
        pid, prefix, version, packages = json.loads(out)
        if (pid != p.pid or not Path(prefix).samefile(sys.prefix) or version != sys.version
                or not Path(packages).samefile(sysconfig.get_path("purelib"))):
            raise RuntimeError("Need a direct Python child with the same package environment")
    print("Direct child PID and Python environment verified", flush=True)
    return str(host)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("group", choices="SP")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--smoke", nargs="+")
    args = parser.parse_args()
    # Keep the original T/D/C harness immutable, including its script digest.
    # Only change the executable it chooses for Python reference invocations.
    original = sys.executable
    key = "__PYVENV_LAUNCHER__"
    previous = os.environ.get(key)
    try:
        sys.executable = direct_interpreter()
        runner.ADAPTERS[args.group].append(Path(__file__).name)
        runner.run(args)
    finally:
        sys.executable = original
        if previous is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = previous


if __name__ == "__main__":
    main()
