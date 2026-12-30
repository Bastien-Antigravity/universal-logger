---
microservice: universal-logger
type: architecture
status: active
tags:
- '#service/universal-logger'
- '#type/architecture'
- '#state/active'
- '#zone/3-fleet'
- '#ai/ignore'
---

# Architecture Overview: `universal-logger`

> Authoritative full architecture & measured benchmarks: [ARCHITECTURE.md](../ARCHITECTURE.md)

## Layered Facade & Single-Runtime FFI Boundary
- **Go Core (`src/`)**: Fail-fast `InitE` / `InitWithOptionsE` propagates `BootstrapOptions.AppConfig` into `flexible-logger`'s declarative `profiles.BuildLogger` across all 8 profiles, binds strict live `logger.level` hot-reloads (`ParseLevelStrict`), owns structured key-value metadata (`atomic.Pointer[metaSnapshot]`), and preserves exact call-site attribution via `SetCallerSkip(2)` + 0-arg zero-boxing literal-`%` safe dispatch (`3.91 ns/op, 0 allocs/op` suppressed; `5.75 ns/op, 0 allocs/op` 0-arg active).
- **CGO Shared Library (`libunilog.{so,dylib,dll}` + self-contained `libunilog/libunilog.h`)**:
  - **UniLog C ABI v2** (`UNILOG_ABI_VERSION = 2`, 20 exports): Lock-free atomic `FacadeSession` draining, refcounted shared `configLease` (plus transient `distconf_bridge.AcquireSession`/`ReleaseSession` validation for borrowed `DistConf` handles), live atomic `UniLog_GetLevelPtr` (~1 ns zero-CGO client gating), caller-owned `UniLog_Config_GetInto`, library-owned `UniLog_FreeString`, and explicit `UniLog_Config_SetEx` / `UniLog_FlushEx`.
  - **Embedded `DistConf` C ABI v1** (`DISTCONF_ABI_VERSION = 1`, 21 exports): Full `libdistconf` parity (`DistConf_GetABIVersion`, `DistConf_IsValid`, `DistConf_ValidateMandatoryServices`, per-handle `DecryptForHandle`, `GetChecked` empty-value preservation, `AcquireSession`/`ReleaseSession`, C11 `_Thread_local` `errors.c`, `syncUniLogEnvFromC`).
- **Polyglot SDKs (`unilog/{python,rust,cpp,vba}`)**: Zero-CGO level gating via `UniLog_GetLevelPtr` (cleared before `UniLog_Close`), bounded Python caller-bytes cache, Rust stack `[u8; 16]` line formatting, C++17 compile-time stringified `__LINE__` `log_raw` macros, and VBA 64-bit/32-bit `UniLog_Config_GetInto` + `HWND_MESSAGE` proxy drained via `PeekMessageA`.
- **Isolated Diagnostics**: Internal bridge and bootstrap faults route through `flexible-logger/src/error_handler.ReportInternal*` directly to `os.Stderr` in canonical 8-column UTC format (zero recursive self-logging).
