---
microservice: universal-logger
type: service-hub
status: active
tags:
- '#service/universal-logger'
- '#type/service-hub'
- '#state/active'
- '#zone/3-fleet'
---

# Universal Logger

A unified, high-performance, cross-platform logging and configuration facade. Universal Logger provides a consistent API across Go, Python, Rust, C++17, and Excel/VBA by orchestrating [Distributed-Config](https://github.com/Bastien-Antigravity/distributed-config) and [Flexible-Logger](https://github.com/Bastien-Antigravity/flexible-logger) through a single compiled Go shared library (`libunilog.{so,dylib,dll}`) exporting both **UniLog C ABI v2** and the complete **embedded `DistConf` C ABI v1** surface.

See [ARCHITECTURE.md](ARCHITECTURE.md) for architecture details and measured `-benchmem` benchmarks, and [TESTING.md](TESTING.md) for the full polyglot verification suite.

## 🏗️ Architecture

```mermaid
flowchart TD
    subgraph Client_Layers [Native Facades + Zero-CGO Atomic Level Gate]
        Py["Python (unilog / ctypes)"] ~~~ Rs["Rust (unilog-rs)"] ~~~ Cpp["C++17 (UniversalLogger.hpp)"] ~~~ VBA["VBA (WinMessagePump)"] ~~~ Go["Go Native (*UniLog)"]
    end

    subgraph Bridge_Layer [Single Shared Go Runtime]
        DLL["libunilog.{so,dylib,dll}<br/>UniLog C ABI v2 + DistConf C ABI v1"]
    end

    subgraph Core_Layer [Go Core]
        Facade["Universal Facade (src/bootstrap + src/logger)"]
    end

    subgraph Components [Foundation Engines]
        Config["Distributed Config"] ~~~ Logger["Flexible Logger"]
    end

    Client_Layers --> Bridge_Layer
    Bridge_Layer --> Core_Layer
    Core_Layer --> Components
```

## 🚀 Key Capabilities

- **Single-Runtime Polyglot Parity**: One compiled Go shared library (`libunilog`) and self-contained header (`libunilog/libunilog.h`, zero local `#include`s) serve Python, Rust, C++17, and VBA with both UniLog C ABI v2 (20 exports) and full embedded `DistConf` C ABI v1 (21 exports, per-handle `DecryptForHandle`, `GetChecked`, C11 `_Thread_local` `errors.c`, `C.getenv` sync).
- **Zero-Alloc & Zero-CGO Hot Paths**:
  - Go facade: lock-free `atomic.Pointer` metadata snapshots, 0-arg zero-boxing literal-`%` safe dispatch (`3.9 ns/op, 0 allocs/op` suppressed; `5.75 ns/op, 0 allocs/op` active 0-arg), and single-buffer `fmt.Appendf` metadata formatting.
  - Polyglot FFI: `UniLog_GetLevelPtr` exposes an atomic C-heap level slot kept in live sync with both `SetLevel` and dynamic `logger.level` updates, giving Python (with bounded caller-bytes cache), Rust (with stack `[u8; 16]` line formatting), and C++17 (with compile-time stringified `__LINE__` `log_raw` macros) ~1 ns suppressed-log short-circuiting.
- **Fail-Fast Cold-Path Dynamism**: `InitE` / `InitWithOptionsE` validate canonical levels (`ParseLevelStrict`), require non-empty service names across Go/Python/Rust/C++, propagate `BootstrapOptions.AppConfig` into `flexible-logger` (preserving `local.<svc>.tls`, `local.<svc>.log_dir`, rotation/drain settings), and route internal diagnostics through isolated `flexible-logger/src/error_handler` (zero recursive self-logging).
- **Safe Memory & Lifecycle Ownership**: Lock-free `FacadeSession` atomic acquire/release/drain, refcounted shared `configLease` (including borrowed `DistConf` handles), caller-owned `UniLog_Config_GetInto` buffer reads, library-owned `UniLog_FreeString` deallocation, and explicit `UniLog_Config_SetEx` / `UniLog_FlushEx` status codes.

## 📊 Operational Profiles

| Profile | Config | Logger | Connection Strategy | Mode | Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Local Dev** | `standalone` | `devel` | Standard | Blocking | Rapid local iteration. |
| **Production** | `production` | `standard` | Standard | Non-Blocking | General multi-sink logging. |
| **Audit** | `production` | `audit` | **Critical** | **Indefinite** | Local `fsync` audit trail + blocking TCP/mTLS stream. |
| **Cloud Native** | `production` | `cloud` | Standard | Non-Blocking | Microservices / K8s (Async JSON + TCP/mTLS). |
| **High Load** | `production` | `high_perf` | **Performance** | Non-Blocking | Low-latency telemetry (Async SafeSocket TCP / Cap'n Proto). |
| **Fully Async** | `production` | `async` *(alias: `no_lock`)* | **Performance** | Non-Blocking | Non-blocking caller I/O across console, file, and TCP sinks. |
| **Testing** | `test` | `minimal` | Standard | Blocking | Hermetic CI/CD environments. |
| **Monitor** | `staging` | `notif_logger` | Standard | Non-Blocking | Async logging with local notification queue enabled. |

## 🛠️ Project Structure

- `src/bootstrap/`: Fail-fast `InitE` / `InitWithOptionsE` + `BootstrapOptions.AppConfig` profile builder.
- `src/logger/`: `UniLog` facade (`SetCallerSkip(2)`, lock-free `atomic.Pointer` metadata, `SetOnLevelChange`, `-benchmem` benchmarks).
- `src/config/`: `DistConfig` wrapper (`NewDistributedConfigE`).
- `src/utils/`: Canonical 12-level types (`ParseLevelStrict`) and `LogWithMetadata`.
- `src/cgo_bridge/`: UniLog C ABI v2 + embedded `DistConf` C ABI v1 + `errors.c` + Windows VBA message pump.
- `libunilog/`: Canonical generated shared library and self-contained `libunilog.h`.
- `unilog/`: Polyglot SDKs (`python/` with `pyproject.toml`, `rust/` `unilog-rs` crate with tracked `Cargo.lock`, `cpp/` C++17 header-only facade, `vba/` Excel module).
- `scripts/parity-audit.py`: Strict 7-contract ABI & runtime verifier across all 42 exported symbols.

## 🚀 Quick Start

```go
import (
	toolbox_config "github.com/Bastien-Antigravity/microservice-toolbox/go/pkg/config"
	unilog "github.com/Bastien-Antigravity/universal-logger/src/bootstrap"
	unilog_interfaces "github.com/Bastien-Antigravity/universal-logger/src/interfaces"
)

ac, err := toolbox_config.LoadConfig("standalone", nil)
if err != nil {
	return err
}
defer ac.Close()

_, logger, err := unilog.InitWithOptionsE(unilog.BootstrapOptions{
	Name:            "my-service",
	LoggerProfile:   "standard",
	InitialLogLevel: unilog_interfaces.LevelInfo,
	AppConfig:       ac,
})
if err != nil {
	return err
}
defer logger.Close()
```

```bash
make build-lib          # Build libunilog shared library & self-contained libunilog.h
make verify-standalone  # Standalone GOWORK=off go vet, build, and -race tests
make bench              # Run -benchmem Go facade hot-path benchmarks
make test               # Full Go, Python, C++17, Rust (--locked), and parity-audit suite
```
