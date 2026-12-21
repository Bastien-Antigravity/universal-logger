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

A unified, high-performance, cross-platform logging and configuration facade. Universal Logger provides a single, consistent API across multiple languages (Go, Python, Rust, C++, VBA) by orchestrating [Distributed-Config](https://github.com/Bastien-Antigravity/distributed-config) and [Flexible-Logger](https://github.com/Bastien-Antigravity/flexible-logger) via a high-performance CGO bridge.

## 🏗️ Architecture

Universal Logger acts as a "Universal Adapter." Since modernization 2026, it centers on a **Compiled Go Core** distributed as a shared library (`.dll`, `.so`, `.dylib`), ensuring 100% telemetry parity across all technological stacks.

```mermaid
flowchart TD
    subgraph Client_Layers [Native Facades]
        Py["Python (ctypes)"] ~~~ Rs["Rust (FFI/unilog-rs)"] ~~~ Cpp["C++ (RAII Wrapper)"] ~~~ VBA["VBA (WinMessagePump)"] ~~~ Go["Go Native"]
    end

    subgraph Bridge_Layer [Shared Engine]
        DLL["libunilog.dll/so"]
    end

    subgraph Core_Layer [Go Core]
        Facade["Universal Facade"]
    end

    subgraph Components [Underlying Systems]
        Config["Distributed Config"] ~~~ Logger["Flexible Logger"]
    end

    Client_Layers --> Bridge_Layer
    Bridge_Layer --> Core_Layer
    Core_Layer --> Components
```

## 🚀 Modernization 2026 (Phase 1 & 2)

The project has transitioned to a **Shared Library First** approach:
- **Phase 1 (Successful)**: Modernized Python `microservice-toolbox` with a robust `UniLogger` wrapper.
- **Phase 2 (Successful)**: Modernized Rust `microservice-toolbox` with the `unilog-rs` crate and automated DLL linking.
- **Unified Telemetry**: ALL languages now share the same Go-based configuration loading, environment resolution, and asynchronous logging sinks.

## 🚀 Key Features

- **Multi-Language Parity**: Identical behavior, all 12 canonical log levels (11 active severity helpers + `NOTSET`), and structured log formats across Go, Python, Rust (`#[track_caller]`), C++, and VBA.
- **Lock-Free Facade Gating**: Fast-path severity threshold checks and pre-computed `atomic.Pointer` metadata snapshots avoid mutexes and map sorting at the `UniLog` facade boundary (while downstream `flexible-logger` sinks use bounded channels and synchronized writers).
- **DLL-Based Core**: One library to rule them all—fixes applied to the Go core benefit all languages instantly.
- **Profile-Driven Logging Modes**: Supports both non-blocking async profiles (`standard`, `cloud`, `high_perf`, `async`) and synchronous/blocking profiles (`devel`, `minimal`, `audit`), with explicit `Flush()` / `UniLog_FlushEx()` across all languages.
- **Dynamic Configuration**: Real-time configuration updates with multiplexed subscriber routing, handle-tagged FFI callbacks, caller-owned `UniLog_Config_GetInto` reads, and explicit error-reporting `UniLog_Config_SetEx` writes.
- **State Inspection**: `GetLevel()` accessor across all facades for real-time verification of active log levels.
- **Lifecycle Management**: Explicit `.Close()` / RAII / context-manager teardown with lock-free in-flight session draining, callback goroutine synchronization, and refcounted shared config leases.

## 📊 Operational Profiles

Universal Logger uses "prescribed strategies" to ensure the right balance of reliability and performance for every use case.

| Profile | Config | Logger | Connection Strategy | Mode | Use Case |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Local Dev** | `standalone` | `devel` | Standard | Blocking | Rapid local iteration. |
| **Production** | `production` | `standard` | Standard | Non-Blocking | General multi-sink logging. |
| **Audit** | `production` | `audit` | **Critical** | **Indefinite** | Local `fsync` audit trail + blocking TCP stream (no server-ACK). |
| **Cloud Native** | `production` | `cloud` | Standard | Non-Blocking | Microservices / K8s (Async JSON + TCP). |
| **High Load** | `production` | `high_perf` | **Performance** | Non-Blocking | Low-latency telemetry (Async SafeSocket TCP / Cap'n Proto). |
| **Fully Async** | `production` | `async` *(alias: `no_lock`)* | **Performance** | Non-Blocking | Non-blocking caller I/O across console, file, and TCP sinks. |
| **Testing** | `test` | `minimal` | Standard | Blocking | CI/CD environments. |
| **Monitor** | `staging` | `notif_logger` | Standard | Non-Blocking | Remote health monitoring. |

### 🛡️ Reliability & Connection Modes
Starting in **v1.1.7**, connection management is profile-driven:
- **Blocking**: Wait for a successful connection before starting the service (standard for dev/test).
- **Non-Blocking**: Start the application immediately; the logger connects in the background.
- **Indefinite**: Used by the `Audit` profile. It retries TCP reconnection indefinitely with exponential backoff and jitter, paired with per-write local file `fsync` (`SyncOnWrite`). Note that `log-server` receives logs over a one-way framed Cap'n Proto stream without per-record application ACKs; local disk durability is guaranteed by `fsync`, while remote server delivery is synchronous best-effort TCP transmission.

## 🛠️ Project Structure

- `src/`: Go core and CGO bridge implementation.
- `libunilog/`: Canonical generated CGO shared library and single-source header (`libunilog.h`, `libunilog.dylib`/`.so`/`.dll`).
- `unilog/`: Consolidated native language facades:
  - `unilog/python/`: Python facade (`UniLog`, `ConfigUpdateListener`) with weak-reference listener cleanup.
  - `unilog/rust/`: Rust `unilog-rs` crate with per-handle callback registry and panic containment.
  - `unilog/vba/`: Excel/Access integration via Windows Message Pump and caller-owned buffer queries.
  - `unilog/cpp/`: C++ RAII wrapper header compiling directly against `libunilog/libunilog.h`.

## 🚀 Quick Start (Shared Library)

To use the logger in any language, ensure `libunilog.dll` is in your `PATH` or application directory.

```go
import (
	unilog "github.com/Bastien-Antigravity/universal-logger/src/bootstrap"
)

// Go Native Bootstrap
cfg, logger := unilog.Init("my-service", "standalone", "standard", "INFO", false, nil)
```

## 📜 Maintenance

This project centralizes operational alignment:
- **One Engine**: All bug fixes in `Distributed-Config` or `Flexible-Logger` are encapsulated in the DLL.
- **Standardized Leveling**: Log level parsing and dynamic updates are consistent across all FFI boundaries.
- **Field Mapping**: Automatically links `Distributed-Config` capabilities to `Flexible-Logger` requirements.
