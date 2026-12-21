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

# Architecture Overview: universal-logger

This document provides the definitive architectural design, layered facade topologies, FFI boundary specifications, and thread-safe resource lifecycles of the `universal-logger` repository.

---

## 🏗️ Architectural Philosophy & Layered Facade

The `universal-logger` adheres to a strict **Layered Facade** architectural pattern. At its core is a Go-native central telemetry engine that consolidates connection management, resilience retry pipelines, and high-throughput serialization. This core is compiled into a single shared dynamic library (`.dll`, `.so`, `.dylib`) and exposed via a stable C ABI with pre-conversion severity gating and library-owned memory management (`UniLog_FreeString` / `UniLog_Config_GetInto`).

Native language facades wrap this raw boundary, providing idiomatic APIs tailored for Python, Rust, C++, and VBA without re-implementing transport and aggregation complexity in each runtime.

```mermaid
flowchart TD
    %% Styles
    classDef facade fill:#e3f2fd,stroke:#1565c0,stroke-width:2px,color:#0d47a1;
    classDef bridge fill:#fff8e1,stroke:#fbc02d,stroke-width:2px,color:#f57f17;
    classDef memory fill:#f3e5f5,stroke:#8e24aa,stroke-width:2px,color:#4a148c;
    classDef core fill:#e8f5e9,stroke:#2e7d32,stroke-width:2px,color:#1b5e20;

    subgraph Facades [Native Language Facades]
        Py[Python asyncio Facade]:::facade
        VBA[VBA Excel Proxy]:::facade
        Rs[Rust unilog-rs Crate]:::facade
        Cpp[C++ RAII class]:::facade
    end
    style Facades fill:#edf7ff,stroke:#82b1ff,stroke-width:2px

    subgraph FFI_Boundary [CGO / FFI Bridge boundary]
        direction TB
        Sanitizer["sanitizeFFIString<br>(Cold-Path Init & Profile Cleaning)"]:::bridge
        BufferGate{Entrypoint Gate}:::bridge
        
        %% Paths
        Sanitizer --> BufferGate
    end
    style FFI_Boundary fill:#fffde7,stroke:#fff176,stroke-width:2px

    subgraph Memory_Hardening [Memory Hardening Layer]
        direction TB
        GetInto["UniLog_Config_GetInto<br>Caller-owned buffer queries"]:::memory
        FreeStr["UniLog_FreeString<br>Library-owned C-heap deallocation"]:::memory
    end
    style Memory_Hardening fill:#faf5ff,stroke:#d8b4fe,stroke-width:2px

    subgraph Go_Core [Central Telemetry Engine]
        direction TB
        Bootstrap[Unified Bootstrap Logic]:::core
        Unilog[flexible-logger Core]:::core
        Distconf[distributed-config Core]:::core
        
        Bootstrap --> Distconf
        Distconf --> Unilog
    end
    style Go_Core fill:#f1f8e9,stroke:#aed581,stroke-width:2px

    %% Direct Bindings
    Py -->|c_void_p Pointer| Sanitizer
    VBA -->|PtrSafe Address| Sanitizer
    Rs --> Sanitizer
    Cpp --> Sanitizer
    
    BufferGate -->|Caller Buffer Path| GetInto
    BufferGate -->|Allocated String Path| FreeStr
    
    GetInto --> Go_Core
    FreeStr --> Go_Core
```

---

## 🛠️ Key Architectural Components

### 1. Compiled Go Core Engine (`src/`)
The central engine orchestrates active telemetry and configuration configurations:
*   **Unified Bootstrap**: Aligns discovery secrets, environment parameters, and profile parsing. It implements standard **Dependency Injection**, allowing a single `distributed-config` instance to be shared across logging contexts.
*   **Unified Caller Attribution & Lock-Free Metadata**: `UniLog` routes both `Log()` and all severity helpers through `logInternal` (`SetCallerSkip(2)`) so caller frames resolve to application code rather than facade wrappers. `SetMetadata` and `AddMetadata` pre-compute a sorted suffix snapshot stored in `atomic.Pointer`, enabling lock-free hot-path gating and formatting.
*   **Defensive Marshaling**: Implements strict YAML tags (`yaml:"-"`) on internal telemetry channels to guarantee that file loading does not trigger runtime thread panics.
*   **Asynchronous Queues & Safe Teardown**: Decouples active processes from logging I/O. Explicit `.Close()` unbinds `LocalNotifier` queues before closing owned channels so concurrent callers cannot panic.

### 2. FFI Boundary & Cold-Path Input Sanitizer (`sanitizeFFIString`)
CGO serves as the gatekeeper between native system runtimes and the Go runtime:
*   **Cold-Path Profile Sanitization**: On session boot (`UniLog_Init` and `DistConf_New`), `sanitizeFFIString` strips leading/trailing whitespace and embedded null bytes (`\x00`) so configuration and logger profile lookups match cleanly without imposing extra scanning overhead on the steady-state logging hot path.
*   **Hot-Path Severity Gating & Atomic Lifecycle**: `UniLog_LogWithMetadata` acquires a lock-free atomic session reference and short-circuits suppressed levels before allocating `C.GoString` copies; `UniLog_Close` drains all in-flight operations and background callback goroutines before closing sinks or releasing refcounted shared config leases.

### 3. Native Language Facades
Each wrapper provides client features that align with its runtime expectations:
*   **Python**: Integrates `ctypes` bindings with native `asyncio` loop callbacks, cached `_min_level` hot-path short-circuiting, `WeakSet`-backed `ConfigUpdateListener` cleanup (`aclose()` / `async with`), and `UniLog_FreeString` deallocation.
*   **Rust**: Bundled in `unilog-rs` using `#[track_caller]` (`std::panic::Location::caller()`) on all 11 severity helpers plus matching macros, per-handle callback registries (`UniLog_OnConfigUpdateEx` / `UniLog_RegisterNotifCallbackEx`) wrapped in `catch_unwind`, `UniLog_FreeString`, explicit `flush()` / `try_set_config()`, and RAII `Drop` cleanup.
*   **C++**: Compiles directly against `libunilog/libunilog.h`, providing RAII + move semantics, all 11 log levels, caller-capturing macros, `UniLog_FreeString`, caller-owned `try_get_config()`, `bool set_config()`, `bool flush()`, and handle-aware callbacks.
*   **VBA / Excel**: Employs a **Windows Message-Based Proxy** via a hidden `HWND_MESSAGE` message window that unregisters its `HWND` from Go (`UniLog_RegisterVBAWindow handle, 0, 0`) and drains queued messages via `PeekMessageA` before destroying the window, plus caller-owned `UniLog_Config_GetInto` queries.

---

## 🔒 Concurrency, Thread Safety & Performance

*   **Lock-Free Session Guard & Serialized Callbacks**: Active session handles live in `sync.Map` with lock-free atomic in-flight refcounting (`acquireSession` / `release` / `closeAndWait`), while live configuration and notification callbacks run on dedicated per-session FIFO goroutines drained synchronously by `UniLog_Close`.
*   **Integer Handle Routing**: Telemetry invocations routing across the CGO boundary pass lightweight `uintptr` session handles rather than raw Go pointers.
*   **Profile-Specific Delivery Semantics**: Async profiles (`standard`, `cloud`, `high_perf`, `async`) enqueue entries onto bounded ring buffers in `flexible-logger`, while blocking profiles (`devel`, `minimal`, `audit`) write synchronously to their configured sinks. Python `async_*` methods offload the C call to the asyncio executor to avoid stalling the event loop.

---

## ♻️ Resource Lifecycle & Memory Hardening

Dynamic memory boundaries across languages require explicit ownership contracts. The repository enforces three memory-safety protocols:

### 1. Library-Owned Deallocation (`UniLog_FreeString`)
*   **The Risk**: Calling consumer-side `free()` on strings allocated inside `libunilog` breaks on platforms with mismatched CRTs (such as MinGW DLLs consumed by MSVC C++/Rust), and Python `c_char_p` return types drop raw heap addresses.
*   **Hardening**: `UniLog_Config_Get` returns a heap-allocated string freed exclusively via `UniLog_FreeString(ptr)` across Python (`c_void_p` + `finally`), Rust, C++, and VBA:
    ```python
    res_ptr = lib.UniLog_Config_Get(self._handle, section, key)
    try:
        if res_ptr:
            return ctypeStringAt(res_ptr).decode('utf-8')
        return default
    finally:
        lib.UniLog_FreeString(res_ptr)
    ```

### 2. Caller-Owned Buffer Queries (`UniLog_Config_GetInto`) & Legacy Single-Thread VBA Buffer
*   **Preferred Path**: `UniLog_Config_GetInto(handle, section, key, outBuf, capacity, &required)` writes directly into caller-owned memory (returning `UNILOG_ERR_BUFFER_TOO_SMALL` and exact `required` byte count when resizing is needed), eliminating both heap allocations and shared-buffer races.
*   **Legacy Compatibility**: `UniLog_Config_Get_Safe` retains the static `vba_buffer[4096]` solely for single-threaded synchronous VBA callers (writes are mutex-serialized, while concurrent multi-thread callers should always use `UniLog_Config_GetInto` or `UniLog_Config_Get`).

### 3. Native RAII & Shared Config Lease Cleanup
Client wrappers close their handles deterministically, and borrowed `configHandle` sessions hold reference-counted leases so closing an original owner does not invalidate still-active sibling sessions:
*   **Rust**: `Drop` calls `UniLog_Close` first (draining callbacks) and then removes only its own handle from the per-session callback registries.
*   **C++**: Move-only RAII destructor invokes `UniLog_Close`.
*   **Python**: Explicit `.close()` / `with` / `async with` drains callbacks and clears listener references (`__del__` acts as fallback).
