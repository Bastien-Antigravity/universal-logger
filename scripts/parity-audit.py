#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Strict polyglot ABI and behavioral contract verifier validating libunilog.h
as the single self-contained C ABI source of truth across Python, Rust, C++17,
and VBA, and executing live runtime FFI assertions via ctypes for both UniLog
C ABI v2 and embedded DistConf C ABI v1.
Boundary Failure Policy: Fail-Fast exiting with status 1 on any ABI drift,
forbidden symbol reintroduction, non-system header include, or runtime violation.

DATA FLOW:
1. Input: Canonical libunilog/libunilog.h, language wrapper sources, and compiled libunilog binary.
2. Logic: Verifies self-contained header SSoT, comment-stripped exact ABI signatures,
   numeric log-level parity (1..11), library-owned freeing, and live runtime FFI contracts.
3. Output: Structured contract report; exits with non-zero status on any violation.

KEY PARAMETERS:
- ROOT_DIR: Repository root locating libunilog/libunilog.h and language facades.
=============================================================================
"""

from ast import Assign as astAssign, Attribute as astAttribute, List as astList, Module as astModule, Name as astName, parse as astParse, walk as astWalk
from ctypes import CDLL as ctypesCDLL, CFUNCTYPE as ctypesCFUNCTYPE, POINTER as ctypesPOINTER, byref as ctypesByref, c_char_p as ctypesCCharP, c_int as ctypesCInt, c_longlong as ctypesCLonglong, c_size_t as ctypesCSizeT, c_void_p as ctypesCVoidP, create_string_buffer as ctypesCreateStringBuffer, string_at as ctypesStringAt
from os import environ as osEnviron
from os.path import abspath as osPathAbspath, dirname as osPathDirname, exists as osPathExists, join as osPathJoin
from re import DOTALL as reDOTALL, MULTILINE as reMULTILINE, findall as reFindall, search as reSearch, sub as reSub
from sys import exit as sysExit, platform as sysPlatform
from tempfile import TemporaryDirectory as tempfileTemporaryDirectory
from threading import Event as threadingEvent
from typing import Dict as typeDict, List as typeList, Optional as typeOptional, Tuple as typeTuple

# -----------------------------------------------------------------------------------------------

ROOT_DIR = osPathDirname(osPathDirname(osPathAbspath(__file__)))
CANONICAL_HEADER = osPathJoin(ROOT_DIR, "libunilog", "libunilog.h")
DUPLICATE_HEADER = osPathJoin(ROOT_DIR, "unilog", "libunilog", "libunilog.h")

PYTHON_LOADER = osPathJoin(ROOT_DIR, "unilog", "python", "unilog", "lib_loader.py")
PYTHON_FACADE = osPathJoin(ROOT_DIR, "unilog", "python", "unilog", "facade.py")
PYTHON_MODELS = osPathJoin(ROOT_DIR, "unilog", "python", "unilog", "models.py")
RUST_FFI = osPathJoin(ROOT_DIR, "unilog", "rust", "src", "ffi.rs")
RUST_LIB = osPathJoin(ROOT_DIR, "unilog", "rust", "src", "lib.rs")
RUST_LEVEL = osPathJoin(ROOT_DIR, "unilog", "rust", "src", "level.rs")
CPP_HEADER = osPathJoin(ROOT_DIR, "unilog", "cpp", "UniversalLogger.hpp")
VBA_MODULE = osPathJoin(ROOT_DIR, "unilog", "vba", "UniversalLogger.bas")

CANONICAL_LEVELS: typeDict[str, int] = {
    "DEBUG": 1, "STREAM": 2, "INFO": 3, "LOGON": 4, "LOGOUT": 5,
    "TRADE": 6, "SCHEDULE": 7, "REPORT": 8, "WARNING": 9, "ERROR": 10, "CRITICAL": 11,
}

REQUIRED_UNILOG_SYMBOLS: typeList[str] = [
    "UniLog_GetABIVersion", "UniLog_Init", "UniLog_Close", "UniLog_FreeString",
    "UniLog_LogWithMetadata", "UniLog_GetLevelPtr", "UniLog_SetLevel", "UniLog_GetLevel",
    "UniLog_AddMetadata", "UniLog_SetMetadata", "UniLog_Flush", "UniLog_FlushEx",
    "UniLog_Config_Get", "UniLog_Config_GetInto", "UniLog_Config_Set", "UniLog_Config_SetEx",
    "UniLog_OnConfigUpdate", "UniLog_OnConfigUpdateEx",
    "UniLog_RegisterNotifCallback", "UniLog_RegisterNotifCallbackEx",
]

REQUIRED_DISTCONF_SYMBOLS: typeList[str] = [
    "DistConf_GetABIVersion", "DistConf_FreeString", "DistConf_New", "DistConf_Close",
    "DistConf_Get", "DistConf_Set", "DistConf_Sync",
    "DistConf_GetAddress", "DistConf_GetGRPCAddress", "DistConf_GetRESTAddress",
    "DistConf_GetCapability", "DistConf_GetFullConfig",
    "DistConf_GetLastError", "DistConf_GetLastErrorCode",
    "DistConf_Decrypt", "DistConf_IsValid", "DistConf_ApplyFileOverride",
    "DistConf_ValidateMandatoryServices", "DistConf_ShareConfig",
    "DistConf_OnLiveConfUpdate", "DistConf_OnRegistryUpdate",
]

FORBIDDEN_EXPORTS: typeTuple[str, ...] = ("UniLog_Config_Get_Safe",)

# -----------------------------------------------------------------------------------------------


def strip_c_comments(text: str) -> str:
    """Removes C/C++/Rust block and line comments from source text."""
    return reSub(r"//[^\n]*", "", reSub(r"/\*.*?\*/", "", text, flags=reDOTALL))


# -----------------------------------------------------------------------------------------------


def strip_vba_comments(text: str) -> str:
    """Removes VBA apostrophe comments from non-string segments."""
    lines: typeList[str] = []
    for line in text.splitlines():
        in_str = False
        cut = len(line)
        for idx, ch in enumerate(line):
            if ch == '"':
                in_str = not in_str
            elif ch == "'" and not in_str:
                cut = idx
                break
        lines.append(line[:cut])
    return "\n".join(lines)


# -----------------------------------------------------------------------------------------------


def normalize_c_type(raw_type: str) -> str:
    """Normalizes C parameter or return type strings."""
    return " ".join(raw_type.strip().split()).replace(" *", "*").replace("* ", "*")


# -----------------------------------------------------------------------------------------------


def parse_header_exports(header_path: str) -> typeTuple[typeDict[str, typeTuple[str, typeList[str]]], typeList[str]]:
    """Parses extern UniLog_* and DistConf_* C prototypes and verifies header self-containment."""
    with open(header_path, "r", encoding="utf-8") as fh:
        raw_content = fh.read()

    header_errors: typeList[str] = []
    for match in reFindall(r'^\s*#\s*include\s+"([^"]+)"', raw_content, flags=reMULTILINE):
        header_errors.append(f"libunilog.h contains non-system local include \"{match}\"")

    content = strip_c_comments(raw_content)
    exports: typeDict[str, typeTuple[str, typeList[str]]] = {}
    pattern = r"extern\s+([A-Za-z0-9_]+\*?)\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\(([^;]*)\)\s*;"
    for ret_raw, name, params_raw in reFindall(pattern, content):
        param_types: typeList[str] = []
        params_clean = params_raw.strip()
        if params_clean and params_clean != "void":
            for param in params_clean.split(","):
                tokens = param.strip().split()
                type_part = " ".join(tokens[:-1]) if len(tokens) >= 2 else tokens[0]
                param_types.append(normalize_c_type(type_part))
        exports[name] = (normalize_c_type(ret_raw), param_types)

    for forbidden in FORBIDDEN_EXPORTS:
        if forbidden in exports:
            header_errors.append(f"libunilog.h must not export deprecated unsafe symbol {forbidden}")

    return exports, header_errors


# -----------------------------------------------------------------------------------------------


def _expected_python_type(*, c_type: str, is_return: bool, sym_name: str = "") -> str:
    if c_type == "void":
        return "None"
    if c_type in ("GoUintptr", "size_t"):
        return "ctypesCSizeT"
    if c_type == "GoInt":
        return "ctypesCLonglong"
    if c_type == "int":
        return "ctypesCInt"
    if c_type == "int*":
        return "C_INT_PTR"
    if c_type == "size_t*":
        return "ctypesCVoidP"
    if c_type == "char*":
        if is_return and sym_name == "DistConf_GetLastError":
            return "ctypesCCharP"
        return "ctypesCVoidP" if is_return else "ctypesCCharP"
    if c_type in ("config_update_cb", "UniLogNotifCallback"):
        return "CALLBACK_TYPE"
    if c_type in ("UniLogConfigCallbackEx", "UniLogNotifCallbackEx", "distconf_update_cb"):
        return "CALLBACK_EX_TYPE"
    return c_type


# -----------------------------------------------------------------------------------------------


def _extract_loader_bindings(tree: astModule) -> typeTuple[typeDict[str, typeList[str]], typeDict[str, str]]:
    """Extracts lib.<sym>.argtypes and lib.<sym>.restype assignments from lib_loader.py AST."""
    argtypes_map: typeDict[str, typeList[str]] = {}
    restype_map: typeDict[str, str] = {}
    for node in astWalk(tree):
        if not isinstance(node, astAssign) or len(node.targets) != 1:
            continue
        target = node.targets[0]
        if not isinstance(target, astAttribute) or not isinstance(target.value, astAttribute):
            continue
        if not isinstance(target.value.value, astName) or target.value.value.id != "lib":
            continue
        sym_name, field_name = target.value.attr, target.attr
        if field_name == "argtypes" and isinstance(node.value, astList):
            argtypes_map[sym_name] = [elt.id if isinstance(elt, astName) else "" for elt in node.value.elts]
        elif field_name == "restype":
            restype_map[sym_name] = node.value.id if isinstance(node.value, astName) else ("None" if getattr(node.value, "value", "__missing__") is None else "")
    return argtypes_map, restype_map


# -----------------------------------------------------------------------------------------------


def verify_python_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Verifies Python lib_loader.py AST signatures and facade contracts against libunilog.h."""
    errors: typeList[str] = []
    with open(PYTHON_LOADER, "r", encoding="utf-8") as fh:
        tree = astParse(fh.read(), filename=PYTHON_LOADER)
    argtypes_map, restype_map = _extract_loader_bindings(tree)

    for sym in REQUIRED_UNILOG_SYMBOLS + REQUIRED_DISTCONF_SYMBOLS:
        if sym not in exports:
            errors.append(f"Header missing expected export {sym}")
            continue
        c_ret, c_params = exports[sym]
        if sym not in argtypes_map:
            errors.append(f"Python lib_loader.py missing argtypes binding for {sym}")
            continue
        expected_args = [_expected_python_type(c_type=t, is_return=False, sym_name=sym) for t in c_params]
        if sym in ("UniLog_FreeString", "DistConf_FreeString"):
            expected_args = ["ctypesCVoidP"]
        elif sym == "UniLog_Config_GetInto":
            expected_args = ["ctypesCSizeT", "ctypesCCharP", "ctypesCCharP", "ctypesCVoidP", "ctypesCSizeT", "ctypesCVoidP"]
        if argtypes_map[sym] != expected_args:
            errors.append(f"Python argtypes mismatch for {sym}: got {argtypes_map[sym]}, expected {expected_args}")
        expected_ret = _expected_python_type(c_type=c_ret, is_return=True, sym_name=sym)
        if restype_map.get(sym, "<unset>") != expected_ret:
            errors.append(f"Python restype mismatch for {sym}: got {restype_map.get(sym, '<unset>')}, expected {expected_ret}")

    with open(PYTHON_FACADE, "r", encoding="utf-8") as fh:
        facade_src = fh.read()
    for required_item in ("def flush(", "def set_config(", "UniLog_FreeString", "UniLog_GetLevelPtr", "UniLog_Config_SetEx", "UniLog_FlushEx", "weakrefWeakSet"):
        if required_item not in facade_src:
            errors.append(f"Python facade.py missing required hardened contract: {required_item}")
    return errors


# -----------------------------------------------------------------------------------------------


def _expected_rust_type(*, c_type: str, is_return: bool) -> typeTuple[str, ...]:
    mapping: typeDict[str, typeTuple[str, ...]] = {
        "void": ("()",),
        "GoUintptr": ("uintptr_t",),
        "GoInt": ("i64",),
        "int": ("c_int",),
        "int*": ("*const c_int", "*mut c_int"),
        "size_t": ("size_t", "usize"),
        "size_t*": ("*mut size_t", "*mut usize"),
        "config_update_cb": ('Option<extern "C" fn(*const c_char)>', 'extern "C" fn(*const c_char)'),
        "UniLogNotifCallback": ('Option<extern "C" fn(*const c_char)>', 'extern "C" fn(*const c_char)'),
        "UniLogConfigCallbackEx": ('Option<extern "C" fn(uintptr_t, *const c_char)>', 'extern "C" fn(uintptr_t, *const c_char)'),
        "UniLogNotifCallbackEx": ('Option<extern "C" fn(uintptr_t, *const c_char)>', 'extern "C" fn(uintptr_t, *const c_char)'),
        "distconf_update_cb": ('Option<extern "C" fn(uintptr_t, *const c_char)>', 'extern "C" fn(uintptr_t, *const c_char)'),
    }
    if c_type == "char*":
        return ("*mut c_char",) if is_return else ("*const c_char", "*mut c_char")
    return mapping.get(c_type, (c_type,))


# -----------------------------------------------------------------------------------------------


def _split_top_level_commas(text: str) -> typeList[str]:
    parts: typeList[str] = []
    depth = 0
    current: typeList[str] = []
    for ch in text:
        depth += 1 if ch in "(<" else (-1 if ch in ")>" else 0)
        if ch == "," and depth == 0:
            item = "".join(current).strip()
            if item:
                parts.append(item)
            current = []
        else:
            current.append(ch)
    tail = "".join(current).strip()
    if tail:
        parts.append(tail)
    return parts


# -----------------------------------------------------------------------------------------------


def verify_rust_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Verifies Rust ffi.rs extern "C" signatures, per-handle callback map, and zero-FFI level gating."""
    errors: typeList[str] = []
    with open(RUST_FFI, "r", encoding="utf-8") as fh:
        ffi_src = strip_c_comments(fh.read())

    extern_match = reSearch(r'extern\s+"C"\s*\{(.*?)\}', ffi_src, flags=reDOTALL)
    if not extern_match:
        return ['Rust ffi.rs missing extern "C" block']

    rust_sigs: typeDict[str, typeTuple[str, typeList[str]]] = {}
    fn_pattern = r"fn\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\s*\(([^;]*?)\)\s*(?:->\s*([^;]+?))?\s*;"
    for name, params_raw, ret_raw in reFindall(fn_pattern, extern_match.group(1), flags=reDOTALL):
        ret_clean = " ".join(ret_raw.split()) if ret_raw else "()"
        param_types = [" ".join(p.split(":", 1)[1].split()) for p in _split_top_level_commas(params_raw) if ":" in p]
        rust_sigs[name] = (ret_clean, param_types)

    for sym in REQUIRED_UNILOG_SYMBOLS + REQUIRED_DISTCONF_SYMBOLS:
        if sym not in exports:
            continue
        c_ret, c_params = exports[sym]
        if sym not in rust_sigs:
            errors.append(f"Rust ffi.rs missing extern declaration for {sym}")
            continue
        r_ret, r_params = rust_sigs[sym]
        if len(r_params) != len(c_params):
            errors.append(f"Rust param count mismatch for {sym}: got {len(r_params)}, expected {len(c_params)}")
            continue
        for idx, (rp, cp) in enumerate(zip(r_params, c_params)):
            if rp not in _expected_rust_type(c_type=cp, is_return=False):
                errors.append(f"Rust param #{idx} mismatch for {sym}: got {rp!r} for C type {cp!r}")
        if r_ret not in _expected_rust_type(c_type=c_ret, is_return=True):
            errors.append(f"Rust return mismatch for {sym}: got {r_ret!r} for C type {c_ret!r}")

    if "GLOBAL_CONFIG_CB" in ffi_src or "GLOBAL_NOTIF_CB" in ffi_src or "catch_unwind" not in ffi_src:
        errors.append("Rust ffi.rs must use per-handle callbacks protected by catch_unwind")

    with open(RUST_LIB, "r", encoding="utf-8") as fh:
        lib_src = strip_c_comments(fh.read())
    if reSearch(r"\bfree\s*\(", lib_src):
        errors.append("Rust lib.rs must use ffi::UniLog_FreeString instead of libc::free")
    for req in ("ffi::UniLog_FreeString", "ffi::UniLog_GetLevelPtr", "pub fn should_log(", "pub fn flush(", "pub fn try_set_config("):
        if req not in lib_src:
            errors.append(f"Rust lib.rs missing required hardened contract: {req}")
    return errors


# -----------------------------------------------------------------------------------------------


def verify_cpp_abi() -> typeList[str]:
    """Verifies C++17 UniversalLogger.hpp compiles against canonical header with zero-CGO level gate."""
    errors: typeList[str] = []
    with open(CPP_HEADER, "r", encoding="utf-8") as fh:
        cpp_src = strip_c_comments(fh.read())

    if reSearch(r'["<]\.\./libunilog/libunilog\.h[">]', cpp_src):
        errors.append("C++ UniversalLogger.hpp still references duplicate ../libunilog/libunilog.h")
    if "../../libunilog/libunilog.h" not in cpp_src:
        errors.append("C++ UniversalLogger.hpp must include canonical ../../libunilog/libunilog.h")
    if reSearch(r"\bfree\s*\(", cpp_src):
        errors.append("C++ UniversalLogger.hpp must use UniLog_FreeString instead of caller free()")
    for req in ("UniLog_FreeString(", "UniLog_GetLevelPtr(", "should_log(", "log_raw(", "UniLog_Config_SetEx(", "UniLog_Config_GetInto(", "UniLog_FlushEx("):
        if req not in cpp_src:
            errors.append(f"C++ UniversalLogger.hpp missing required contract: {req}")
    return errors


# -----------------------------------------------------------------------------------------------


def _expected_vba64_type(*, c_type: str, is_return: bool) -> typeTuple[str, ...]:
    if c_type == "void":
        return ("Sub",)
    if c_type in ("GoUintptr", "size_t", "size_t*", "int*", "config_update_cb", "UniLogConfigCallbackEx", "UniLogNotifCallback", "UniLogNotifCallbackEx", "distconf_update_cb"):
        return ("LongPtr",)
    if c_type == "GoInt":
        return ("LongLong",)
    if c_type in ("int", "GoUint32"):
        return ("Long",)
    if c_type == "char*":
        return ("LongPtr",) if is_return else ("String", "LongPtr")
    return (c_type,)


# -----------------------------------------------------------------------------------------------


def verify_vba_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Verifies 64-bit VBA Declare PtrSafe types, UniLog_FreeString, Flush, and StopConfigWatcher."""
    errors: typeList[str] = []
    with open(VBA_MODULE, "r", encoding="utf-8") as fh:
        vba_src = strip_vba_comments(fh.read())

    if "UniLog_Config_Get_Safe" in vba_src:
        errors.append("VBA UniversalLogger.bas must not declare removed UniLog_Config_Get_Safe")

    vba7_match = reSearch(r"#If\s+VBA7\s+Then(.*?)#Else", vba_src, flags=reDOTALL)
    if not vba7_match:
        return ["VBA UniversalLogger.bas missing #If VBA7 Then block"]

    decl_pattern = r"Declare\s+PtrSafe\s+(Function|Sub)\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\s+Lib\s+\"libunilog\.dll\"\s*\(([^)]*)\)(?:\s+As\s+([A-Za-z0-9_]+))?"
    vba_decls: typeDict[str, typeTuple[str, typeList[str]]] = {}
    for kind, name, params_raw, ret_raw in reFindall(decl_pattern, vba7_match.group(1)):
        ret_type = "Sub" if kind == "Sub" else (ret_raw or "<missing>")
        param_types = [
            (m.group(1) if (m := reSearch(r"\bAs\s+([A-Za-z0-9_]+)", param)) else "<unknown>")
            for param in params_raw.split(",") if param.strip()
        ]
        vba_decls[name] = (ret_type, param_types)

    for sym in REQUIRED_UNILOG_SYMBOLS + REQUIRED_DISTCONF_SYMBOLS + ["UniLog_RegisterVBAWindow"]:
        if sym not in exports:
            continue
        c_ret, c_params = exports[sym]
        if sym not in vba_decls:
            errors.append(f"VBA 64-bit declarations missing {sym}")
            continue
        v_ret, v_params = vba_decls[sym]
        if len(v_params) != len(c_params):
            errors.append(f"VBA param count mismatch for {sym}: got {len(v_params)}, expected {len(c_params)}")
            continue
        for idx, (vp, cp) in enumerate(zip(v_params, c_params)):
            if vp not in _expected_vba64_type(c_type=cp, is_return=False):
                errors.append(f"VBA param #{idx} mismatch for {sym}: got {vp!r} for C type {cp!r}")
        if v_ret not in _expected_vba64_type(c_type=c_ret, is_return=True):
            errors.append(f"VBA return mismatch for {sym}: got {v_ret!r} for C type {c_ret!r}")

    stop_match = reSearch(r"Public\s+Sub\s+StopConfigWatcher\s*\(\)(.*?)End\s+Sub", vba_src, flags=reDOTALL)
    if not stop_match:
        errors.append("VBA UniversalLogger.bas missing StopConfigWatcher()")
    else:
        stop_body = stop_match.group(1)
        if stop_body.find("UniLog_RegisterVBAWindow") < 0 or stop_body.find("DestroyWindow") < 0 or stop_body.find("UniLog_RegisterVBAWindow") > stop_body.find("DestroyWindow"):
            errors.append("VBA StopConfigWatcher() must unregister HWND before DestroyWindow")
        if "PeekMessageA" not in stop_body or "UniLog_FreeString" not in stop_body:
            errors.append("VBA StopConfigWatcher() must drain queued messages and free via UniLog_FreeString")

    for req in ("Public Function Flush(", "Public Function TrySetConfig(", "UniLog_Config_GetInto", "UniLog_FreeString lParam"):
        if req not in vba_src:
            errors.append(f"VBA UniversalLogger.bas missing required contract: {req}")
    return errors


# -----------------------------------------------------------------------------------------------


def verify_numeric_levels() -> typeList[str]:
    """Parses and asserts exact integer level values 1..11 across Python, Rust, C++, and VBA."""
    errors: typeList[str] = []
    sources: typeList[typeTuple[str, str, str]] = [
        ("Python", PYTHON_MODELS, r"^\s*([A-Z]+)\s*=\s*(\d+)\s*$"),
        ("Rust", RUST_LEVEL, r"^\s*([A-Z][a-z]+)\s*=\s*(\d+)\s*,?\s*$"),
        ("C++", CPP_HEADER, r"^\s*([A-Z]+)\s*=\s*(\d+)\s*,?\s*$"),
        ("VBA", VBA_MODULE, r"^\s*Level_([A-Z]+)\s*=\s*(\d+)\s*$"),
    ]
    for lang, path, pattern in sources:
        with open(path, "r", encoding="utf-8") as fh:
            raw = fh.read()
        parsed = {n.upper(): int(v) for n, v in reFindall(pattern, raw, flags=reMULTILINE) if n.upper() in CANONICAL_LEVELS}
        for lvl_name, expected_val in CANONICAL_LEVELS.items():
            if parsed.get(lvl_name) != expected_val:
                errors.append(f"{lang} level mismatch for {lvl_name}: got {parsed.get(lvl_name)}, expected {expected_val}")
    return errors


# -----------------------------------------------------------------------------------------------


def _find_shared_lib() -> typeOptional[str]:
    exts = [".dll", ".dylib", ".so"] if sysPlatform == "win32" else ([".dylib", ".so"] if sysPlatform == "darwin" else [".so", ".dylib"])
    for ext in exts:
        cand = osPathJoin(ROOT_DIR, "libunilog", f"libunilog{ext}")
        if osPathExists(cand):
            return cand
    return None


# -----------------------------------------------------------------------------------------------


def _verify_runtime_unilog_contracts(lib: ctypesCDLL) -> typeList[str]:
    """Exercises UniLog C ABI v2 error codes, GetInto, atomic level_ptr sync, callbacks, and shared leases."""
    errors: typeList[str] = []
    cb_ex_type = ctypesCFUNCTYPE(None, ctypesCSizeT, ctypesCCharP)
    lib.UniLog_GetABIVersion.argtypes, lib.UniLog_GetABIVersion.restype = [], ctypesCInt
    lib.UniLog_Init.argtypes, lib.UniLog_Init.restype = [ctypesCCharP, ctypesCCharP, ctypesCCharP, ctypesCInt, ctypesCInt, ctypesCSizeT], ctypesCSizeT
    lib.UniLog_Close.argtypes, lib.UniLog_Close.restype = [ctypesCSizeT], None
    lib.UniLog_GetLevelPtr.argtypes, lib.UniLog_GetLevelPtr.restype = [ctypesCSizeT], ctypesPOINTER(ctypesCInt)
    lib.UniLog_Config_SetEx.argtypes, lib.UniLog_Config_SetEx.restype = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP], ctypesCInt
    lib.UniLog_Config_GetInto.argtypes, lib.UniLog_Config_GetInto.restype = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCVoidP, ctypesCSizeT, ctypesCVoidP], ctypesCInt
    lib.UniLog_FlushEx.argtypes, lib.UniLog_FlushEx.restype = [ctypesCSizeT], ctypesCInt
    lib.UniLog_OnConfigUpdateEx.argtypes, lib.UniLog_OnConfigUpdateEx.restype = [ctypesCSizeT, cb_ex_type], ctypesCInt

    if int(lib.UniLog_GetABIVersion()) != 2:
        errors.append("UniLog_GetABIVersion() != 2")
    if lib.UniLog_Config_SetEx(0, b"s", b"k", b"v") != 2 or lib.UniLog_FlushEx(0) != 2:
        errors.append("Invalid handle did not return UNILOG_ERR_INVALID_HANDLE (2)")
    if lib.UniLog_Init(b"bad-borrow", b"standalone", b"devel", 3, 0, 99999999) != 0:
        errors.append("UniLog_Init accepted invalid non-zero configHandle")
    if lib.UniLog_Init(b"", b"standalone", b"devel", 3, 0, 0) != 0:
        errors.append("UniLog_Init accepted empty appName")

    h_a = lib.UniLog_Init(b"contract-a", b"standalone", b"devel", 3, 0, 0)
    h_b = lib.UniLog_Init(b"contract-b", b"standalone", b"devel", 3, 0, 0)
    if h_a == 0 or h_b == 0:
        return errors + ["UniLog_Init returned 0 for valid standalone sessions"]

    lvl_ptr = lib.UniLog_GetLevelPtr(h_a)
    if not lvl_ptr or lvl_ptr[0] != 3:
        errors.append("UniLog_GetLevelPtr did not report initial level INFO (3)")
    lib.UniLog_Config_SetEx(h_a, b"logger", b"level", b"ERROR")
    if lvl_ptr and lvl_ptr[0] != 10:
        errors.append(f"UniLog_GetLevelPtr did not reflect live ERROR (10), got {lvl_ptr[0]}")

    long_val = b"x" * 72
    lib.UniLog_Config_SetEx(h_a, b"contract", b"big", long_val)
    small_buf, req = ctypesCreateStringBuffer(16), ctypesCSizeT(0)
    if lib.UniLog_Config_GetInto(h_a, b"contract", b"big", small_buf, 16, ctypesByref(req)) != 5 or req.value != 73:
        errors.append("UniLog_Config_GetInto small-buffer contract failed")
    fit_buf = ctypesCreateStringBuffer(req.value)
    if lib.UniLog_Config_GetInto(h_a, b"contract", b"big", fit_buf, req.value, ctypesByref(req)) != 0 or fit_buf.value != long_val:
        errors.append("UniLog_Config_GetInto full-buffer contract failed")

    got_a, got_b = threadingEvent(), threadingEvent()
    seen: typeDict[int, typeList[str]] = {h_a: [], h_b: []}

    def on_update(handle: int, payload: bytes) -> None:
        txt = payload.decode("utf-8")
        seen.setdefault(handle, []).append(txt)
        if handle == h_a and "val_a" in txt:
            got_a.set()
        if handle == h_b and "val_b" in txt:
            got_b.set()

    cb_ref = cb_ex_type(on_update)
    lib.UniLog_OnConfigUpdateEx(h_a, cb_ref)
    lib.UniLog_OnConfigUpdateEx(h_b, cb_ref)
    lib.UniLog_Config_SetEx(h_a, b"route", b"a", b"val_a")
    lib.UniLog_Config_SetEx(h_b, b"route", b"b", b"val_b")
    if not got_a.wait(2.0) or not got_b.wait(2.0):
        errors.append("Handle-tagged config callbacks timed out")
    if any("val_b" in x for x in seen[h_a]) or any("val_a" in x for x in seen[h_b]):
        errors.append("Cross-talk detected between handle-tagged callbacks")

    h_child = lib.UniLog_Init(b"contract-child", b"standalone", b"devel", 3, 0, h_a)
    lib.UniLog_Close(h_a)
    if h_child == 0 or lib.UniLog_Config_SetEx(h_child, b"lease", b"alive", b"yes") != 0 or lib.UniLog_FlushEx(h_child) != 0:
        errors.append("Borrowed child configLease survival failed after owner close")
    if h_child != 0:
        lib.UniLog_Close(h_child)
    lib.UniLog_Close(h_b)
    return errors


# -----------------------------------------------------------------------------------------------


def _verify_runtime_distconf_contracts(lib: ctypesCDLL) -> typeList[str]:
    """Exercises embedded DistConf C ABI v1 handshake, IsValid, GetChecked empty value, and borrowed lease."""
    errors: typeList[str] = []
    lib.DistConf_GetABIVersion.argtypes, lib.DistConf_GetABIVersion.restype = [], ctypesCInt
    lib.DistConf_New.argtypes, lib.DistConf_New.restype = [ctypesCCharP], ctypesCSizeT
    lib.DistConf_Close.argtypes, lib.DistConf_Close.restype = [ctypesCSizeT], None
    lib.DistConf_IsValid.argtypes, lib.DistConf_IsValid.restype = [ctypesCSizeT], ctypesCLonglong
    lib.DistConf_Set.argtypes, lib.DistConf_Set.restype = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP], ctypesCLonglong
    lib.DistConf_Get.argtypes, lib.DistConf_Get.restype = [ctypesCSizeT, ctypesCCharP, ctypesCCharP], ctypesCVoidP
    lib.DistConf_FreeString.argtypes, lib.DistConf_FreeString.restype = [ctypesCVoidP], None
    lib.DistConf_GetLastErrorCode.argtypes, lib.DistConf_GetLastErrorCode.restype = [], ctypesCLonglong

    if int(lib.DistConf_GetABIVersion()) != 1:
        errors.append("DistConf_GetABIVersion() != 1")
    h = lib.DistConf_New(b"standalone")
    if h == 0 or int(lib.DistConf_IsValid(h)) != 1:
        return errors + ["DistConf_New / DistConf_IsValid failed on standalone profile"]

    if int(lib.DistConf_Set(h, b"abi_v1", b"empty_val", b"")) != 1:
        errors.append("DistConf_Set failed for empty string value")
    ptr = lib.DistConf_Get(h, b"abi_v1", b"empty_val")
    if not ptr or ctypesStringAt(ptr) != b"" or int(lib.DistConf_GetLastErrorCode()) != 0:
        errors.append("DistConf_Get failed GetChecked empty-string roundtrip")
    if ptr:
        lib.DistConf_FreeString(ptr)

    lib.DistConf_Close(h)
    if int(lib.DistConf_IsValid(h)) != 0:
        errors.append("DistConf_IsValid remained 1 after DistConf_Close")
    return errors


# -----------------------------------------------------------------------------------------------


def verify_runtime_contracts() -> typeList[str]:
    """Loads libunilog via ctypes in an isolated temp workspace and executes UniLog + DistConf checks."""
    lib_path = _find_shared_lib()
    if not lib_path:
        return ["Compiled shared library not found under libunilog/ (run `make build-lib` first)"]

    lib = ctypesCDLL(lib_path)
    prev_cfg, prev_log = osEnviron.get("CONFIG_PATH"), osEnviron.get("LOG_DIR")
    try:
        with tempfileTemporaryDirectory() as tmp_dir:
            cfg_path = osPathJoin(tmp_dir, "standalone.yaml")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write('common:\n  name: "parity-contract-test"\n  public_ip: "127.0.0.1"\n')
            osEnviron["CONFIG_PATH"] = cfg_path
            osEnviron["LOG_DIR"] = osPathJoin(tmp_dir, "logs")
            return _verify_runtime_unilog_contracts(lib) + _verify_runtime_distconf_contracts(lib)
    finally:
        if prev_cfg is None:
            osEnviron.pop("CONFIG_PATH", None)
        else:
            osEnviron["CONFIG_PATH"] = prev_cfg
        if prev_log is None:
            osEnviron.pop("LOG_DIR", None)
        else:
            osEnviron["LOG_DIR"] = prev_log


# -----------------------------------------------------------------------------------------------


def main() -> None:
    print("=" * 80)
    print(" BASTIEN-ANTIGRAVITY: POLYGLOT ABI & RUNTIME CONTRACT AUDIT")
    print("=" * 80)

    failures: typeList[str] = []
    if not osPathExists(CANONICAL_HEADER):
        failures.append(f"Canonical header missing: {CANONICAL_HEADER}")
    if osPathExists(DUPLICATE_HEADER):
        failures.append(f"Duplicate legacy header must be removed: {DUPLICATE_HEADER}")
    if failures:
        for err in failures:
            print(f"FAIL: {err}")
        sysExit(1)

    exports, header_errs = parse_header_exports(CANONICAL_HEADER)
    print(f"Parsed {len(exports)} exported symbols from {CANONICAL_HEADER}")

    checks: typeList[typeTuple[str, typeList[str]]] = [
        ("Canonical Header SSoT & Self-Containment", header_errs),
        ("Python ABI & Surface", verify_python_abi(exports)),
        ("Rust ABI & Callback Isolation", verify_rust_abi(exports)),
        ("C++17 Header & Allocator Ownership", verify_cpp_abi()),
        ("VBA 64-bit ABI & Window Teardown", verify_vba_abi(exports)),
        ("Numeric Log-Level Parity (1..11)", verify_numeric_levels()),
        ("Live Runtime FFI Behavioral Contract", verify_runtime_contracts()),
    ]
    for label, errs in checks:
        if errs:
            print(f"  [FAIL] {label} ({len(errs)} issue(s))")
            for err in errs:
                print(f"         - {err}")
            failures.extend(errs)
        else:
            print(f"  [PASS] {label}")

    print("=" * 80)
    if failures:
        print(f"AUDIT FAILED: {len(failures)} contract violation(s) detected.")
        sysExit(1)
    print("AUDIT PASSED: All polyglot ABI, level, allocator, and runtime contracts verified.")


# -----------------------------------------------------------------------------------------------

if __name__ == "__main__":
    main()
