#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Dynamic library loader for libunilog, locating and binding ctypes FFI function
signatures across Linux (.so), macOS (.dylib), and Windows (.dll).

DATA FLOW:
1. Input: Platform OS identifier, environment variables, and filesystem search paths.
2. Logic: Resolves library file path, loads shared dynamic object, and defines ctypes prototypes.
3. Output: Bound ctypes.CDLL object ready for FFI function invocation.

KEY PARAMETERS:
- LIBUNILOG_PATH / LIBUNILOG_DIR: Optional environment override paths.
=============================================================================
"""

from ctypes import CDLL as ctypeCDLL, CFUNCTYPE as ctypeCFUNCTYPE, c_char_p as ctypeC_char_p, c_int as ctypeC_int, c_longlong as ctypeC_longlong, c_size_t as ctypeC_size_t, c_void_p as ctypeC_void_p
from ctypes.util import find_library as ctypeUtilFindLibrary
from os import environ as osEnviron
from pathlib import Path as pathlibPath
from sys import platform as sysPlatform, stderr as sysStderr
from typing import Any as typeAny

# -----------------------------------------------------------------------------------------------


def _load_lib() -> typeAny:
    lib_name = "libunilog"
    exts = [".dll", ".dylib", ".so"] if sysPlatform == "win32" else ([".dylib", ".so"] if sysPlatform == "darwin" else [".so", ".dylib"])

    # 0. Prioritize LIBUNILOG_PATH, LIBUNILOG_DIR, or LIBDISTCONF_PATH environment overrides
    for env_key in ("LIBUNILOG_PATH", "LIBUNILOG_DIR", "LIBDISTCONF_PATH"):
        env_val = osEnviron.get(env_key, "").strip()
        if not env_val:
            continue
        env_path = pathlibPath(env_val).expanduser()
        if env_path.is_file():
            return ctypeCDLL(str(env_path.resolve()))
        if env_path.is_dir():
            for ext in exts:
                cand = env_path / f"{lib_name}{ext}"
                if cand.is_file():
                    return ctypeCDLL(str(cand.resolve()))

    # Candidate directories in deterministic priority order:
    # 1. Local package directory (wheels / editable installs)
    # 2. Canonical repo root '<repo>/libunilog' (4 parents up from unilog/python/unilog/lib_loader.py)
    # 3. Legacy '<repo>/unilog/libunilog' (3 parents up)
    # 4. User-level '~/.bastien/lib' and system '/usr/local/lib'
    here = pathlibPath(__file__).resolve()
    candidate_dirs = [
        here.parent,
        here.parent.parent.parent.parent / "libunilog",
        here.parent.parent.parent / "libunilog",
        pathlibPath.home() / ".bastien" / "lib",
        pathlibPath("/usr/local/lib"),
    ]

    for cdir in candidate_dirs:
        for ext in exts:
            cand = cdir / f"{lib_name}{ext}"
            if cand.is_file():
                return ctypeCDLL(str(cand))

    # Fallback to system path lookup using standard OS utilities
    res = ctypeUtilFindLibrary(lib_name)
    return ctypeCDLL(res or lib_name)


# -----------------------------------------------------------------------------------------------

try:
    lib = _load_lib()
except Exception as err:
    sysStderr.write(f"unilog.lib_loader : failed to load libunilog ({err})\n")
    lib = None

# -----------------------------------------------------------------------------------------------

# Shared Bridge Callbacks (defined globally to prevent ImportErrors)
CALLBACK_TYPE = ctypeCFUNCTYPE(None, ctypeC_char_p)

if lib:
    # Initialization & Lifecycle
    lib.UniLog_Init.argtypes = [
        ctypeC_char_p, ctypeC_char_p, ctypeC_char_p,
        ctypeC_int, ctypeC_int, ctypeC_size_t,
    ]
    lib.UniLog_Init.restype = ctypeC_size_t
    lib.UniLog_Close.argtypes = [ctypeC_size_t]

    # Logging Interface
    lib.UniLog_LogWithMetadata.argtypes = [
        ctypeC_size_t, ctypeC_longlong, ctypeC_char_p,
        ctypeC_char_p, ctypeC_char_p, ctypeC_char_p, ctypeC_char_p,
    ]
    lib.UniLog_SetLevel.argtypes = [ctypeC_size_t, ctypeC_longlong]
    lib.UniLog_GetLevel.argtypes = [ctypeC_size_t]
    lib.UniLog_GetLevel.restype = ctypeC_int

    # Metadata Interface
    lib.UniLog_AddMetadata.argtypes = [ctypeC_size_t, ctypeC_char_p, ctypeC_char_p]
    lib.UniLog_SetMetadata.argtypes = [ctypeC_size_t, ctypeC_char_p]

    # Configuration Interface (Native UniLog)
    lib.DistConf_FreeString.argtypes = [ctypeC_void_p]
    lib.UniLog_Config_Get.argtypes = [ctypeC_size_t, ctypeC_char_p, ctypeC_char_p]
    lib.UniLog_Config_Get.restype = ctypeC_void_p
    lib.UniLog_Config_Set.argtypes = [ctypeC_size_t, ctypeC_char_p, ctypeC_char_p, ctypeC_char_p]
    lib.UniLog_OnConfigUpdate.argtypes = [ctypeC_size_t, CALLBACK_TYPE]
    lib.UniLog_RegisterNotifCallback.argtypes = [ctypeC_size_t, CALLBACK_TYPE]

    # DISTCONF COMPATIBILITY LAYER (Microservice Toolbox Support)
    try:
        lib.DistConf_New.argtypes = [ctypeC_char_p]
        lib.DistConf_New.restype = ctypeC_size_t
        lib.DistConf_Get.argtypes = [ctypeC_size_t, ctypeC_char_p, ctypeC_char_p]
        lib.DistConf_Get.restype = ctypeC_void_p
        lib.DistConf_Set.argtypes = [ctypeC_size_t, ctypeC_char_p, ctypeC_char_p, ctypeC_char_p]
        lib.DistConf_GetFullConfig.argtypes = [ctypeC_size_t]
        lib.DistConf_GetFullConfig.restype = ctypeC_void_p
        lib.DistConf_Close.argtypes = [ctypeC_size_t]
    except Exception as err:
        sysStderr.write(f"unilog.lib_loader : optional DistConf symbols unavailable ({err})\n")
