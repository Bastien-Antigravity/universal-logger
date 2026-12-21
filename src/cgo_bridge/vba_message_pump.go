//go:build windows
// +build windows

package main

// =============================================================================
// ESSENTIAL PROCESS: Windows message pump dispatcher for Excel/Access VBA single-threaded COM apartment compatibility. Failure policy: Free C string immediately if PostMessageA fails; skip dispatch if session is stopping.
//
// DATA FLOW:
//   1. Registers or clears a VBA message-only HWND on the active session.
//   2. Posts Windows messages containing JSON config update payloads to VBA main thread and/or invokes FFI callbacks.
//
// KEY PARAMETERS:
//   - PostVbaMessage: CGO helper posting Windows messages.
//   - UniLog_RegisterVBAWindow: Binds or unregisters (hwnd=0) the VBA proxy HWND.
// =============================================================================

/*
#include <windows.h>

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

// Helper to call PostMessageA from CGO on Windows
static int PostVbaMessage(HWND hwnd, UINT msg, const char* json_data) {
    if (hwnd) {
        return (int)PostMessageA(hwnd, msg, 0, (LPARAM)json_data);
    }
    return 0;
}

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

import (
	"unsafe"
)

// -----------------------------------------------------------------------------

// UniLog_RegisterVBAWindow registers (or unregisters when hwnd == 0) a Windows HWND
// and Message ID for receiving asynchronous configuration updates in VBA.
//
//export UniLog_RegisterVBAWindow
func UniLog_RegisterVBAWindow(handle uintptr, hwnd uintptr, msgId uint32) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	session.mu.Lock()
	session.VbaHwnd = hwnd
	session.VbaMsgId = msgId
	if hwnd != 0 {
		ensureConfigPumpLocked(handle, session)
	}
	session.mu.Unlock()
}

// -----------------------------------------------------------------------------

// dispatchConfigurationUpdate routes a configuration update to the VBA Message Pump
// and/or registered standard/handle-aware FFI callbacks.
func dispatchConfigurationUpdate(handle uintptr, session *FacadeSession, jsonData string) {
	if session == nil || session.isStopping() {
		return
	}

	session.mu.Lock()
	vbaHwnd := session.VbaHwnd
	vbaMsgId := session.VbaMsgId
	cbPtr := session.ConfigCallback
	cbExPtr := session.ConfigCallbackEx
	session.mu.Unlock()

	if session.isStopping() {
		return
	}

	// 1. Dispatch to VBA (if registered)
	if vbaHwnd != 0 {
		cStr := C.CString(jsonData)
		if C.PostVbaMessage(C.HWND(unsafe.Pointer(vbaHwnd)), C.UINT(vbaMsgId), cStr) == 0 {
			C.free(unsafe.Pointer(cStr))
		}
	}

	// 2. Dispatch to legacy single-arg FFI callback (if registered)
	if cbPtr != nil {
		cStr := C.CString(jsonData)
		C.call_config_update_cb(C.config_update_cb(cbPtr), cStr)
		C.free(unsafe.Pointer(cStr))
	}

	// 3. Dispatch to handle-aware FFI callback (if registered)
	if cbExPtr != nil {
		cStr := C.CString(jsonData)
		C.call_config_update_cb_ex(C.UniLogConfigCallbackEx(cbExPtr), C.uintptr_t(handle), cStr)
		C.free(unsafe.Pointer(cStr))
	}
}
