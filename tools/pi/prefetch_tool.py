#!/usr/bin/python3 -S
"""prefetch_tool.py — warm the page cache with the cluster's startup working set.

Cold start of the cluster was 3.8 s vs 1.3 s warm (2026-10-05): the gap is the
SD card serving library page faults as small random reads (~5 MB/s) while it
streams at 66 MB/s. Half of it is Mesa's libLLVM (50 MB touched just by the
dynamic linker, though the v3d driver never uses LLVM). Reading the exact
pages the app touches, in the order it needs them, from the moment systemd
starts (cluster-prefetch.service, ~1.5 s before can-cluster.service) turns
those faults into cache hits.

Two modes, stdlib only, run with the system python (no venv):

  gen   (ON the Pi, as root, with the cluster running, within minutes of a
         COLD boot so the page cache holds exactly what the boot read):
            sudo python3 -S tools/pi/prefetch_tool.py gen > /tmp/prefetch.list
         then copy the result to the repo's tools/pi/prefetch.list and
         deploy. Each line is "<path>\\t<offset>\\t<length>" — the resident
         page ranges (mincore) of every file the app maps or read, ordered
         interpreter → Qt → GL stack → the rest. Regenerate after upgrading
         PySide6 / mesa / python or when the poetry venv path changes.

  run   (the unit's ExecStart): switches mmcblk0 to the mq-deadline scheduler
         (so the unit's idle I/O class means something — "none" has no
         priorities), raises the SD read-ahead to 2 MB and queues every range
         with posix_fadvise(WILLNEED) — asynchronous, no copying.
         Missing files are skipped (the QML disk cache lives in the overlay
         tmpfs and does not exist yet at boot).
"""
import ctypes
import os
import sys

PAGE = os.sysconf("SC_PAGE_SIZE")
REPO = os.environ.get("REPO", "/home/lucas/can-cluster")
LIST = os.path.join(REPO, "tools", "pi", "prefetch.list")
MERGE_GAP = 256 * 1024          # read small holes rather than seek around them
SKIP_PREFIX = ("/dev/", "/proc/", "/sys/", "/run/", "/tmp/", "/.cache/", "/root/.cache/mesa")
SEARCH_DIRS = ["/usr/bin/python3.11", "/usr/lib/python3.11", REPO,
               "/var/cache/fontconfig", "/usr/share/fonts", "/etc/fonts"]


def uptime():
    with open("/proc/uptime") as f:
        return float(f.read().split()[0])


# --- gen ---------------------------------------------------------------------

_libc = None


def resident_ranges(path):
    """[(offset, length)] of the file's pages currently in the page cache."""
    global _libc
    if _libc is None:
        _libc = ctypes.CDLL(None, use_errno=True)
        _libc.mmap.restype = ctypes.c_void_p
        _libc.mmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_int,
                               ctypes.c_int, ctypes.c_int, ctypes.c_long]
        _libc.munmap.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        _libc.mincore.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    size = os.path.getsize(path)
    if size == 0:
        return []
    fd = os.open(path, os.O_RDONLY)
    try:
        addr = _libc.mmap(None, size, 1, 1, fd, 0)        # PROT_READ, MAP_SHARED
        if addr in (None, ctypes.c_void_p(-1).value):
            return []
        try:
            n = (size + PAGE - 1) // PAGE
            vec = (ctypes.c_ubyte * n)()
            if _libc.mincore(addr, size, vec) != 0:
                return []
        finally:
            _libc.munmap(addr, size)
    finally:
        os.close(fd)
    ranges = []
    start = None
    for i in range(n + 1):
        here = i < n and (vec[i] & 1)
        if here and start is None:
            start = i
        elif not here and start is not None:
            off, end = start * PAGE, min(i * PAGE, size)
            if ranges and off - (ranges[-1][0] + ranges[-1][1]) <= MERGE_GAP:
                ranges[-1] = (ranges[-1][0], end - ranges[-1][0])
            else:
                ranges.append((off, end - off))
            start = None
    return ranges


def rank(path):
    venv_lib = "/site-packages/PySide6/Qt/lib/"
    if path == "/usr/bin/python3.11" or path.startswith("/usr/lib/python3.11/"):
        return 0
    if "/shiboken6/" in path or venv_lib + "libQt6Core" in path or "/PySide6/QtCore" in path:
        return 1
    if venv_lib in path or ("/site-packages/PySide6/" in path and path.endswith(".so")):
        return 2
    if "/site-packages/" in path:
        return 3
    if any(k in path for k in ("libEGL", "libgbm", "libdrm", "libGL", "/dri/",
                               "libgallium", "libLLVM", "libz3")):
        return 4
    if path.startswith(REPO + "/"):
        return 5
    return 6


def gen():
    pids = [p for p in os.listdir("/proc") if p.isdigit()]
    pid = None
    for p in pids:
        try:
            with open(f"/proc/{p}/cmdline", "rb") as f:
                if b"start_cluster_qml.py" in f.read():
                    pid = p
                    break
        except OSError:
            pass
    if pid is None:
        sys.exit("cluster not running")
    files = set()
    with open(f"/proc/{pid}/maps") as f:
        for line in f:
            parts = line.split(None, 5)
            if len(parts) == 6 and parts[5].startswith("/") and "(deleted)" not in parts[5]:
                files.add(parts[5].strip())
    for d in SEARCH_DIRS:
        if os.path.isfile(d):
            files.add(d)
        for root, _dirs, names in os.walk(d):
            if "/.git" in root:
                continue
            for nm in names:
                files.add(os.path.join(root, nm))
    out = []
    total = 0
    for path in sorted(files):
        if path.startswith(SKIP_PREFIX) or not os.path.isfile(path):
            continue
        try:
            rs = resident_ranges(path)
        except OSError:
            continue
        for off, ln in rs:
            out.append((rank(path), path, off, ln))
            total += ln
    out.sort(key=lambda r: (r[0], r[1], r[2]))
    print(f"# generated by prefetch_tool.py gen — {len({r[1] for r in out})} files, "
          f"{total / 1048576:.0f} MB resident; see the module docstring")
    for _r, path, off, ln in out:
        print(f"{path}\t{off}\t{ln}")


# --- run ---------------------------------------------------------------------

def _sysfs(path, value):
    try:
        with open(path, "w") as f:
            f.write(value)
        return True
    except OSError:
        return False


def _ioprio_idle():
    """Drop OUR I/O class to IDLE so the fadvise reads only use disk time
    nobody else wants. Done here, after the interpreter is up, not via the
    unit's IOSchedulingClass: an idle-class Python start lost 0.8 s waiting
    behind the other boot-time readers (2026-10-05). ioprio_set is syscall 30
    on aarch64 (generic table); IOPRIO_WHO_PROCESS=1, IOPRIO_CLASS_IDLE=3<<13.
    """
    if os.uname().machine != "aarch64":
        return False
    try:
        libc = ctypes.CDLL(None, use_errno=True)
        return libc.syscall(30, 1, 0, 3 << 13) == 0
    except Exception:
        return False


SCHED = "/sys/block/mmcblk0/queue/scheduler"


def _assert_sched():
    """mq-deadline on the SD, with idle-class requests held back for up to
    5 s instead of the default 10 ms ageing (which let our idle reads steal
    bandwidth from the boot anyway). Returns True if mq-deadline is active."""
    try:
        with open(SCHED) as f:
            if "[mq-deadline]" in f.read():
                return True
    except OSError:
        return False
    ok = _sysfs(SCHED, "mq-deadline")
    _sysfs("/sys/block/mmcblk0/queue/iosched/prio_aging_expire", "5000")
    return ok


def run(list_path):
    t0 = uptime()
    idle = _ioprio_idle()
    # mq-deadline honours I/O priority classes (we just made ourselves IDLE):
    # the stock scheduler is "none", under which our queued reads starved
    # every other boot-time reader. Must happen BEFORE the fadvise calls, and
    # is re-asserted every batch below: armbian-hardware-optimization writes
    # "none" back at ~4.7 s from a backgrounded part of its script (after
    # systemd already reported the unit finished — an ExecStartPost lost
    # that race), right in the middle of our run.
    sched = _assert_sched()
    _sysfs("/sys/block/mmcblk0/queue/read_ahead_kb", "2048")
    nfiles = nbytes = 0
    seen = set()
    try:
        lines = open(list_path).read().splitlines()
    except OSError:
        print(f"[prefetch] no list at {list_path}", flush=True)
        return
    for i, line in enumerate(lines):
        if not line or line.startswith("#"):
            continue
        if i % 20 == 0:
            sched = _assert_sched() and sched
        path, off, ln = line.split("\t")
        try:
            fd = os.open(path, os.O_RDONLY)
        except OSError:
            continue
        try:
            os.posix_fadvise(fd, int(off), int(ln), os.POSIX_FADV_WILLNEED)
        except OSError:
            pass
        finally:
            os.close(fd)
        nbytes += int(ln)
        seen.add(path)
    print(f"[prefetch] queued {nbytes / 1048576:.0f} MB over {len(seen)} files, "
          f"uptime {t0:.2f} -> {uptime():.2f}, scheduler "
          f"{'mq-deadline' if sched else 'UNCHANGED'}, ioprio "
          f"{'idle' if idle else 'UNCHANGED'}", flush=True)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "run"
    if mode == "gen":
        gen()
    elif mode == "run":
        run(sys.argv[2] if len(sys.argv) > 2 else LIST)
    else:
        sys.exit(__doc__)
