---
microservice: universal-logger
type: architecture
status: active
tags:
- '#service/universal-logger'
- '#type/architecture'
- '#state/active'
- '#zone/3-fleet'
---

# Architecture: `universal-logger`

`universal-logger` is the Tier-2 polyglot logging & configuration facade for the Bastien-Antigravity ecosystem. It wraps [`flexible-logger`](https://github.com/Bastien-Antigravity/flexible-logger) and [`distributed-config`](https://github.com/Bastien-Antigravity/distributed-config) into a unified Go facade (`UniLog`) and compiles a single shared library (`libunilog.{so,dylib,dll}`) exposing both **UniLog C ABI v2** and the complete **embedded `DistConf` C ABI v1** surface to Python, Rust, C++17, and Excel/VBA without spinning up duplicate Go runtimes (`ADR-002` / `ADR-006` / `ADR-009`).

---

## 1. Strict 2-Tier Logging Separation of Concerns (SoC)

```mermaid
flowchart TD
    subgraph Polyglot ["Polyglot Clients (Zero-CGO Atomic Level Gate)"]
        Go["Go Native (*UniLog)"]
        Py["Python (unilog / ctypes)"]
        Rs["Rust (unilog-rs)"]
        Cpp["C++17 (UniversalLogger.hpp)"]
        VBA["Excel / VBA (UniversalLogger.bas)"]
    end

    subgraph ABI ["libunilog Shared Library (Single Go Runtime)"]
        UniABI["UniLog C ABI v2<br/>20 exports + UniLog_GetLevelPtr"]
        DCABI["Embedded DistConf C ABI v1<br/>21 exports + _Thread_local errors.c"]
    end

    subgraph Facade ["universal-logger Go Core"]
        Boot["src/bootstrap (InitE / InitWithOptionsE + AppConfig)"]
        UL["src/logger (UniLog + atomic.Pointer metadata + SetCallerSkip(2))"]
        Cfg["src/config (DistConfig wrapper)"]
    end

    subgraph Foundation ["Tier-0 / Tier-1 / Tier-2 Engines"]
        FL["flexible-logger<br/>(LogEngine, Sinks, mTLS, error_handler)"]
        DC["distributed-config<br/>(RCU LiveConfig, RSA Secrets)"]
        SS["safe-socket<br/>(auto-hello mTLS / 4-byte framing)"]
    end

    Py & Rs & Cpp & VBA --> UniABI & DCABI
    Go --> Boot & UL
    UniABI --> Boot & UL & Cfg
    DCABI --> DC
    Boot --> Cfg & FL
    UL --> FL
    FL --> SS & DC
```

| Concern | Owner | Enforced Boundary |
| :--- | :--- | :--- |
| Structured key-value metadata (`AddMetadata`, `SetMetadata`, `GetMetadata`, sorted `[meta: k=v]`) | **`universal-logger`** (`src/logger/logger_handler.go`) | `flexible-logger` intentionally omits arbitrary metadata maps; verified by Zone-2 `TestUniversalLoggerDropIn_*`. |
| Polyglot C ABI v2 (`UniLog_*`), embedded `DistConf` C ABI v1, Python/Rust/C++17/VBA SDKs | **`universal-logger`** (`src/cgo_bridge/`, `unilog/`) | Self-contained `libunilog/libunilog.h` (zero local `#include "..."`). |
| Sink pipelines (Console, Rolling File, Async Ring Buffers, Cap'n Proto `log-server` & `notif-server` TCP/mTLS) | **`flexible-logger`** | `bootstrap.buildProfileLogger` forwards `BootstrapOptions.AppConfig` straight to `profiles.BuildLogger` across all 8 profiles. |
| Isolated internal diagnostic reporting (`os.Stderr` 8-column fallback) | **`flexible-logger/src/error_handler`** | `src/bootstrap`, `src/config`, and `src/cgo_bridge` report internal warnings/errors/criticals via `error_handler.ReportInternal*` instead of recursive `session.Logger.*` calls. |
| Foundation logger injection (`safe-socket`, `distributed-config`, `microservice-toolbox`) | **Caller-owned** | `*UniLog` satisfies `safesocket.Logger`, `distributed_config.Logger`, `toolbox_logger.Logger`, and `flex_interfaces.Logger` with zero adapters; closing foundation components never closes a caller-injected `UniLog`. |

---

## 2. Go Core & Bootstrap Architecture (`src/`)

- **Fail-Fast Cold Path (`src/bootstrap/unilog.go`, `src/config/config_handler.go`)**:
  - `InitE` and `InitWithOptionsE` validate `InitialLogLevel` (`ParseLevelStrict`, rejecting `"WARN"`, `"FATAL"`, `""`), resolve non-empty service names, load config via `NewDistributedConfigE`, and propagate `BootstrapOptions.AppConfig` into `profiles.BuildLogger` so `local.<svc>.tls`, `local.<svc>.log_dir`, rotation, and drain settings work identically to direct `flexible-logger` builds.
  - Legacy 2-value `Init` / `InitWithOptions` delegate to `InitE` / `InitWithOptionsE`, emitting a canonical `CRITICAL` diagnostic via `error_handler.ReportInternalCritical` and returning `(nil, nil)` on startup failure.
  - Live `logger.level` updates parse via `logger_models.ParseLevelStrict` — invalid live aliases emit an isolated `WARNING` and keep the previous active level intact.
- **Zero-Boxing Hot Path (`src/logger/logger_handler.go`)**:
  - `UniLog.logInternal` short-circuits suppressed levels before reading metadata (`level < s.Logger.GetLevel()`).
  - 0-arg calls (`len(args) == 0`) dispatch directly to `s.Logger.Log(level, format)` (no `[]any` interface boxing, no `fmt.Sprintf`, and safe with literal `%` characters).
  - Formatted calls with metadata append into a single `fmt.Appendf` byte buffer instead of multiple string concatenations.
  - `SetMetadata` / `AddMetadata` pre-compute an immutable sorted `metaSnapshot` stored in `atomic.Pointer[metaSnapshot]` (zero mutex on hot reads).
  - `SetOnLevelChange(fn func(utils.Level))` stores an atomic observer invoked synchronously whenever `SetLevel` updates the threshold (wiring live `logger.level` reloads directly into the CGO C-heap level slot).
  - `SetCallerSkip(2)` guarantees `Filename`/`LineNumber`/`FunctionName` resolve to application call sites rather than `UniLog` facade frames.

---

## 3. CGO Bridge & Embedded `DistConf` C ABI v1 (`src/cgo_bridge/`)

- **Single Self-Contained Header**: `libunilog/libunilog.h` is generated by `go build -buildmode=c-shared ./src/cgo_bridge`. Type guards (`UNILOG_CGO_TYPES_H` in `config.go`, `UNILOG_NOTIF_TYPES_H` in `notif_callback.go`, `UNILOG_DISTCONF_HELPERS_H` in `distconf_bridge.go`) live in one file each with zero local `#include "..."` directives.
- **Lock-Free Session Lifecycle & Refcounted Config Leases (`initialize.go`)**:
  - Active sessions live in `sync.Map` (`facadeSessions`) guarded by a 64-bit `lifecycleState` atomic counter (`sessionClosingBit = 1 << 63`).
  - `UniLog_Init` syncs C-level `getenv` overrides (`CONFIG_PATH`, `SHARED_CONFIG_PATH`, `LOG_DIR`, `BASTIEN_PRIVATE_KEY_PATH`, `BASTIEN_KEYS_DIR`, `BASTIEN_PUBLIC_KEYS_DIR`, `NAME`) into Go's `os.Getenv` snapshot, validates non-empty `appName` and `logLevel ∈ [1..11]`, and fails fast returning `0` on errors.
  - Borrowed `UniLog` `configHandle` values retain the owner's refcounted `configLease` (so sibling `UniLog` sessions keep the config alive if the original owner closes first), while borrowed `DistConf` handles validate atomically via transient `distconf_bridge.AcquireSession`/`ReleaseSession` (preventing single-threaded `DistConf_Close` -> `UniLog_Close` teardown deadlocks while Go's GC keeps `*distributed_config.Config` alive).
  - `UniLog_Close` unsubscribes live callbacks, closes `stopCh`, drains all in-flight FFI calls (`closeAndWait`), closes `Logger`, awaits callback goroutines (`pumpWg.Wait`), releases `cfgLease`, and frees `levelSlot` **last**.
- **Zero-CGO Live-Synced Level Gating (`UniLog_GetLevelPtr`)**:
  - Each `FacadeSession` allocates one C-heap `int` (`levelSlot`), atomically updated via `atomic.StoreInt32` on `UniLog_SetLevel` and live `logger.level` updates (wired via `UniLog.SetOnLevelChange`).
  - `UniLog_GetLevelPtr(handle)` returns `*C.int` so Python (`_level_ptr[0]`), Rust (`AtomicI32::load(Relaxed)`), and C++17 (`__atomic_load_n(..., __ATOMIC_RELAXED)`) suppress below-threshold logs in ~1 ns without crossing CGO or allocating caller strings. All wrappers null their cached pointer **before** calling `UniLog_Close`.
- **Full Embedded `DistConf` C ABI v1 Parity (`distconf_bridge.go`, `errors.c`)**:
  - Exports all 21 `DistConf_*` C ABI v1 symbols (`DISTCONF_ABI_VERSION = 1`), matching `distributed-config/cmd/libdistconf/main.go`: `DistConf_GetABIVersion`, `DistConf_IsValid`, `DistConf_ValidateMandatoryServices`, `DistConf_Get` (`GetChecked` preserving present `""` values), `DistConf_Decrypt` (`DecryptForHandle` scoped RSA keys), `AcquireSession`/`ReleaseSession` callback refcounting, `runtime.LockOSThread()`, null-pointer guards, and C11 `_Thread_local` + mutex fallback error buffers in `errors.c`.
- **Safe Config Memory Ownership**: Deprecated static-buffer `UniLog_Config_Get_Safe` is removed; callers use caller-owned `UniLog_Config_GetInto` or heap-allocated `UniLog_Config_Get` + `UniLog_FreeString`.

---

## 4. Polyglot Wrapper Hot-Path Optimizations (`unilog/`)

| Wrapper | Level Gate | Caller Capture Optimization | Fail-Fast Cold-Path Validation |
| :--- | :--- | :--- | :--- |
| **Python** (`unilog/python/`) | `_level_ptr[0]` (~1ns zero-CGO) | Bounded 512-entry `_CALLER_BYTES_CACHE` keyed by `(f_code, module)` + pre-encoded `_SMALL_LINE_BYTES[0..8191]` (1 UTF-8 encode/call vs 5) | Rejects empty `app_name` and non-canonical `LogLevel.from_str` (`ValueError`) |
| **Rust** (`unilog/rust/`) | `should_log()` via `*const AtomicI32` (`Ordering::Relaxed`) | Zero-heap stack `[u8; 16]` `format_line_stack(u32)` + lazy macro evaluation | Rejects empty `app_name` (`Err`) and ABI mismatch |
| **C++17** (`unilog/cpp/`) | `should_log()` via `__atomic_load_n(..., __ATOMIC_RELAXED)` | Zero-alloc `log_raw()` + compile-time stringified `UNILOG_DETAIL_STR(__LINE__)` macros accepting `const char*` or `std::string` | Rejects empty `app_name` (`std::invalid_argument`) and ABI mismatch |
| **VBA** (`unilog/vba/`) | `UniLog_GetLevelPtr` + `UniLog_GetLevel` | Caller-owned `UniLog_Config_GetInto` buffer + Windows `HWND_MESSAGE` proxy drained via `PeekMessageA` | 64-bit `PtrSafe` & 32-bit full 42-symbol ABI declarations |

---

## 5. Measured Go Facade Benchmarks (`-benchmem`)

Captured via `make bench` (`go test -bench=. -benchmem -count=1 ./src/logger/...` on `darwin/amd64`, `Intel(R) Core(TM) i5-7360U CPU @ 2.30GHz`, Go `1.26.12`, against `benchNoOpFlexLogger` in [logger_benchmark_test.go](src/logger/logger_benchmark_test.go)):

| Benchmark | Iterations | Latency (`ns/op`) | Memory (`B/op`) | Allocations (`allocs/op`) |
| :--- | ---: | ---: | ---: | ---: |
| `BenchmarkUniLog_SuppressedLevel-4` | 309,149,436 | `3.912 ns/op` | `0 B/op` | `0 allocs/op` |
| `BenchmarkUniLog_ZeroArgNoMeta-4` | 206,165,887 | `5.751 ns/op` | `0 B/op` | `0 allocs/op` |
| `BenchmarkUniLog_ZeroArgWithMeta-4` | 20,462,920 | `58.55 ns/op` | `64 B/op` | `1 allocs/op` |
| `BenchmarkUniLog_FormattedWithMeta-4` | 3,798,046 | `309.3 ns/op` | `200 B/op` | `4 allocs/op` |
| `BenchmarkUniLog_LogWithCaller-4` | 21,887,176 | `56.48 ns/op` | `48 B/op` | `1 allocs/op` |

---

## 6. Governance & Related Documents
- **ADR**: `obsidian-brain/03-Tech-Stack/02-Project-Architecture/ADRs/ADR-009-Universal-Logger-RC-Zero-Alloc-Polyglot-Hot-Paths-DistConf-ABI-v1-Parity-And-Foundation-SoC.md`
- **Behavior Specs**: `obsidian-brain/02-Business-BDD/02-Behavior-Specs/universal-logger/FEAT-001` .. `FEAT-013`
- **Testing Guide**: [TESTING.md](TESTING.md)
