//go:build !windows
// +build !windows

package main

// =============================================================================
// ESSENTIAL PROCESS: Non-Windows stub for VBA message pump functions ensuring cross-platform compilation and FFI callback dispatch. Failure policy: Skip dispatch cleanly if session is stopping.
//
// DATA FLOW:
//   1. Provides no-op fallback implementation for UniLog_RegisterVBAWindow outside Windows.
//   2. Routes configuration updates to registered single-arg and handle-aware FFI callbacks.
//
// KEY PARAMETERS:
//   - UniLog_RegisterVBAWindow: No-op stub outside Windows.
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

// C helpers to call configuration update callbacks
static void call_config_update_cb(config_update_cb cb, const char* json_data) {
    if (cb) {
        cb(json_data);
    }
}

static void call_config_update_cb_ex(UniLogConfigCallbackEx cb, uintptr_t handle, const char* json_data) {
    if (cb) {
        cb(handle, json_data);
    }
}
*/
import "C"

import "unsafe"

// -----------------------------------------------------------------------------

// UniLog_RegisterVBAWindow is a stub for non-Windows platforms.
//
//export UniLog_RegisterVBAWindow
func UniLog_RegisterVBAWindow(handle uintptr, hwnd uintptr, msgId uint32) {
	// No-op on macOS/Linux
}

// -----------------------------------------------------------------------------

// dispatchConfigurationUpdate routes a configuration update on non-Windows platforms
// to registered single-arg and handle-aware FFI callbacks.
func dispatchConfigurationUpdate(handle uintptr, session *FacadeSession, jsonData string) {
	if session == nil || session.isStopping() {
		return
	}

	session.mu.Lock()
	cbPtr := session.ConfigCallback
	cbExPtr := session.ConfigCallbackEx
	session.mu.Unlock()

	if session.isStopping() {
		return
	}

	if cbPtr != nil {
		cStr := C.CString(jsonData)
		C.call_config_update_cb(C.config_update_cb(cbPtr), cStr)
		C.free(unsafe.Pointer(cStr))
	}

	if cbExPtr != nil {
		cStr := C.CString(jsonData)
		C.call_config_update_cb_ex(C.UniLogConfigCallbackEx(cbExPtr), C.uintptr_t(handle), cStr)
		C.free(unsafe.Pointer(cStr))
	}
}
