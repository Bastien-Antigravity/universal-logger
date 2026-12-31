---
microservice: universal-logger
type: testing-playbook
status: active
tags:
- '#service/universal-logger'
- '#type/testing-playbook'
- '#state/active'
- '#zone/3-fleet'
- '#ai/ignore'
---

# Testing Playbook: `universal-logger`

> Full testing & Zone-2 verification guide: [TESTING.md](../TESTING.md)

## Quick Verification Commands

```bash
# 1. Build canonical libunilog & self-contained libunilog.h
make build-lib

# 2. Standalone Go vet, build, -race tests, and -benchmem benchmarks
make verify-standalone
make bench

# 3. Polyglot SDK unit suites & 42-symbol ABI/runtime contract audit
PYTHONPATH="$PWD/unilog/python" pytest -v unilog/python
make -C unilog/cpp clean test
cargo test --manifest-path unilog/rust/Cargo.toml --locked
make audit

# 4. Zone-2 drop-in replacement & SoC scenario (from sandbox-testing/02-Scenarios)
go test -v -race -run 'TestUniversalLoggerDropIn' ./go/...

# 5. Mechanical fleet compliance, dead-code & debloat gate (from workspace root)
./fleet.sh audit --repo universal-logger --unreachable
```

## Key Contract Proofs
- **Go Core & CGO Bridge**: `src/utils`, `src/logger` (`-benchmem`), `src/bootstrap` (`InitE`/`InitWithOptionsE` + `AppConfig`), `src/cgo_bridge` (`FacadeSession` race drain, `levelSlot` atomic live sync, borrowed `distconf_bridge` refcounting).
- **Python**: `test_unilog.py`, `test_async_logging.py`, `test_metadata_capture.py`, `test_unified_callback.py`, and hermetic `resource.getrusage`-based `test_leak_comparison.py` (`UniLog_FreeString`).
- **C++17 & Rust**: Zero-warning `-std=c++17` `test_unilog.cpp` and `cargo test --locked` (`unilog/rust/src/tests.rs`) covering `UniLog_GetLevelPtr`, empty `app_name` fail-fast, and embedded `DistConf` C ABI v1.
- **Parity Audit (`scripts/parity-audit.py`)**: Verifies all 42 exported symbols, zero local `#include "..."` directives, removal of `UniLog_Config_Get_Safe`, numeric levels `1..11`, and live `ctypes` runtime behavior.
