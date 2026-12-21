package main

// =============================================================================
// ESSENTIAL PROCESS: CGO export functions for polyglot logging, caller stack injection, metadata mutation, level controls, and observable flushing. Failure policy: Reject closed/invalid handles via lock-free session guard; log and return UNILOG_ERR_* on flush failures.
//
// DATA FLOW:
//   1. Acquires active FacadeSession via lock-free atomic guard.
//   2. Short-circuits suppressed log severities before C-to-Go string conversion.
//   3. Dispatches events through utils.LogWithMetadata and exposes explicit flush status.
//
// KEY PARAMETERS:
//   - UniLog_LogWithMetadata: Central logging bridge across the C ABI.
//   - UniLog_SetLevel / UniLog_GetLevel: Runtime log level controls.
//   - UniLog_Flush / UniLog_FlushEx: Drains buffered sink entries with observable error status.
// =============================================================================

/*
#ifndef UNILOG_CGO_TYPES_H
#define UNILOG_CGO_TYPES_H
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#define UNILOG_OK                   0
#define UNILOG_ERR_GENERIC          1
#define UNILOG_ERR_INVALID_HANDLE   2
#define UNILOG_ERR_KEY_NOT_FOUND    3
#define UNILOG_ERR_VALIDATION       4
#define UNILOG_ERR_BUFFER_TOO_SMALL 5
#define UNILOG_ERR_CLOSED           6
#define UNILOG_ERR_INVALID_INPUT    7

typedef void (*config_update_cb)(const char* json_data);
typedef void (*UniLogConfigCallbackEx)(uintptr_t handle, const char* json_data);
#endif
*/
import "C"

import (
	"encoding/json"

	"github.com/Bastien-Antigravity/universal-logger/src/utils"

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

//export UniLog_SetLevel
func UniLog_SetLevel(handle uintptr, level int) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if session.Logger != nil {
		session.Logger.SetLevel(logger_models.Level(level))
	}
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
		session.Logger.Warning("UniLog_SetMetadata ignored malformed JSON payload: %v", err)
		return
	}
	session.Logger.SetMetadata(metadata)
}

// -----------------------------------------------------------------------------

//export UniLog_FlushEx
func UniLog_FlushEx(handle uintptr) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.UNILOG_ERR_INVALID_HANDLE
	}
	defer session.release()

	if session.Logger == nil {
		return C.UNILOG_ERR_GENERIC
	}
	if fl, ok := session.Logger.(interface{ Flush() error }); ok {
		if err := fl.Flush(); err != nil {
			session.Logger.Error("UniLog_FlushEx failed: %v", err)
			return C.UNILOG_ERR_GENERIC
		}
	}
	return C.UNILOG_OK
}

// -----------------------------------------------------------------------------

//export UniLog_Flush
func UniLog_Flush(handle uintptr) {
	_ = UniLog_FlushEx(handle)
}
