---
microservice: universal-logger
type: testing-playbook
status: active
tags:
- '#service/universal-logger'
- '#type/testing-playbook'
- '#state/active'
- '#zone/3-fleet'
---

# Testing Guide: `universal-logger`

`universal-logger` enforces the Bastien-Antigravity strict **2-Zone Test Boundary**:
- **Zone 1 (Standalone Unit, Race, Benchmark & Polyglot FFI Tests)**: 100% self-contained inside this repository using temporary YAML fixtures (`t.TempDir()`, `tempfile.TemporaryDirectory`, `std::env::temp_dir()`) + `CONFIG_PATH` / `LOG_DIR`. Passes in single-repo GitHub Actions checkouts with zero sibling checkouts.
- **Zone 2 (Cross-Repository Drop-In & SoC Scenarios)**: Lives in `sandbox-testing/02-Scenarios/go/universal_logger_dropin_test.go`, verifying real drop-in interoperability across `safe-socket`, `distributed-config`, `flexible-logger`, and `microservice-toolbox`.

---

## 1. Zone-1 Verification Commands

### Build Canonical Shared Library (`libunilog`)
```bash
make build-lib
```
Produces `libunilog/libunilog.{dylib,so,dll}` and `libunilog/libunilog.h` (verified self-contained with zero local `#include "..."` directives).

### Go Standalone Vet, Race Suite & Benchmarks
```bash
# Standalone CI-identical verification (GOWORK=off)
make verify-standalone

# Reproducible facade hot-path benchmarks
make bench
```
Packages covered:
- `src/utils`: `LogWithMetadata` unwrapping, `ParseLevelStrict` alias rejection.
- `src/logger`: Lock-free metadata concurrency, `SetCallerSkip(2)` caller attribution, `Close()` queue unbinding, `Flush()`, 0-arg literal-`%` safety, `SetOnLevelChange` & queue rebind, and `BenchmarkUniLog_*`.
- `src/bootstrap`: `InitE` / `InitWithOptionsE` fail-fast validation, `AppConfig` `local.<svc>.log_dir` propagation, strict live `logger.level` hot-reload, local notifier wiring, and network reconnect resilience.
- `src/cgo_bridge`: Lock-free `FacadeSession` concurrent acquire/release/close draining, refcounted `configLease`, atomic `levelSlot` live sync, and borrowed `distconf_bridge` session refcounting under `-race`.

### Python SDK Tests & Lint (`unilog/python/`)
```bash
ruff check --select F401,F811,F821,F841 unilog/python scripts/parity-audit.py
PYTHONPATH="$PWD/unilog/python" pytest -v unilog/python
```
Covers:
- `test_unilog.py`: All 11 active levels, metadata, dynamic transitions, `flush()` / closed-session errors, ABI v2 handshake + mismatch rejection, live `_level_ptr` sync without `on_config_update`, fail-fast empty `app_name` & invalid level aliases, and embedded `DistConf` C ABI v1 parity (`DistConf_GetABIVersion`, `DistConf_IsValid`, empty-string `DistConf_Get`).
- `test_async_logging.py`: Non-blocking `asyncio` responsiveness & stack capture.
- `test_metadata_capture.py`: `sys._getframe` caller attribution.
- `test_unified_callback.py`: Sync callbacks, `async for` listeners, `WeakSet` cleanup, `aclose()`, and local notification callbacks.
- `test_leak_comparison.py`: Hermetic stdlib `resource.getrusage` memory verification of `UniLog_FreeString`.

### C++17 Header Wrapper Tests (`unilog/cpp/`)
```bash
make -C unilog/cpp clean test
```
Compiles `test_unilog.cpp` with `-std=c++17 -Wall -Wextra` against `libunilog/libunilog.h` and verifies empty `app_name` rejection, move semantics, live `should_log()` via `UniLog_GetLevelPtr`, `try_get_config()` buffer resize, handle-aware callbacks, zero-alloc `UNILOG_*` macros (`const char*` and `std::string`), `flush()`, and embedded `DistConf` C ABI v1 handshake.

### Rust Crate Tests (`unilog/rust/`)
```bash
cargo test --manifest-path unilog/rust/Cargo.toml --locked
```
Runs all 8 tests in `unilog/rust/src/tests.rs` (canonical levels, lifecycle, metadata, macros, config, `flush` / `try_set_config`, empty `app_name` + live `should_log()` + embedded `DistConf` C ABI v1, and multi-instance isolated callbacks with `catch_unwind` panic containment).

### Strict Polyglot ABI & Runtime Contract Audit
```bash
make audit
# Equivalent: python3 scripts/parity-audit.py
```
Audits all 7 contracts across 42 exported symbols (`20 UniLog_*` + `21 DistConf_*`, confirming zero `UniLog_Config_Get_Safe` and zero local header includes) across `libunilog.h`, Python AST, Rust `ffi.rs`, C++17 `UniversalLogger.hpp`, VBA 64-bit `UniversalLogger.bas`, numeric levels `1..11`, and live `ctypes` runtime behavior.

---

## 2. Zone-2 Cross-Repository Drop-In & SoC Scenarios

From `sandbox-testing/02-Scenarios`:
```bash
go test -v -race -run 'TestUniversalLoggerDropIn|TestFlexibleLoggerDropIn|TestMicroserviceToolboxLoggerDropIn|TestSafeSocketLoggerDropIn|TestDistributedConfigLoggerDropIn' ./go/...
```
`universal_logger_dropin_test.go` verifies:
1. **Compile-Time & Runtime SoC**: `*UniLog` and `interfaces.Logger` plug directly into `safe-socket`, `distributed-config`, `microservice-toolbox`, and `flexible-logger` with zero adapters; `universal-logger` exclusively owns metadata maps; closing foundation components never closes a caller-injected `UniLog`; `SetCallerSkip(2)` and 0-arg literal-`%` safety hold end-to-end.
2. **`AppConfig` Failover, Live Level Sync, Dual Alerts & Anti-Recursion**: `BootstrapOptions.AppConfig` drives `local.<svc>.log_dir` and live `log_server` failover without restarting `UniLog`; strict live `logger.level` hot-reload fires `SetOnLevelChange` and rejects `"WARN"`; `ERROR` delivers both remote Cap'n Proto `NotifierMsg` and local `NotifQueue` alerts; 100 framed transfers + 100 config reads trigger `< 40` log frames (zero hot-path recursion).

---

## 3. Unified Mechanical Fleet Audit
```bash
./fleet.sh audit --repo universal-logger --unreachable
```
Enforces `UNILOG_ENV_OR_FALLBACK_LEAK`, Go formatting (`gofmt`), Python manifest hygiene (`pyproject.toml`), dead-code checks, debloat structural complexity thresholds (`0` errors, `0` advisories), and zero test-count regression.
