---
microservice: universal-logger
type: features-behavior
status: active
tags:
- '#service/universal-logger'
- '#type/features-behavior'
- '#state/active'
- '#zone/3-fleet'
- '#ai/ignore'
---

# Features & Behavior: `universal-logger`

## Core Capabilities
- **Unified Single-Runtime Polyglot Engine**: One compiled `libunilog` binary and self-contained `libunilog/libunilog.h` (zero local `#include "..."`) expose UniLog C ABI v2 (20 exports) and full embedded `DistConf` C ABI v1 (21 exports) to Go, Python, Rust, C++17, and Excel/VBA.
- **Zero-CGO Atomic Level Gating (`UniLog_GetLevelPtr`)**: Exposes a C-heap atomic `int*` updated synchronously by both `UniLog_SetLevel` and live `logger.level` updates, short-circuiting suppressed logs in ~1 ns across Python, Rust, and C++17.
- **Fail-Fast Cold-Path Dynamism**: `InitE` / `InitWithOptionsE` propagate `BootstrapOptions.AppConfig`, reject empty `app_name` and non-canonical level aliases (`"WARN"`, `"FATAL"`, `""`), and sync C-level environment overrides via `syncUniLogEnvFromC()` inside `UniLog_Init`.
- **Safe Memory Ownership**: Caller-owned `UniLog_Config_GetInto` (with `UNILOG_ERR_BUFFER_TOO_SMALL` exact-size negotiation) and library-owned `UniLog_FreeString` / `DistConf_FreeString`. Legacy static-buffer `UniLog_Config_Get_Safe` has been removed.
- **Ecosystem Telemetry Parity**: All 12 canonical log levels (`NOTSET=0`, `DEBUG=1`..`CRITICAL=11`), deterministic sorted `[meta: k=v]` enrichment, `SetCallerSkip(2)`, handle-tagged callbacks (`*Ex`), and explicit `Flush()` / `UniLog_FlushEx()`.

## Cross-Language Feature Matrix

| Feature | Go Core | Python Facade | Rust (`unilog-rs`) | C++17 Header | VBA / Excel |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Fail-Fast `app_name` & Strict Levels** | ✅ `InitE` / `ParseLevelStrict` | ✅ `ValueError` | ✅ `Result::Err` | ✅ `std::invalid_argument` | ✅ `UniLog_Init == 0` |
| **Zero-CGO Level Gate** | ✅ Atomic `GetLevel()` | ✅ `_level_ptr[0]` | ✅ `AtomicI32` `should_log` | ✅ `__atomic_load_n` `should_log` | ✅ `UniLog_GetLevelPtr` |
| **Caller-Owned Buffer Read** | ✅ Native | ✅ `UniLog_Config_GetInto` | ✅ `UniLog_Config_GetInto` | ✅ `try_get_config` | ✅ `GetConfig` (`GetInto`) |
| **Library-Owned Free** | ✅ Native | ✅ `UniLog_FreeString` | ✅ `UniLog_FreeString` | ✅ `UniLog_FreeString` | ✅ `UniLog_FreeString` |
| **Embedded `DistConf` ABI v1 (21 exports)** | ✅ Native | ✅ `lib_loader.py` | ✅ `ffi.rs` | ✅ `libunilog.h` | ✅ `UniversalLogger.bas` |
| **Async / Handle-Aware Callbacks** | ✅ Native | ✅ Sync + `async for` (`WeakSet`) | ✅ Per-handle + `catch_unwind` | ✅ `*Ex` callbacks | ✅ `HWND_MESSAGE` + `PeekMessageA` |
