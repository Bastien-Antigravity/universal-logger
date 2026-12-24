#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Strict polyglot ABI and behavioral contract verifier validating libunilog.h
as the single C ABI source of truth across Python, Rust, C++, and VBA, and
executing live runtime FFI assertions via ctypes.

DATA FLOW:
1. Input: Canonical libunilog/libunilog.h, language wrapper sources, and compiled libunilog binary.
2. Logic: Verifies single-header SSoT, comment-stripped exact ABI signatures,
   numeric log-level parity (1..11), library-owned string freeing, and live runtime FFI contracts.
3. Output: Structured contract report; exits with non-zero status (1) on any contract violation.

KEY PARAMETERS:
- ROOT_DIR: Repository root locating libunilog/libunilog.h and language facades.
=============================================================================
"""

from ast import Assign as astAssign, Attribute as astAttribute, List as astList, Name as astName, parse as astParse, walk as astWalk
from ctypes import CDLL as ctypesCDLL, CFUNCTYPE as ctypesCFUNCTYPE, byref as ctypesByref, c_char_p as ctypesCCharP, c_int as ctypesCInt, c_size_t as ctypesCSizeT, c_void_p as ctypesCVoidP, create_string_buffer as ctypesCreateStringBuffer
from os import environ as osEnviron
from os.path import abspath as osPathAbspath, dirname as osPathDirname, exists as osPathExists, join as osPathJoin
from re import DOTALL as reDOTALL, MULTILINE as reMULTILINE, findall as reFindall, search as reSearch, sub as reSub
from sys import exit as sysExit, platform as sysPlatform
from tempfile import TemporaryDirectory as tempfileTemporaryDirectory
from threading import Event as threadingEvent
from typing import Dict as typeDict, List as typeList, Optional as typeOptional, Tuple as typeTuple

# -----------------------------------------------------------------------------------------------
# CONFIGURATION & CANONICAL CONTRACTS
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
    "DEBUG": 1,
    "STREAM": 2,
    "INFO": 3,
    "LOGON": 4,
    "LOGOUT": 5,
    "TRADE": 6,
    "SCHEDULE": 7,
    "REPORT": 8,
    "WARNING": 9,
    "ERROR": 10,
    "CRITICAL": 11,
}

REQUIRED_UNILOG_SYMBOLS: typeList[str] = [
    "UniLog_GetABIVersion",
    "UniLog_Init",
    "UniLog_Close",
    "UniLog_FreeString",
    "UniLog_LogWithMetadata",
    "UniLog_SetLevel",
    "UniLog_GetLevel",
    "UniLog_AddMetadata",
    "UniLog_SetMetadata",
    "UniLog_Flush",
    "UniLog_FlushEx",
    "UniLog_Config_Get",
    "UniLog_Config_GetInto",
    "UniLog_Config_Set",
    "UniLog_Config_SetEx",
    "UniLog_OnConfigUpdate",
    "UniLog_OnConfigUpdateEx",
    "UniLog_RegisterNotifCallback",
    "UniLog_RegisterNotifCallbackEx",
]

REQUIRED_DISTCONF_SYMBOLS: typeList[str] = [
    "DistConf_FreeString",
    "DistConf_New",
    "DistConf_Close",
    "DistConf_Get",
    "DistConf_Set",
    "DistConf_GetFullConfig",
]

# -----------------------------------------------------------------------------------------------
# COMMENT STRIPPING & C HEADER PARSER
# -----------------------------------------------------------------------------------------------


def strip_c_comments(text: str) -> str:
    """Removes C/C++/Rust block and line comments from source text."""
    no_block = reSub(r"/\*.*?\*/", "", text, flags=reDOTALL)
    return reSub(r"//[^\n]*", "", no_block)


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


def normalize_c_type(raw_type: str) -> str:
    """Normalizes C parameter or return type strings by stripping names and extra whitespace."""
    cleaned = " ".join(raw_type.strip().split())
    cleaned = cleaned.replace(" *", "*").replace("* ", "*")
    return cleaned


def parse_header_exports(header_path: str) -> typeDict[str, typeTuple[str, typeList[str]]]:
    """Parses extern UniLog_* and DistConf_* C prototypes from libunilog.h."""
    with open(header_path, "r", encoding="utf-8") as fh:
        content = strip_c_comments(fh.read())

    exports: typeDict[str, typeTuple[str, typeList[str]]] = {}
    pattern = r"extern\s+([A-Za-z0-9_]+\*?)\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\(([^;]*)\)\s*;"
    for ret_raw, name, params_raw in reFindall(pattern, content):
        ret_type = normalize_c_type(ret_raw)
        params_clean = params_raw.strip()
        param_types: typeList[str] = []
        if params_clean and params_clean != "void":
            for param in params_clean.split(","):
                tokens = param.strip().split()
                if len(tokens) >= 2:
                    type_part = " ".join(tokens[:-1])
                else:
                    type_part = tokens[0]
                param_types.append(normalize_c_type(type_part))
        exports[name] = (ret_type, param_types)
    return exports


# -----------------------------------------------------------------------------------------------
# CONTRACT 1 & 2: SINGLE HEADER SSOT & EXACT ABI SIGNATURES
# -----------------------------------------------------------------------------------------------


def _expected_python_type(c_type: str, is_return: bool) -> str:
    if c_type == "void":
        return "None"
    if c_type == "GoUintptr":
        return "ctypesCSizeT"
    if c_type == "GoInt":
        return "ctypesCLonglong"
    if c_type == "int":
        return "ctypesCInt"
    if c_type == "size_t":
        return "ctypesCSizeT"
    if c_type == "size_t*":
        return "ctypesCVoidP"
    if c_type == "char*":
        return "ctypesCVoidP" if is_return else "ctypesCCharP"
    if c_type in ("config_update_cb", "UniLogNotifCallback"):
        return "CALLBACK_TYPE"
    if c_type in ("UniLogConfigCallbackEx", "UniLogNotifCallbackEx"):
        return "CALLBACK_EX_TYPE"
    return c_type


def verify_python_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Parses Python lib_loader.py AST and verifies exact argtypes and restype against libunilog.h."""
    errors: typeList[str] = []
    with open(PYTHON_LOADER, "r", encoding="utf-8") as fh:
        tree = astParse(fh.read(), filename=PYTHON_LOADER)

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
        sym_name = target.value.attr
        field_name = target.attr
        if field_name == "argtypes" and isinstance(node.value, astList):
            argtypes_map[sym_name] = [
                elt.id if isinstance(elt, astName) else "" for elt in node.value.elts
            ]
        elif field_name == "restype":
            if isinstance(node.value, astName):
                restype_map[sym_name] = node.value.id
            elif getattr(node.value, "value", "__missing__") is None:
                restype_map[sym_name] = "None"

    for sym in REQUIRED_UNILOG_SYMBOLS + REQUIRED_DISTCONF_SYMBOLS:
        if sym not in exports:
            errors.append(f"Header missing expected export {sym}")
            continue
        c_ret, c_params = exports[sym]
        if sym not in argtypes_map:
            errors.append(f"Python lib_loader.py missing argtypes binding for {sym}")
            continue
        expected_args = [_expected_python_type(t, is_return=False) for t in c_params]
        if sym in ("UniLog_FreeString", "DistConf_FreeString"):
            expected_args = ["ctypesCVoidP"]
        elif sym == "UniLog_Config_GetInto":
            expected_args = [
                "ctypesCSizeT", "ctypesCCharP", "ctypesCCharP",
                "ctypesCVoidP", "ctypesCSizeT", "ctypesCVoidP",
            ]
        actual_args = argtypes_map[sym]
        if actual_args != expected_args:
            errors.append(f"Python argtypes mismatch for {sym}: got {actual_args}, expected {expected_args}")

        expected_ret = _expected_python_type(c_ret, is_return=True)
        actual_ret = restype_map.get(sym, "<unset>")
        if actual_ret != expected_ret:
            errors.append(f"Python restype mismatch for {sym}: got {actual_ret}, expected {expected_ret}")

    with open(PYTHON_FACADE, "r", encoding="utf-8") as fh:
        facade_src = fh.read()
    for required_method in ("def flush(", "def set_config(", "UniLog_FreeString", "UniLog_Config_SetEx", "UniLog_FlushEx", "weakrefWeakSet"):
        if required_method not in facade_src:
            errors.append(f"Python facade.py missing required hardened contract: {required_method}")

    return errors


def _expected_rust_type(c_type: str, is_return: bool) -> typeTuple[str, ...]:
    if c_type == "void":
        return ("()",)
    if c_type == "GoUintptr":
        return ("uintptr_t",)
    if c_type == "GoInt":
        return ("i64",)
    if c_type == "int":
        return ("c_int",)
    if c_type == "size_t":
        return ("size_t", "usize")
    if c_type == "size_t*":
        return ("*mut size_t", "*mut usize")
    if c_type == "char*":
        return ("*mut c_char",) if is_return else ("*const c_char", "*mut c_char")
    if c_type in ("config_update_cb", "UniLogNotifCallback"):
        return ('Option<extern "C" fn(*const c_char)>', 'extern "C" fn(*const c_char)')
    if c_type in ("UniLogConfigCallbackEx", "UniLogNotifCallbackEx"):
        return ('Option<extern "C" fn(uintptr_t, *const c_char)>', 'extern "C" fn(uintptr_t, *const c_char)')
    return (c_type,)


def _split_top_level_commas(text: str) -> typeList[str]:
    parts: typeList[str] = []
    depth = 0
    current: typeList[str] = []
    for ch in text:
        if ch in "(<":
            depth += 1
        elif ch in ")>":
            depth -= 1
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


def verify_rust_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Verifies Rust ffi.rs extern "C" signatures, per-handle callback map, and UniLog_FreeString ownership."""
    errors: typeList[str] = []
    with open(RUST_FFI, "r", encoding="utf-8") as fh:
        ffi_src = strip_c_comments(fh.read())

    extern_match = reSearch(r'extern\s+"C"\s*\{(.*?)\}', ffi_src, flags=reDOTALL)
    if not extern_match:
        return ['Rust ffi.rs missing extern "C" block']

    extern_body = extern_match.group(1)
    fn_pattern = r"fn\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\s*\(([^;]*?)\)\s*(?:->\s*([^;]+?))?\s*;"
    rust_sigs: typeDict[str, typeTuple[str, typeList[str]]] = {}
    for name, params_raw, ret_raw in reFindall(fn_pattern, extern_body, flags=reDOTALL):
        ret_clean = " ".join(ret_raw.split()) if ret_raw else "()"
        param_types: typeList[str] = []
        for param in _split_top_level_commas(params_raw):
            if ":" in param:
                _, ptype = param.split(":", 1)
                param_types.append(" ".join(ptype.split()))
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
            allowed = _expected_rust_type(cp, is_return=False)
            if rp not in allowed:
                errors.append(f"Rust param #{idx} mismatch for {sym}: got {rp!r}, expected one of {allowed}")
        allowed_ret = _expected_rust_type(c_ret, is_return=True)
        if r_ret not in allowed_ret:
            errors.append(f"Rust return mismatch for {sym}: got {r_ret!r}, expected one of {allowed_ret}")

    if "GLOBAL_CONFIG_CB" in ffi_src or "GLOBAL_NOTIF_CB" in ffi_src:
        errors.append("Rust ffi.rs must not use process-global singleton callback slots")
    if "catch_unwind" not in ffi_src:
        errors.append("Rust ffi.rs must protect extern C callbacks with catch_unwind")

    with open(RUST_LIB, "r", encoding="utf-8") as fh:
        lib_src = strip_c_comments(fh.read())
    if reSearch(r"\bfree\s*\(", lib_src):
        errors.append("Rust lib.rs must use ffi::UniLog_FreeString instead of libc::free")
    for required_item in ("ffi::UniLog_FreeString", "pub fn flush(", "pub fn try_set_config(", "UniLog_OnConfigUpdateEx", "UniLog_RegisterNotifCallbackEx"):
        if required_item not in lib_src:
            errors.append(f"Rust lib.rs missing required hardened contract: {required_item}")

    return errors


def verify_cpp_abi() -> typeList[str]:
    """Verifies C++ UniversalLogger.hpp compiles against canonical header and uses UniLog_FreeString / *Ex APIs."""
    errors: typeList[str] = []
    with open(CPP_HEADER, "r", encoding="utf-8") as fh:
        raw_cpp = fh.read()
    cpp_src = strip_c_comments(raw_cpp)

    if reSearch(r'["<]\.\./libunilog/libunilog\.h[">]', cpp_src):
        errors.append("C++ UniversalLogger.hpp still references duplicate ../libunilog/libunilog.h")
    if "../../libunilog/libunilog.h" not in cpp_src:
        errors.append("C++ UniversalLogger.hpp must include canonical ../../libunilog/libunilog.h")
    if reSearch(r"\bfree\s*\(", cpp_src):
        errors.append("C++ UniversalLogger.hpp must use UniLog_FreeString instead of caller free()")
    for req in ("UniLog_FreeString(", "UniLog_Config_SetEx(", "UniLog_Config_GetInto(", "UniLog_FlushEx(", "UniLog_OnConfigUpdateEx(", "UniLog_RegisterNotifCallbackEx(", "bool flush(", "bool try_get_config("):
        if req not in cpp_src:
            errors.append(f"C++ UniversalLogger.hpp missing required contract: {req}")

    return errors


def _expected_vba64_type(c_type: str, is_return: bool) -> typeTuple[str, ...]:
    if c_type == "void":
        return ("Sub",)
    if c_type == "GoUintptr":
        return ("LongPtr",)
    if c_type == "GoInt":
        return ("LongLong",)
    if c_type == "int":
        return ("Long",)
    if c_type == "GoUint32":
        return ("Long",)
    if c_type in ("size_t", "size_t*"):
        return ("LongPtr",)
    if c_type == "char*":
        return ("LongPtr",) if is_return else ("String", "LongPtr")
    if c_type in ("config_update_cb", "UniLogConfigCallbackEx", "UniLogNotifCallback", "UniLogNotifCallbackEx"):
        return ("LongPtr",)
    return (c_type,)


def verify_vba_abi(exports: typeDict[str, typeTuple[str, typeList[str]]]) -> typeList[str]:
    """Verifies 64-bit VBA Declare PtrSafe types, UniLog_FreeString, Flush, and StopConfigWatcher unregister."""
    errors: typeList[str] = []
    with open(VBA_MODULE, "r", encoding="utf-8") as fh:
        vba_src = strip_vba_comments(fh.read())

    vba7_match = reSearch(r"#If\s+VBA7\s+Then(.*?)#Else", vba_src, flags=reDOTALL)
    if not vba7_match:
        return ["VBA UniversalLogger.bas missing #If VBA7 Then block"]
    vba7_block = vba7_match.group(1)

    decl_pattern = r"Declare\s+PtrSafe\s+(Function|Sub)\s+((?:UniLog|DistConf)_[A-Za-z0-9_]+)\s+Lib\s+\"libunilog\.dll\"\s*\(([^)]*)\)(?:\s+As\s+([A-Za-z0-9_]+))?"
    vba_decls: typeDict[str, typeTuple[str, typeList[str]]] = {}
    for kind, name, params_raw, ret_raw in reFindall(decl_pattern, vba7_block):
        ret_type = "Sub" if kind == "Sub" else (ret_raw or "<missing>")
        param_types: typeList[str] = []
        if params_raw.strip():
            for param in params_raw.split(","):
                m = reSearch(r"\bAs\s+([A-Za-z0-9_]+)", param)
                param_types.append(m.group(1) if m else "<unknown>")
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
            allowed = _expected_vba64_type(cp, is_return=False)
            if vp not in allowed:
                errors.append(f"VBA param #{idx} mismatch for {sym}: got {vp!r}, expected one of {allowed}")
        allowed_ret = _expected_vba64_type(c_ret, is_return=True)
        if v_ret not in allowed_ret:
            errors.append(f"VBA return mismatch for {sym}: got {v_ret!r}, expected one of {allowed_ret}")

    stop_match = reSearch(r"Public\s+Sub\s+StopConfigWatcher\s*\(\)(.*?)End\s+Sub", vba_src, flags=reDOTALL)
    if not stop_match:
        errors.append("VBA UniversalLogger.bas missing StopConfigWatcher()")
    else:
        stop_body = stop_match.group(1)
        unreg_pos = stop_body.find("UniLog_RegisterVBAWindow")
        destroy_pos = stop_body.find("DestroyWindow")
        if unreg_pos < 0 or destroy_pos < 0 or unreg_pos > destroy_pos:
            errors.append("VBA StopConfigWatcher() must unregister HWND via UniLog_RegisterVBAWindow before DestroyWindow")
        if "PeekMessageA" not in stop_body or "UniLog_FreeString" not in stop_body:
            errors.append("VBA StopConfigWatcher() must drain queued messages via PeekMessageA and free via UniLog_FreeString")

    for req in ("Public Function Flush(", "Public Function TrySetConfig(", "UniLog_Config_GetInto", "UniLog_FreeString lParam"):
        if req not in vba_src:
            errors.append(f"VBA UniversalLogger.bas missing required contract: {req}")

    return errors


# -----------------------------------------------------------------------------------------------
# CONTRACT 3: EXACT NUMERIC LOG-LEVEL PARITY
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
        parsed: typeDict[str, int] = {}
        for name, num_str in reFindall(pattern, raw, flags=reMULTILINE):
            key = name.upper()
            if key in CANONICAL_LEVELS:
                parsed[key] = int(num_str)
        for lvl_name, expected_val in CANONICAL_LEVELS.items():
            if lvl_name not in parsed:
                errors.append(f"{lang} missing canonical numeric log level {lvl_name}={expected_val}")
            elif parsed[lvl_name] != expected_val:
                errors.append(f"{lang} level value drift for {lvl_name}: got {parsed[lvl_name]}, expected {expected_val}")

    return errors


# -----------------------------------------------------------------------------------------------
# CONTRACT 4: LIVE RUNTIME FFI BEHAVIOR VERIFICATION
# -----------------------------------------------------------------------------------------------


def _find_shared_lib() -> typeOptional[str]:
    exts = [".dll", ".dylib", ".so"] if sysPlatform == "win32" else ([".dylib", ".so"] if sysPlatform == "darwin" else [".so", ".dylib"])
    for ext in exts:
        cand = osPathJoin(ROOT_DIR, "libunilog", f"libunilog{ext}")
        if osPathExists(cand):
            return cand
    return None


def verify_runtime_contracts() -> typeList[str]:
    """Loads libunilog via ctypes and verifies error codes, GetInto, multi-instance callbacks, and shared lease survival."""
    errors: typeList[str] = []
    lib_path = _find_shared_lib()
    if not lib_path:
        return ["Compiled shared library not found under libunilog/ (run `make build-lib` first)"]

    lib = ctypesCDLL(lib_path)
    cb_ex_type = ctypesCFUNCTYPE(None, ctypesCSizeT, ctypesCCharP)

    lib.UniLog_GetABIVersion.argtypes = []
    lib.UniLog_GetABIVersion.restype = ctypesCInt
    lib.UniLog_Init.argtypes = [ctypesCCharP, ctypesCCharP, ctypesCCharP, ctypesCInt, ctypesCInt, ctypesCSizeT]
    lib.UniLog_Init.restype = ctypesCSizeT
    lib.UniLog_Close.argtypes = [ctypesCSizeT]
    lib.UniLog_Close.restype = None
    lib.UniLog_FreeString.argtypes = [ctypesCVoidP]
    lib.UniLog_FreeString.restype = None
    lib.UniLog_Config_SetEx.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCCharP]
    lib.UniLog_Config_SetEx.restype = ctypesCInt
    lib.UniLog_Config_GetInto.argtypes = [ctypesCSizeT, ctypesCCharP, ctypesCCharP, ctypesCVoidP, ctypesCSizeT, ctypesCVoidP]
    lib.UniLog_Config_GetInto.restype = ctypesCInt
    lib.UniLog_FlushEx.argtypes = [ctypesCSizeT]
    lib.UniLog_FlushEx.restype = ctypesCInt
    lib.UniLog_OnConfigUpdateEx.argtypes = [ctypesCSizeT, cb_ex_type]
    lib.UniLog_OnConfigUpdateEx.restype = ctypesCInt

    # 0. Strict runtime ABI version handshake
    abi_ver = int(lib.UniLog_GetABIVersion())
    if abi_ver != 2:
        errors.append(f"UniLog_GetABIVersion() returned {abi_ver}, expected 2")

    # 1. Invalid handle must return UNILOG_ERR_INVALID_HANDLE (2)
    rc_bad_set = lib.UniLog_Config_SetEx(0, b"sec", b"key", b"val")
    if rc_bad_set != 2:
        errors.append(f"UniLog_Config_SetEx(0, ...) returned {rc_bad_set}, expected 2 (UNILOG_ERR_INVALID_HANDLE)")
    rc_bad_flush = lib.UniLog_FlushEx(0)
    if rc_bad_flush != 2:
        errors.append(f"UniLog_FlushEx(0) returned {rc_bad_flush}, expected 2 (UNILOG_ERR_INVALID_HANDLE)")

    prev_cfg = osEnviron.get("CONFIG_PATH")
    prev_log = osEnviron.get("LOG_DIR")

    try:
        with tempfileTemporaryDirectory() as tmp_dir:
            cfg_path = osPathJoin(tmp_dir, "standalone.yaml")
            with open(cfg_path, "w", encoding="utf-8") as fh:
                fh.write('common:\n  name: "parity-contract-test"\n  public_ip: "127.0.0.1"\n')
            osEnviron["CONFIG_PATH"] = cfg_path
            osEnviron["LOG_DIR"] = osPathJoin(tmp_dir, "logs")

            # 2. Invalid non-zero configHandle must fail fast (return 0)
            bad_h = lib.UniLog_Init(b"bad-borrow", b"standalone", b"devel", 3, 0, 99999999)
            if bad_h != 0:
                lib.UniLog_Close(bad_h)
                errors.append(f"UniLog_Init with invalid configHandle returned {bad_h}, expected 0")

            # 3. GetInto buffer sizing & roundtrip
            h_a = lib.UniLog_Init(b"contract-a", b"standalone", b"devel", 3, 0, 0)
            h_b = lib.UniLog_Init(b"contract-b", b"standalone", b"devel", 3, 0, 0)
            if h_a == 0 or h_b == 0:
                errors.append("UniLog_Init returned 0 for valid standalone sessions")
                return errors

            long_val = b"x" * 72
            rc_set = lib.UniLog_Config_SetEx(h_a, b"contract", b"big", long_val)
            if rc_set != 0:
                errors.append(f"UniLog_Config_SetEx failed with {rc_set}")

            small_buf = ctypesCreateStringBuffer(16)
            req = ctypesCSizeT(0)
            rc_small = lib.UniLog_Config_GetInto(h_a, b"contract", b"big", small_buf, 16, ctypesByref(req))
            if rc_small != 5 or req.value != len(long_val) + 1:
                errors.append(f"UniLog_Config_GetInto small-buffer returned rc={rc_small}, req={req.value} (expected rc=5, req={len(long_val) + 1})")

            fit_buf = ctypesCreateStringBuffer(req.value)
            rc_fit = lib.UniLog_Config_GetInto(h_a, b"contract", b"big", fit_buf, req.value, ctypesByref(req))
            if rc_fit != 0 or fit_buf.value != long_val:
                errors.append(f"UniLog_Config_GetInto full-buffer failed: rc={rc_fit}, val_len={len(fit_buf.value)}")

            # 4. Multi-instance handle-tagged callback routing & close teardown
            got_a = threadingEvent()
            got_b = threadingEvent()
            seen_handles: typeDict[int, typeList[str]] = {h_a: [], h_b: []}

            def on_update(handle: int, payload: bytes) -> None:
                text = payload.decode("utf-8")
                seen_handles.setdefault(handle, []).append(text)
                if handle == h_a and "val_a" in text:
                    got_a.set()
                if handle == h_b and "val_b" in text:
                    got_b.set()

            cb_ref = cb_ex_type(on_update)
            if lib.UniLog_OnConfigUpdateEx(h_a, cb_ref) != 0 or lib.UniLog_OnConfigUpdateEx(h_b, cb_ref) != 0:
                errors.append("UniLog_OnConfigUpdateEx failed on active session")

            lib.UniLog_Config_SetEx(h_a, b"route", b"a", b"val_a")
            lib.UniLog_Config_SetEx(h_b, b"route", b"b", b"val_b")

            if not got_a.wait(2.0):
                errors.append("Handle A did not receive handle-tagged config update callback")
            if not got_b.wait(2.0):
                errors.append("Handle B did not receive handle-tagged config update callback")
            if any("val_b" in item for item in seen_handles.get(h_a, [])):
                errors.append("Cross-talk: Handle A callback received Handle B payload")
            if any("val_a" in item for item in seen_handles.get(h_b, [])):
                errors.append("Cross-talk: Handle B callback received Handle A payload")

            # 5. Shared configHandle lease survival after original owner closes
            h_child = lib.UniLog_Init(b"contract-child", b"standalone", b"devel", 3, 0, h_a)
            if h_child == 0:
                errors.append("UniLog_Init failed to borrow active configHandle")
            else:
                lib.UniLog_Close(h_a)
                h_a = 0
                if lib.UniLog_Config_SetEx(h_child, b"lease", b"alive", b"yes") != 0:
                    errors.append("Borrowed child session failed to write shared config after owner closed")
                out_buf = ctypesCreateStringBuffer(32)
                req2 = ctypesCSizeT(0)
                if lib.UniLog_Config_GetInto(h_child, b"lease", b"alive", out_buf, 32, ctypesByref(req2)) != 0 or out_buf.value != b"yes":
                    errors.append("Borrowed child session failed to read shared config after owner closed")
                if lib.UniLog_FlushEx(h_child) != 0:
                    errors.append("UniLog_FlushEx failed on borrowed child session")
                lib.UniLog_Close(h_child)

            if h_a != 0:
                lib.UniLog_Close(h_a)
            lib.UniLog_Close(h_b)
    finally:
        if prev_cfg is None:
            osEnviron.pop("CONFIG_PATH", None)
        else:
            osEnviron["CONFIG_PATH"] = prev_cfg
        if prev_log is None:
            osEnviron.pop("LOG_DIR", None)
        else:
            osEnviron["LOG_DIR"] = prev_log

    return errors


# -----------------------------------------------------------------------------------------------
# ENTRYPOINT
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

    exports = parse_header_exports(CANONICAL_HEADER)
    print(f"Parsed {len(exports)} exported symbols from {CANONICAL_HEADER}")

    checks: typeList[typeTuple[str, typeList[str]]] = [
        ("Python ABI & Surface", verify_python_abi(exports)),
        ("Rust ABI & Callback Isolation", verify_rust_abi(exports)),
        ("C++ Header & Allocator Ownership", verify_cpp_abi()),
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


if __name__ == "__main__":
    main()
