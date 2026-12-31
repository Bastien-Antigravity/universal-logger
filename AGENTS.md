---
microservice: universal-logger
type: rules
status: active
tags:
- '#service/universal-logger'
- '#domain/observability'
- '#layer/library'
- '#type/rules'
- '#state/active'
- '#zone/3-fleet'
---

# AGENTS.md: `universal-logger`

## Service Mission & Architecture Role
`universal-logger` is the Tier-2 polyglot logging and configuration facade across the Bastien-Antigravity ecosystem. It orchestrates `distributed-config` and `flexible-logger`, owns structured key-value metadata enrichment (`AddMetadata`, `SetMetadata`, `GetMetadata`), and exports a single compiled Go shared library (`libunilog`) containing both **UniLog C ABI v2** and the full **embedded `DistConf` C ABI v1** surface for Python, Rust, C++17, and Excel/VBA.

- **Ecosystem Role**: Tier-2 polyglot logging facade & single-runtime FFI library (`ADR-002`, `ADR-006`, `ADR-009`).
- **Underlying Sinks (via `flexible-logger`)**: Console, Rolling File (`local.<svc>.log_dir`), and Network (`safe-socket` `auto-hello` TCP/mTLS to `log-server:9020` and `notif-server:1026`).
- **Canonical Shared Library**: `libunilog/libunilog.{dylib,so,dll}` + self-contained `libunilog/libunilog.h` (zero local `#include "..."`).
- **Local Dev Symlink**: Root `standalone.yaml -> ../docker-deployment/modes/local/config/native.yaml` (never depended upon by Zone-1 unit tests).

## Key Build & Test Commands
```bash
# Build shared CGO library & self-contained header
make build-lib

# Standalone Go vet, build & race suite (CI-identical)
make verify-standalone

# Reproducible facade benchmarks (-benchmem)
make bench

# Full 4-language test suite + strict 42-symbol ABI parity audit
make test
```

## AI Development & Integration Invariants
1. **Strict SoC & Zero Recursive Self-Logging**: Never move metadata maps down into `flexible-logger` and never emit internal bridge/bootstrap faults via `session.Logger.*`; always use `flexible-logger/src/error_handler.ReportInternal*`.
2. **Cold-Path Fail-Fast & Zero Env/Fallback Leaks (`UNILOG_ENV_OR_FALLBACK_LEAK`)**: Never read `os.Getenv` / `os.LookupEnv` in Go outside `src/cgo_bridge/` (which syncs C-level env vars for `c-shared` runtimes). Always require non-empty `app_name`, strict canonical log levels (`ParseLevelStrict` / `LogLevel.from_str`), and `BootstrapOptions.AppConfig` propagation.
3. **Self-Contained `libunilog.h` & Safe Memory Ownership**: Keep `UNILOG_CGO_TYPES_H`, `UNILOG_NOTIF_TYPES_H`, and `UNILOG_DISTCONF_HELPERS_H` in one file each with zero local `#include "..."`. Never reintroduce `UniLog_Config_Get_Safe`; use `UniLog_Config_GetInto` or `UniLog_Config_Get` + `UniLog_FreeString`.
4. **Zero-UAF Atomic Level Pointer (`UniLog_GetLevelPtr`)**: Every polyglot wrapper must clear its cached level pointer **before** calling `UniLog_Close`, and `closeSession` must free `levelSlot` **last** after draining calls and callback pumps.
5. **Bastien Coding Rituals**: Triple-Block headers (`ESSENTIAL PROCESS` with explicit boundary failure policy, `DATA FLOW`, `KEY PARAMETERS`), 77-dash dividers in Go/C++/C, 95-dash dividers in Python/Rust/VBA, 4-block Go imports, and granular single-line camelCase Python stdlib/external imports.
