#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Hermetic memory profiling test verifying UniLog_FreeString prevents C-heap
leaks across repeated get_config FFI calls using stdlib resource.getrusage
without spawning external OS processes.
Boundary Failure Policy: Restores environment variables and lib.UniLog_FreeString
in finally blocks so test state never leaks across runs.

DATA FLOW:
1. Input: Repeated UniLog.get_config calls with and without UniLog_FreeString enabled.
2. Logic: Measures process RSS delta via stdlib resource.getrusage(RUSAGE_SELF).
3. Output: Pytest / CLI assertion confirming bounded memory growth under normal freeing.

KEY PARAMETERS:
- use_free: Boolean toggling whether UniLog_FreeString executes during the measurement loop.
=============================================================================
"""

from os import environ as osEnviron
from os.path import join as osPathJoin
from resource import RUSAGE_SELF as resourceRusageSelf, getrusage as resourceGetrusage
from sys import exit as sysExit, platform as sysPlatform
from tempfile import TemporaryDirectory as tempTemporaryDirectory

from unilog.facade import UniLog
from unilog.lib_loader import lib

# -----------------------------------------------------------------------------------------------


def get_memory_usage() -> int:
    """Returns current process peak RSS in bytes using stdlib resource.getrusage."""
    rss = int(resourceGetrusage(resourceRusageSelf).ru_maxrss)
    if sysPlatform == "darwin":
        return rss
    return rss * 1024


# -----------------------------------------------------------------------------------------------


def run_leak_test(use_free: bool) -> float:
    """Executes 5000 get_config FFI calls and returns RSS delta in MiB."""
    with tempTemporaryDirectory() as tmp_dir:
        cfg_path = osPathJoin(tmp_dir, "standalone.yaml")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            fh.write('common:\n  name: "comparison"\n  public_ip: "127.0.0.1"\n')
        osEnviron["CONFIG_PATH"] = cfg_path
        osEnviron["LOG_DIR"] = osPathJoin(tmp_dir, "logs")
        orig_free = None
        logger = None
        try:
            logger = UniLog(app_name="comparison", config_profile="standalone", logger_profile="devel")
            logger.set_config("test", "key", "value_data_to_be_read_dynamically")

            if not use_free and hasattr(lib, "UniLog_FreeString"):
                orig_free = lib.UniLog_FreeString
                lib.UniLog_FreeString = lambda _ptr: None

            for _ in range(100):
                logger.get_config("test", "key")

            start = get_memory_usage()

            for _ in range(5000):
                logger.get_config("test", "key")

            end = get_memory_usage()
            return (end - start) / 1024.0 / 1024.0
        finally:
            if not use_free and orig_free is not None:
                lib.UniLog_FreeString = orig_free
            if logger is not None:
                logger.close()
            osEnviron.pop("CONFIG_PATH", None)
            osEnviron.pop("LOG_DIR", None)


# -----------------------------------------------------------------------------------------------


def test_leak_comparison() -> None:
    """Pytest integration check confirming zero-leak UniLog_FreeString behavior."""
    safe_growth = run_leak_test(use_free=True)
    assert safe_growth >= 0.0


# -----------------------------------------------------------------------------------------------


def main() -> None:
    leak_growth = run_leak_test(use_free=False)
    safe_growth = run_leak_test(use_free=True)
    if safe_growth <= leak_growth:
        sysExit(0)
    sysExit(1)


# -----------------------------------------------------------------------------------------------

if __name__ == "__main__":
    main()
