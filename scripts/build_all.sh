#!/bin/bash
# =============================================================================
# ESSENTIAL PROCESS:
# Multi-language build orchestration script compiling Go core, CGO shared library,
# C++ binaries, Rust crates, and verifying Python installations.
#
# DATA FLOW:
# 1. Input: Ecosystem source code across all language subdirectories.
# 2. Logic: Runs build pipelines sequentially, halting on any failure.
# 3. Output: Compiled binary artifacts and deployment libraries.
#
# KEY PARAMETERS:
# - None
# =============================================================================

set -e

LOCAL_ONLY=false
for arg in "$@"; do
    case "${arg}" in
        --local-only)
            LOCAL_ONLY=true
            ;;
        *)
            echo "ERROR: Unknown argument '${arg}'. Supported options: --local-only" >&2
            exit 1
            ;;
    esac
done

# Configuration
PROJECT_ROOT=$(pwd)
LIB_DIR="${PROJECT_ROOT}/libunilog"
BRIDGE_DIR="./src/cgo_bridge"
IMAGE_NAME="unilog-cross-build"

echo ">>> Cleaning old binaries in ${LIB_DIR}..."
mkdir -p "${LIB_DIR}"
rm -f "${LIB_DIR}"/libunilog.{so,dylib,dll,h}

# -----------------------------------------------------------------------------
# 1. BUILD FOR macOS (Local)
# -----------------------------------------------------------------------------
echo ">>> Building for macOS (local)..."
go build -buildmode=c-shared -o "${LIB_DIR}/libunilog.dylib" "${BRIDGE_DIR}"

if [ "${LOCAL_ONLY}" = true ]; then
    echo ">>> Local-only build complete (--local-only requested). Artifacts are in: ${LIB_DIR}"
    ls -lh "${LIB_DIR}"/libunilog.*
    exit 0
fi

# -----------------------------------------------------------------------------
# 2. CHECK DOCKER DAEMON
# -----------------------------------------------------------------------------
if ! docker info > /dev/null 2>&1; then
    echo "ERROR: Docker daemon is not running. Cross-compilation for Linux and Windows requires Docker." >&2
    echo "Pass --local-only to build only the host macOS library, or start Docker Desktop and retry." >&2
    exit 2
fi

if [[ "$(docker images -q ${IMAGE_NAME} 2> /dev/null)" == "" ]]; then
    echo ">>> Building Docker cross-compilation image..."
    docker build -t ${IMAGE_NAME} -f scripts/Dockerfile.cross scripts/
else
    echo ">>> Docker image ${IMAGE_NAME} already exists. Skipping build."
fi


# -----------------------------------------------------------------------------
# 3. BUILD FOR LINUX (x86_64) via Docker
# -----------------------------------------------------------------------------
echo ">>> Building for Linux x86_64..."
docker run --rm -v "${PROJECT_ROOT}:/app" ${IMAGE_NAME} \
    "CGO_ENABLED=1 GOOS=linux GOARCH=amd64 CC=x86_64-linux-gnu-gcc \
    go build -buildmode=c-shared -o libunilog/libunilog.so ${BRIDGE_DIR}"

# -----------------------------------------------------------------------------
# 4. BUILD FOR WINDOWS (x86_64) via Docker
# -----------------------------------------------------------------------------
echo ">>> Building for Windows x86_64..."
docker run --rm -v "${PROJECT_ROOT}:/app" ${IMAGE_NAME} \
    "CGO_ENABLED=1 GOOS=windows GOARCH=amd64 CC=x86_64-w64-mingw32-gcc \
    go build -buildmode=c-shared -o libunilog/libunilog.dll ${BRIDGE_DIR}"

echo ">>> All builds complete! Artifacts are in: ${LIB_DIR}"
ls -lh "${LIB_DIR}"/libunilog.*
