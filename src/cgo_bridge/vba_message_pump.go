//go:build windows
// +build windows

package main

// =============================================================================
// ESSENTIAL PROCESS:
// Windows message pump dispatcher for Excel/Access VBA single-threaded COM
// apartment compatibility. Boundary Failure Policy: Free C string immediately
// if PostMessageA fails; skip dispatch if session is stopping.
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
#include <stdlib.h>

// Helper to call PostMessageA from CGO on Windows
static inline int PostVbaMessage(HWND hwnd, UINT msg, const char* json_data) {
    if (hwnd) {
        return (int)PostMessageA(hwnd, msg, 0, (LPARAM)json_data);
    }
    return 0;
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

	if vbaHwnd != 0 {
		cStr := C.CString(jsonData)
		if C.PostVbaMessage(C.HWND(unsafe.Pointer(vbaHwnd)), C.UINT(vbaMsgId), cStr) == 0 {
			C.free(unsafe.Pointer(cStr))
		}
	}

	invokeRegisteredConfigCallbacks(handle, cbPtr, cbExPtr, jsonData)
}
