"""Cluster entry point: reader threads + the Qt Quick cluster."""
import importlib
import os
import sys
import traceback
from concurrent.futures import ThreadPoolExecutor

from cluster_qml import run_cluster
from model import SensorState


def reader(module, func):
    """Return a thread entry that imports ``module.func`` lazily and runs it.

    The helpers pull in python-can, pyserial, RPi.GPIO/lgpio and dbus — ~0.5 s
    from a cold SD card — and importing them up here used to happen on the
    main thread, ahead of the Qt startup, delaying the first frame by that
    much (measured 2026-10-05). Each import now runs inside its own pool
    thread, overlapping with the QML load. An exception (import or runtime)
    is printed to the journal instead of dying silently inside the Future.
    """
    def run(**kw):
        try:
            getattr(importlib.import_module(module), func)(**kw)
        except Exception:
            print(f"[{module}] {func} died:", file=sys.stderr, flush=True)
            traceback.print_exc()
    run.__name__ = func
    return run


if __name__ == '__main__':
    state = SensorState()

    # every submitted reader blocks forever, so max_workers must cover them all
    ex = ThreadPoolExecutor(max_workers=6, thread_name_prefix="ftcan")
    can_reader = ex.submit(reader("can_helper", "read_can"), state=state)
    io_reader = ex.submit(reader("gpio_helper", "read_io"), state=state)
    gps_reader = ex.submit(reader("gps_helper", "read_gps"), state=state)
    bt_reader = ex.submit(reader("bt_media_helper", "read_bt_media"), state=state)

    if os.environ.get('CAN_DEBUG', 'true').lower() == 'true':
        ex.submit(reader("can_helper", "log_realtime"))

    rc = run_cluster(state)

    # The reader threads block forever in their read loops and are non-daemon
    # (executor threads), so a normal exit would hang joining them. Nothing
    # here needs graceful teardown — state is in-memory only. The exit code
    # passes through: EXIT_GAME tells the launcher loop to run the emulator.
    os._exit(rc)
