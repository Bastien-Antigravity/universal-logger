---
microservice: universal-logger
type: general-misc
status: active
tags:
- '#service/universal-logger'
- '#type/general-misc'
- '#state/active'
- '#zone/3-fleet'
- '#ai/ignore'
---

# General Miscellaneous: `universal-logger`

## Internal Diagnostics & Anti-Recursion Routing
Internal failures inside `src/bootstrap`, `src/config`, and `src/cgo_bridge` (invalid `UniLog_Init` inputs, non-canonical live `logger.level` updates, malformed `UniLog_SetMetadata` JSON, `UniLog_Config_SetEx` / `UniLog_FlushEx` failures, or saturated callback queues) **never** call back into `session.Logger.*`. Instead, they route through `flexible-logger/src/error_handler`:
- `ReportInternalWarning` (level `9`): Recoverable anomalies (invalid live level alias, queue drop-oldest, malformed metadata JSON).
- `ReportInternalError` (level `10`): Failed FFI write/flush operations where the session remains alive.
- `ReportInternalCritical` (level `11`): Fatal startup initialization errors (`UniLog_Init`, `NewDistributedConfig`, `Init`).

All internal diagnostics serialize directly to `os.Stderr` in the canonical 8-column UTC format with cached Hostname/PID/ProcessName.

## Frequently Asked Questions (FAQ)

### How do VBA and C++ callers read config values safely without C-heap leaks?
Use `UniLog_Config_GetInto(handle, section, key, outBuf, capacity, &required)`. If the caller's buffer is too small, Go returns `UNILOG_ERR_BUFFER_TOO_SMALL (5)` and writes the exact required byte length into `required` for a single resize retry. The deprecated static-buffer `UniLog_Config_Get_Safe` export has been permanently removed.

### Why are `UniLog_Config_Get` and `DistConf_Get` mapped to `c_void_p` in Python while `DistConf_GetLastError` uses `c_char_p`?
`UniLog_Config_Get` and `DistConf_Get` return heap-allocated `C.CString` buffers owned by the caller — mapping them to `c_void_p` preserves the raw address so Python can decode via `ctypes.string_at(ptr)` and free via `UniLog_FreeString(ptr)` / `DistConf_FreeString(ptr)`. By contrast, `DistConf_GetLastError` returns a pointer to C11 `_Thread_local` static storage (`src/cgo_bridge/errors.c`) that must **never** be freed, so `c_char_p` safely copies it into Python `bytes`.

### Why does `libunilog` embed all 21 `DistConf_*` C ABI v1 symbols?
Loading two separate Go `c-shared` libraries (`libdistconf` + `libunilog`) into the same Python/Rust/C++ process initializes two independent Go runtimes and crashes under TLS/signal contention (`ADR-002` / `ADR-006`). Embedding full `libdistconf` C ABI v1 parity directly inside `libunilog` allows `microservice-toolbox` Python/Rust/C++ clients to share one Go runtime with full scoped-key `DecryptForHandle`, `GetChecked`, and atomic `ConfigSession` refcounting.
