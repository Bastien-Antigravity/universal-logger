//go:build !windows
// +build !windows

package main

// =============================================================================
// ESSENTIAL PROCESS:
// Non-Windows stub for VBA message pump functions ensuring cross-platform
// compilation and FFI callback dispatch. Boundary Failure Policy: Skip dispatch
// cleanly if session is stopping.
//
// DATA FLOW:
//   1. Provides no-op fallback implementation for UniLog_RegisterVBAWindow outside Windows.
//   2. Routes configuration updates to registered single-arg and handle-aware FFI callbacks.
//
// KEY PARAMETERS:
//   - UniLog_RegisterVBAWindow: No-op stub outside Windows.
// =============================================================================

import "C"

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

	invokeRegisteredConfigCallbacks(handle, cbPtr, cbExPtr, jsonData)
}
