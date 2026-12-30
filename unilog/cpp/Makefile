# =============================================================================
# ESSENTIAL PROCESS:
# Makefile compiling and executing the C++17 UniversalLogger unit test suite
# linked against canonical ../../libunilog/libunilog.{so,dylib}.
#
# DATA FLOW:
#   1. Builds libunilog shared library via root Makefile if stale/missing.
#   2. Compiles test_unilog.cpp with -std=c++17 -Wall -Wextra and executes it.
#
# KEY PARAMETERS:
#   - TEST_TARGET: Compiled C++17 unit test binary (test_unilog).
# =============================================================================

UNAME_S := $(shell uname -s)
ifeq ($(UNAME_S),Darwin)
    LIB_EXT := dylib
else
    LIB_EXT := so
endif

LIB_DIR := ../../libunilog
LIB_NAME := unilog
TEST_TARGET := test_unilog
CORE_SRC := $(wildcard ../../src/cgo_bridge/*.go ../../src/cgo_bridge/*.c)

CXX := g++
CXXFLAGS := -std=c++17 -Wall -Wextra -Wno-unused-function -I$(LIB_DIR)
LDFLAGS := -L$(LIB_DIR) -l$(LIB_NAME)

ifeq ($(UNAME_S),Darwin)
    LDFLAGS += -Wl,-rpath,@loader_path/$(LIB_DIR)
else
    LDFLAGS += -Wl,-rpath,'$$ORIGIN/$(LIB_DIR)'
endif

.PHONY: all clean test

all: $(TEST_TARGET)

$(LIB_DIR)/libunilog.$(LIB_EXT) $(LIB_DIR)/libunilog.h: $(CORE_SRC)
	@echo ">>> Building Go shared library (CGO) via root Makefile..."
	@$(MAKE) -C ../.. build-lib

$(TEST_TARGET): test_unilog.cpp UniversalLogger.hpp $(LIB_DIR)/libunilog.h
	$(CXX) $(CXXFLAGS) test_unilog.cpp -o $(TEST_TARGET) $(LDFLAGS)

clean:
	rm -f $(TEST_TARGET)
	rm -rf *.dSYM

test: $(TEST_TARGET)
	export DYLD_LIBRARY_PATH=$(LIB_DIR):$$DYLD_LIBRARY_PATH && \
	export LD_LIBRARY_PATH=$(LIB_DIR):$$LD_LIBRARY_PATH && \
	./$(TEST_TARGET)
