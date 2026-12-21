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

# Features & Behavior: universal-logger

This document tracks the core capabilities, FFI memory ownership policies, and BDD-style behavioral contracts of the `universal-logger` repository.

---

## 🚀 Core Capabilities

*   **Unified Polyglot Engine**: Employs a single compiled Go dynamic library (`libunilog`) and canonical header (`libunilog/libunilog.h`) to orchestrate configuration and logging across Go, Python, Rust, C++, and Excel/VBA.
*   **Caller-Owned Config Access (`UniLog_Config_GetInto`)**: Copies configuration values directly into caller-provided buffers with exact required-size negotiation, eliminating shared-buffer read races and heap allocations (with `UniLog_Config_Get_Safe` retained for legacy single-threaded VBA STA callers).
*   **Unified Library Deallocation (`UniLog_FreeString`)**: All heap-allocated strings returned across FFI (`UniLog_Config_Get`, Windows VBA `PostMessageA` payloads) are freed by the shared library allocator across Python (`c_void_p` + `finally`), Rust, C++, and VBA.
*   **Cold-Path FFI Input Cleaning**: Strips embedded null-bytes (`\x00`) and trims surrounding whitespace from session initialization profile strings (`UniLog_Init`, `DistConf_New`) while keeping steady-state log dispatch free of redundant scanning.
*   **Ecosystem Telemetry Parity**: Fully supports all canonical log levels (`DEBUG=1` through `CRITICAL=11`) and observable `Flush()` / `UniLog_FlushEx()` plus `UniLog_Config_SetEx()` error codes across every binding.
*   **Rust Caller Capture & Per-Handle Callbacks**: `unilog-rs` helper methods use `#[track_caller]` for call-site file/line attribution, store callbacks per session handle (never globally), and guard FFI callback boundaries with `catch_unwind`.
*   **Asynchronous Live Config Updates**: Supports multiplexed configuration updates with serialized FIFO per-session callback pumps, synchronized Python `_min_level` short-circuiting, and weak-referenced `ConfigUpdateListener` teardown.

---

## 🛡️ FFI Memory Ownership Protocols

Dynamic boundaries across languages are highly vulnerable to garbage collection desynchronizations and memory leaks. The `universal-logger` enforces three strict memory-safety rules:

### Rule 1: Caller-Owned Config Buffers (`UniLog_Config_GetInto`)
*   **Given**: A VBA, C++, Rust, or Python caller reading configuration values without C-heap allocations.
*   **When**: The query goes through `UniLog_Config_GetInto(handle, section, key, outBuf, capacity, &required)`.
*   **Then**: The Go core copies directly into the caller-provided buffer (or returns `UNILOG_ERR_BUFFER_TOO_SMALL` with exact `required` size), avoiding both C-heap leaks and concurrent static-buffer overwrites. (`UniLog_Config_Get_Safe` remains available only for single-threaded synchronous VBA callers.)

### Rule 2: Library-Owned Deallocation (`UniLog_FreeString`)
*   **Given**: A Python, Rust, C++, or VBA consumer reading a dynamically allocated string from `UniLog_Config_Get` or `PostMessageA`.
*   **When**: Decoding completes.
*   **Then**: The consumer frees the pointer exclusively via `UniLog_FreeString(ptr)` (using `c_void_p` + `finally` in Python) so allocation and deallocation always share the same CRT allocator.

### Rule 3: Cold-Path Profile Sanitization (`sanitizeFFIString`)
*   **Given**: A native wrapper invoking `UniLog_Init` or `DistConf_New`.
*   **When**: Profile names contain leading/trailing whitespace or embedded null-bytes.
*   **Then**: The Go core runs `sanitizeFFIString` once at session creation to normalize profile names without penalizing the steady-state logging hot path.

---

## 📋 Cross-Language Feature Matrix

| Feature | Go Core | Python Facade | Rust Wrapper | C++ RAII | VBA / Excel |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **FFI Input Cleaning** | ✅ Native | ✅ Via CGO | ✅ Via CGO | ✅ Via CGO | ✅ Via CGO |
| **Config Read (Standard)** | ✅ Native | ✅ Manual Free | ✅ FFI | ✅ FFI | ❌ Not Recommended |
| **Config Read (Safe Buffer)**| ✅ Native | ✅ Supported | ✅ Supported | ✅ Supported | ✅ Enforced (Static) |
| **Async Config Updates** | ✅ Native | ✅ Async Iterator | ✅ FFI Callback | ✅ FFI Callback | ❌ Message Pump Only |
| **Log Level Parity** | ✅ 11 Levels | ✅ 11 Levels | ✅ 11 Levels | ✅ 11 Levels | ✅ 11 Levels |
| **Trace Metadata Injection** | ✅ Zero-Alloc | ✅ Dynamic Dict | ✅ Struct | ✅ RAII Context | ✅ Dict Helper |

---

## ⚙️ Behavior Specifications (BDD Contracts)

### Feature: Configuration Lookups

#### BDD-001: Caller-Owned Config Lookups
```gherkin
Given a VBA or native C/C++ session querying configuration values
When "GetConfig" or "try_get_config" is invoked
Then the query resolves via "UniLog_Config_GetInto" into a caller-owned buffer
And oversized values return UNILOG_ERR_BUFFER_TOO_SMALL with the exact required length for one-shot resize
And no dynamic C-heap allocations or shared static buffer races occur.
```

#### BDD-002: Python Memory Isolation
```gherkin
Given an active Python asyncio loop executing 50,000 queries
When "get_config" is invoked
Then the raw dynamic C pointer must be returned as "c_void_p"
And the value must be safely decoded to a Python string
And the pointer address must be explicitly deallocated using "UniLog_FreeString"
And virtual memory RSS growth must remain below 0.5 MB.
```

#### BDD-003: Robust FFI Input Validation
```gherkin
Given a client library invoking "UniLog_Init"
When a profile name contains leading/trailing whitespaces or embedded null-bytes (e.g. "  standalone\x00  ")
Then "sanitizeFFIString" must clean the string to "standalone"
And the Go bootstrap engine must initialize successfully.
```
