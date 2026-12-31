#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Dynamic library loader for libunilog, locating and binding ctypes FFI function
signatures across Linux (.so), macOS (.dylib), and Windows (.dll) for both
UniLog C ABI v2 and the embedded distributed-config C ABI v1 surface.
Boundary Failure Policy: Fail-Fast raising RuntimeError on ABI version mismatch;
records LAST_LOAD_ERROR and emits stderr diagnostic if libunilog cannot be loaded.

DATA FLOW:
1. Input: Platform OS identifier, environment variables, and filesystem search paths.
2. Logic: Resolves libunilog path, verifies UniLog_GetABIVersion == 2, and binds all UniLog_* and DistConf_* prototypes.
3. Output: Bound ctypes.CDLL object ready for zero-leak FFI invocation.

KEY PARAMETERS:
- LIBUNILOG_PATH / LIBUNILOG_DIR / LIBDISTCONF_PATH: Optional environment override paths.
=============================================================================
"""

from ctypes import CDLL as ctypesCDLL, CFUNCTYPE as ctypesCFUNCTYPE, POINTER as ctypesPOINTER, c_char_p as ctypesCCharP, c_int as ctypesCInt, c_longlong as ctypesCLonglong, c_size_t as ctypesCSizeT, c_void_p as ctypesCVoidP
from ctypes.util import find_library as ctypeUtilFindLibrary
from os import environ as osEnviron
from pathlib import Path as pathlibPath
from sys import platform as sysPlatform, stderr as sysStderr
from typing import Any as typeAny, List as typeList

# -----------------------------------------------------------------------------------------------

EXPECTED_UNILOG_ABI_VERSION = 2
EXPECTED_DISTCONF_ABI_VERSION = 1
LAST_LOAD_ERROR = ""

# -----------------------------------------------------------------------------------------------


def _verify_candidate_abi(*, candidate_lib: typeAny, source_label: str) -> typeAny:
    """Verifies that the loaded libunilog shared object matches EXPECTED_UNILOG_ABI_VERSION."""
    abi_fn = getattr(candidate_lib, "UniLog_GetABIVersion", None)
    if abi_fn is None:
        raise RuntimeError(
            f"libunilog ABI mismatch at '{source_label}': missing UniLog_GetABIVersion symbol "
            f"(stale pre-v{EXPECTED_UNILOG_ABI_VERSION} binary; rebuild via 'make build-lib')."
        )
    abi_fn.argtypes = []
    abi_fn.restype = ctypesCInt
    actual_abi = int(abi_fn())
    if actual_abi != EXPECTED_UNILOG_ABI_VERSION:
        raise RuntimeError(
            f"libunilog ABI mismatch at '{source_label}': loaded ABI v{actual_abi}, "
            f"expected ABI v{EXPECTED_UNILOG_ABI_VERSION} (rebuild via 'make build-lib')."
        )
    return candidate_lib


# -----------------------------------------------------------------------------------------------


def _load_lib() -> typeAny:
    lib_name = "libunilog"
    exts = [".dll", ".dylib", ".so"] if sysPlatform == "win32" else ([".dylib", ".so"] if sysPlatform == "darwin" else [".so", ".dylib"])

    # 0. Prioritize LIBUNILOG_PATH, LIBUNILOG_DIR, or LIBDISTCONF_PATH environment overrides (fail fast on ABI mismatch)
    for env_key in ("LIBUNILOG_PATH", "LIBUNILOG_DIR", "LIBDISTCONF_PATH"):
        env_val = osEnviron.get(env_key, "").strip()
        if not env_val:
            continue
        env_path = pathlibPath(env_val).expanduser()
        if env_path.is_file():
            resolved = str(env_path.resolve())
            return _verify_candidate_abi(candidate_lib=ctypesCDLL(resolved), source_label=resolved)
        if env_path.is_dir():
            for ext in exts:
                cand = env_path / f"{lib_name}{ext}"
                if cand.is_file():
                    resolved = str(cand.resolve())
                    return _verify_candidate_abi(candidate_lib=ctypesCDLL(resolved), source_label=resolved)

    # Candidate directories in deterministic priority order:
    # 1. Local package directory (wheels / editable installs)
    # 2. Canonical repo root '<repo>/libunilog' (4 parents up from unilog/python/unilog/lib_loader.py)
    # 3. User-level '~/.bastien/lib' and system '/usr/local/lib'
    here = pathlibPath(__file__).resolve()
    candidate_dirs = [
        here.parent,
        here.parent.parent.parent.parent / "libunilog",
        pathlibPath.home() / ".bastien" / "lib",
        pathlibPath("/usr/local/lib"),
    ]

    abi_errors: typeList[str] = []
    for cdir in candidate_dirs:
        for ext in exts:
            cand = cdir / f"{lib_name}{ext}"
            if cand.is_file():
                cand_str = str(cand)
                try:
                    return _verify_candidate_abi(candidate_lib=ctypesCDLL(cand_str), source_label=cand_str)
                except RuntimeError as abi_err:
                    abi_errors.append(str(abi_err))

    if abi_errors:
        raise RuntimeError("; ".join(abi_errors))

    # Fallback to system path lookup using standard OS utilities
    res = ctypeUtilFindLibrary(lib_name)
    resolved_sys = res or lib_name
    return _verify_candidate_abi(candidate_lib=ctypesCDLL(resolved_sys), source_label=str(resolved_sys))


# -----------------------------------------------------------------------------------------------

try:
    lib = _load_lib()
except Exception as err:
    LAST_LOAD_ERROR = str(err)
    sysStderr.write(f"unilog.lib_loader : failed to load libunilog ({err})\n")
    lib = None

# -----------------------------------------------------------------------------------------------

# Shared Bridge Callbacks & Pointer Types matching libunilog.h typedefs
CALLBACK_TYPE = ctypesCFUNCTYPE(None, ctypesCCharP)
CALLBACK_EX_TYPE = ctypesCFUNCTYPE(None, ctypesCSizeT, ctypesCCharP)
C_INT_PTR = ctypesPOINTER(ctypesCInt)

if lib:
    # ABI Contract Verification
    lib.UniLog_GetABIVersion.argtypes = []
    lib.UniLog_GetABIVersion.restype = ctypesCInt

    # Initialization & Lifecycle
    lib.UniLog_Init.argtypes = [
        ctypesCCharP, ctypesCCharP, ctypesCCharP,
        ctypesCInt, ctypesCInt, ctypesCSizeT,
    ]
    lib.UniLog_Init.restype = ctypesCSizeT
    lib.UniLog_Close.argtypes = [ctypesCSizeT]
    lib.UniLog_Close.restype = None
    lib.UniLog_FreeString.argtypes = [ctypesCVoidP]
    lib.UniLog_FreeString.restype = None

    # Logging, Atomic Level Pointer & Flush Interface
    lib.UniLog_LogWithMetadata.argtypes = [
        ctypesCSizeT, ctypesCLonglong, ctypesCCharP,
        ctypesCCharP, ctypesCCharP, ctypesCCharP, ctypesCCharP,
    ]
    lib.UniLog_LogWithMetadata.restype = None
    lib.UniLog_GetLevelPtr.argtypes = [ctypesCSizeT]
    lib.UniLog_GetLevelPtr.restype = C_INT_PTR
    lib.UniLog_SetLevel.argtypes = [ctypesCSizeT, ctypesCLonglong]
    lib.UniLog_SetLevel.restype = None
    lib.UniLog_GetLevel.argtypes = [ctypesCSizeT]
    lib.UniLog_GetLevel.restype = ctypesCLonglong
    lib.UniLog_Flush.argtypes = [ctypesCSizeT]
    lib.UniLog_Flush.restype = None
    lib.UniLog_FlushEx.argtypes = [ctypesCSizeT]
    lib.UniLog_FlushEx.restype = ctypesCInt

    # Metadata Interface
    lib.UniLog_AddMetadata.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP]
    lib.UniLog_AddMetadata.restype = None
    lib.UniLog_SetMetadata.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.UniLog_SetMetadata.restype = None

    # Configuration & Callback Interface (Native UniLog)
    lib.UniLog_Config_Get.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP]
    lib.UniLog_Config_Get.restype = ctypesCVoidP
    lib.UniLog_Config_GetInto.argtypes = [
        ctypesCSizeT, ctypesCCharP, ctypesCCharP,
        ctypesCVoidP, ctypesCSizeT, ctypesCVoidP,
    ]
    lib.UniLog_Config_GetInto.restype = ctypesCInt
    lib.UniLog_Config_Set.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP]
    lib.UniLog_Config_Set.restype = None
    lib.UniLog_Config_SetEx.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP]
    lib.UniLog_Config_SetEx.restype = ctypesCInt
    lib.UniLog_OnConfigUpdate.argtypes = [ctypesCSizeT, CALLBACK_TYPE]
    lib.UniLog_OnConfigUpdate.restype = None
    lib.UniLog_OnConfigUpdateEx.argtypes = [ctypesCSizeT, CALLBACK_EX_TYPE]
    lib.UniLog_OnConfigUpdateEx.restype = ctypesCInt
    lib.UniLog_RegisterNotifCallback.argtypes = [ctypesCSizeT, CALLBACK_TYPE]
    lib.UniLog_RegisterNotifCallback.restype = None
    lib.UniLog_RegisterNotifCallbackEx.argtypes = [ctypesCSizeT, CALLBACK_EX_TYPE]
    lib.UniLog_RegisterNotifCallbackEx.restype = ctypesCInt

    # EMBEDDED DISTCONF C ABI v1 COMPATIBILITY LAYER (Single-Runtime ADR-002 / ADR-006)
    lib.DistConf_GetABIVersion.argtypes = []
    lib.DistConf_GetABIVersion.restype = ctypesCInt
    lib.DistConf_FreeString.argtypes = [ctypesCVoidP]
    lib.DistConf_FreeString.restype = None
    lib.DistConf_New.argtypes = [ctypesCCharP]
    lib.DistConf_New.restype = ctypesCSizeT
    lib.DistConf_Close.argtypes = [ctypesCSizeT]
    lib.DistConf_Close.restype = None
    lib.DistConf_Get.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP]
    lib.DistConf_Get.restype = ctypesCVoidP
    lib.DistConf_Set.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP]
    lib.DistConf_Set.restype = ctypesCLonglong
    lib.DistConf_Sync.argtypes = [ctypesCSizeT]
    lib.DistConf_Sync.restype = ctypesCLonglong
    lib.DistConf_GetAddress.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_GetAddress.restype = ctypesCVoidP
    lib.DistConf_GetGRPCAddress.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_GetGRPCAddress.restype = ctypesCVoidP
    lib.DistConf_GetRESTAddress.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_GetRESTAddress.restype = ctypesCVoidP
    lib.DistConf_GetCapability.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_GetCapability.restype = ctypesCVoidP
    lib.DistConf_GetFullConfig.argtypes = [ctypesCSizeT]
    lib.DistConf_GetFullConfig.restype = ctypesCVoidP
    lib.DistConf_GetLastError.argtypes = []
    lib.DistConf_GetLastError.restype = ctypesCCharP
    lib.DistConf_GetLastErrorCode.argtypes = []
    lib.DistConf_GetLastErrorCode.restype = ctypesCLonglong
    lib.DistConf_Decrypt.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_Decrypt.restype = ctypesCVoidP
    lib.DistConf_IsValid.argtypes = [ctypesCSizeT]
    lib.DistConf_IsValid.restype = ctypesCLonglong
    lib.DistConf_ApplyFileOverride.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_ApplyFileOverride.restype = ctypesCVoidP
    lib.DistConf_ValidateMandatoryServices.argtypes = [ctypesCSizeT]
    lib.DistConf_ValidateMandatoryServices.restype = ctypesCLonglong
    lib.DistConf_ShareConfig.argtypes = [ctypesCSizeT, ctypesCCharP]
    lib.DistConf_ShareConfig.restype = ctypesCLonglong
    lib.DistConf_OnLiveConfUpdate.argtypes = [ctypesCSizeT, CALLBACK_EX_TYPE]
    lib.DistConf_OnLiveConfUpdate.restype = None
    lib.DistConf_OnRegistryUpdate.argtypes = [ctypesCSizeT, CALLBACK_EX_TYPE]
    lib.DistConf_OnRegistryUpdate.restype = None
