package main

// =============================================================================
// ESSENTIAL PROCESS:
// CGO export functions for polyglot logging, caller stack injection, metadata
// mutation, atomic level pointer exposure (UniLog_GetLevelPtr), level controls,
// and observable flushing. Boundary Failure Policy: Reject closed/invalid handles
// via lock-free session guard; emit isolated error_handler diagnostics on invalid
// level, malformed metadata JSON, or flush failures (zero recursive self-logging).
//
// DATA FLOW:
//   1. Acquires active FacadeSession via lock-free atomic guard.
//   2. Short-circuits suppressed log severities before C-to-Go string conversion.
//   3. Exposes live atomic C-heap level pointer (UniLog_GetLevelPtr) for ~1ns client gating.
//   4. Dispatches events through utils.LogWithMetadata and exposes explicit flush status.
//
// KEY PARAMETERS:
//   - UniLog_LogWithMetadata: Central logging bridge across C ABI v2.
//   - UniLog_GetLevelPtr / UniLog_SetLevel / UniLog_GetLevel: Runtime log level controls.
//   - UniLog_Flush / UniLog_FlushEx: Drains buffered sink entries with observable error status.
// =============================================================================

import "C"

import (
	"encoding/json"
	"fmt"

	"github.com/Bastien-Antigravity/universal-logger/src/utils"

	error_handler "github.com/Bastien-Antigravity/flexible-logger/src/error_handler"
	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// -----------------------------------------------------------------------------

//export UniLog_LogWithMetadata
func UniLog_LogWithMetadata(handle uintptr, level int, msg, file, line, function, module *C.char) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	lvl := logger_models.Level(level)
	if session.Logger == nil || lvl < session.Logger.GetLevel() {
		return
	}

	utils.LogWithMetadata(
		session.Logger,
		lvl,
		C.GoString(msg),
		C.GoString(file),
		C.GoString(line),
		C.GoString(function),
		C.GoString(module),
	)
}

// -----------------------------------------------------------------------------

//export UniLog_GetLevelPtr
func UniLog_GetLevelPtr(handle uintptr) *C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return nil
	}
	defer session.release()

	return session.levelSlot
}

// -----------------------------------------------------------------------------

//export UniLog_SetLevel
func UniLog_SetLevel(handle uintptr, level int) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if level < int(logger_models.LevelDebug) || level > int(logger_models.LevelCritical) {
		error_handler.ReportInternalWarning("UniLog.CGO", "UniLog_SetLevel", fmt.Sprintf("ignoring out-of-range log level %d", level))
		return
	}
	lvl := logger_models.Level(level)
	if session.Logger != nil {
		session.Logger.SetLevel(lvl)
	}
	session.storeLevel(lvl)
}

// -----------------------------------------------------------------------------

//export UniLog_GetLevel
func UniLog_GetLevel(handle uintptr) int {
	session, ok := acquireSession(handle)
	if !ok {
		return 0
	}
	defer session.release()

	if session.Logger != nil {
		return int(session.Logger.GetLevel())
	}
	return 0
}

// -----------------------------------------------------------------------------

//export UniLog_AddMetadata
func UniLog_AddMetadata(handle uintptr, key, value *C.char) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if session.Logger != nil && key != nil && value != nil {
		session.Logger.AddMetadata(C.GoString(key), C.GoString(value))
	}
}

// -----------------------------------------------------------------------------

//export UniLog_SetMetadata
func UniLog_SetMetadata(handle uintptr, jsonMetadata *C.char) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if session.Logger == nil || jsonMetadata == nil {
		return
	}
	var metadata map[string]string
	if err := json.Unmarshal([]byte(C.GoString(jsonMetadata)), &metadata); err != nil {
		error_handler.ReportInternalWarning("UniLog.CGO", "UniLog_SetMetadata", fmt.Sprintf("ignored malformed JSON payload: %v", err))
		return
	}
	session.Logger.SetMetadata(metadata)
}

// -----------------------------------------------------------------------------

//export UniLog_FlushEx
func UniLog_FlushEx(handle uintptr) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.int(unilogErrInvalidHandle)
	}
	defer session.release()

	if session.Logger == nil {
		return C.int(unilogErrGeneric)
	}
	if fl, ok := session.Logger.(interface{ Flush() error }); ok {
		if err := fl.Flush(); err != nil {
			error_handler.ReportInternalError("UniLog.CGO", "UniLog_FlushEx", err, "")
			return C.int(unilogErrGeneric)
		}
	}
	return C.int(unilogOK)
}

// -----------------------------------------------------------------------------

//export UniLog_Flush
func UniLog_Flush(handle uintptr) {
	_ = UniLog_FlushEx(handle)
}
