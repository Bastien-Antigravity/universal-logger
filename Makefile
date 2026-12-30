# =============================================================================
# ESSENTIAL PROCESS: Unified build, benchmark, test, audit, and clean lifecycle orchestration.
#
# DATA FLOW:
#   1. Builds native Go packages and compiled CGO shared library (libunilog).
#   2. Executes unit, race, and -benchmem benchmark suites across Go, Python, C++17, and Rust.
#   3. Runs strict polyglot ABI/runtime parity audit against libunilog/libunilog.h.
#
# KEY PARAMETERS:
#   - build-lib / shared-lib: Compiles CGO shared library for polyglot runtimes.
#   - verify-standalone: Standalone GOWORK=off vet, build, and -race verification.
#   - bench: Runs reproducible -benchmem Go facade hot-path benchmarks.
#   - audit: Audits FFI symbol parity and runtime contracts across all polyglot targets.
# =============================================================================

VERSION := $(strip $(shell cat VERSION.txt))
$(if $(VERSION),,$(error VERSION.txt is missing or empty))

.PHONY: all build build-lib shared-lib core test bench verify-standalone audit version clean

all: build

version:
	@echo $(VERSION)

verify-standalone:
	@echo "Verifying standalone Go vet, build & race tests (GOWORK=off)..."
	GOWORK=off go vet ./...
	GOWORK=off go build ./...
	GOWORK=off go test -race -count=1 ./...

build-lib shared-lib core:
	@echo "Building CGO shared library libunilog (version $(VERSION))..."
	@mkdir -p libunilog
	@rm -f unilog/libunilog/libunilog.* unilog/python/unilog/libunilog.*
	@OS=$$(uname -s); \
	case "$$OS" in \
		Darwin) \
			go build -buildmode=c-shared -o libunilog/libunilog.dylib ./src/cgo_bridge; \
			install_name_tool -id @rpath/libunilog.dylib libunilog/libunilog.dylib 2>/dev/null || true ;; \
		MINGW*|MSYS*|CYGWIN*|Windows_NT) \
			go build -buildmode=c-shared -o libunilog/libunilog.dll ./src/cgo_bridge ;; \
		*) \
			go build -buildmode=c-shared -o libunilog/libunilog.so ./src/cgo_bridge ;; \
	esac

build: build-lib
	@echo "Building repository (version $(VERSION))..."
	go build ./...

bench:
	@echo "Running Go facade hot-path benchmarks (-benchmem)..."
	go test -bench=. -benchmem -count=1 ./src/logger/...

test:
	@echo "Running full polyglot tests (version $(VERSION))..."
	go vet ./...
	go test -v -race ./...
	pytest -v unilog/python
	make test -C unilog/cpp
	cd unilog/rust && cargo test --locked
	$(MAKE) audit

audit:
	@echo "Running polyglot parity audit..."
	python3 scripts/parity-audit.py

clean:
	@echo "Cleaning build artifacts..."
	rm -rf dist build bin *.egg-info target/ logs/ *.log src/bootstrap/logs/ unilog/python/logs/ unilog/cpp/logs/ unilog/cpp/test_unilog
	rm -f libunilog/*.dylib libunilog/*.so libunilog/*.dll libunilog/*.lib
	rm -f unilog/libunilog/*.dylib unilog/libunilog/*.so unilog/libunilog/*.dll
	rm -f unilog/python/unilog/libunilog.*
	find . -type d -name "__pycache__" -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -exec rm -rf {} +
