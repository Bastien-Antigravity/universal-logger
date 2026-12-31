package main

// =============================================================================
// ESSENTIAL PROCESS:
// Embedded distributed-config C ABI v1 bridge compiled into libunilog so polyglot
// consumers (Python, Rust, C++, VBA) share a single Go runtime (ADR-002/ADR-006)
// with full libdistconf C ABI v1 parity, thread-pinned error storage, scoped-key
// handle decryption, and atomic session refcounting.
// Boundary Failure Policy: Fail-Fast returning 0/NULL and recording thread-local
// DISTCONF_ERR_* status codes on null pointers, invalid handles, or config errors.
//
// DATA FLOW:
//   1. Pins OS thread via runtime.LockOSThread() and validates non-null C inputs.
//   2. Delegates to distributed-config/src/cgo_bridge (NewE, GetChecked, DecryptForHandle, AcquireSession).
//   3. Stores error state in C11 _Thread_local storage (errors.c) and returns C-compatible values.
//
// KEY PARAMETERS:
//   - DISTCONF_ABI_VERSION: Stable embedded distributed-config C ABI version (1).
//   - DistConf_*: Complete 19-symbol libdistconf C ABI v1 export surface.
// =============================================================================

/*
#include <stdlib.h>
#include <stdint.h>
#include <string.h>

#ifndef DISTCONF_ABI_VERSION
#define DISTCONF_ABI_VERSION 1
#endif

#ifndef UNILOG_DISTCONF_HELPERS_H
#define UNILOG_DISTCONF_HELPERS_H

// Standardized Error Codes (C ABI v1 parity with libdistconf)
#define DISTCONF_SUCCESS                 0
#define DISTCONF_ERR_GENERIC             1
#define DISTCONF_ERR_INVALID_HANDLE      2
#define DISTCONF_ERR_KEY_NOT_FOUND       3
#define DISTCONF_ERR_VALIDATION_FAILED   4
#define DISTCONF_ERR_NETWORK_FAILURE     5
#define DISTCONF_ERR_DECRYPTION_FAILED   6
#define DISTCONF_ERR_INVALID_INPUT       7

#ifdef __cplusplus
extern "C" {
#endif
void unilog_distconf_set_last_error(int code, const char* err);
const char* unilog_distconf_get_last_error(void);
int unilog_distconf_get_last_error_code(void);
#ifdef __cplusplus
}
#endif

typedef void (*distconf_update_cb)(uintptr_t handle, const char* json_data);

static inline void call_distconf_update_cb(distconf_update_cb cb, uintptr_t handle, const char* json_data) {
    if (cb != NULL) {
        cb(handle, json_data);
    }
}
#endif
*/
import "C"

import (
	"encoding/json"
	"runtime"
	"strings"
	"unsafe"

	distconf_bridge "github.com/Bastien-Antigravity/distributed-config/src/cgo_bridge"
	error_handler "github.com/Bastien-Antigravity/flexible-logger/src/error_handler"
)

// -----------------------------------------------------------------------------
// HELPERS
// -----------------------------------------------------------------------------

func mapErrorCode(err error) C.int {
	if err == nil {
		return C.DISTCONF_SUCCESS
	}
	msg := err.Error()
	switch {
	case strings.Contains(msg, "not found"):
		return C.DISTCONF_ERR_KEY_NOT_FOUND
	case strings.Contains(msg, "invalid handle"):
		return C.DISTCONF_ERR_INVALID_HANDLE
	case strings.Contains(msg, "validation failed"):
		return C.DISTCONF_ERR_VALIDATION_FAILED
	case strings.Contains(msg, "network") || strings.Contains(msg, "connection") || strings.Contains(msg, "offline"):
		return C.DISTCONF_ERR_NETWORK_FAILURE
	case strings.Contains(msg, "decryption") || strings.Contains(msg, "private key"):
		return C.DISTCONF_ERR_DECRYPTION_FAILED
	default:
		return C.DISTCONF_ERR_GENERIC
	}
}

// -----------------------------------------------------------------------------

func setLastError(code C.int, msg string) {
	if code == C.DISTCONF_SUCCESS {
		C.unilog_distconf_set_last_error(code, nil)
		return
	}
	cStr := C.CString(msg)
	defer C.free(unsafe.Pointer(cStr))
	C.unilog_distconf_set_last_error(code, cStr)
}

// -----------------------------------------------------------------------------
// EMBEDDED DISTRIBUTED CONFIG C ABI v1 EXPORTS
// -----------------------------------------------------------------------------

//export DistConf_GetABIVersion
func DistConf_GetABIVersion() C.int {
	return C.DISTCONF_ABI_VERSION
}

// -----------------------------------------------------------------------------

//export DistConf_FreeString
func DistConf_FreeString(ptr *C.char) {
	if ptr != nil {
		C.free(unsafe.Pointer(ptr))
	}
}

// -----------------------------------------------------------------------------

//export DistConf_New
func DistConf_New(profile *C.char) uintptr {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if profile == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "profile pointer must not be null")
		return 0
	}
	handle, err := distconf_bridge.NewE(C.GoString(profile))
	if err != nil || handle == 0 {
		if err != nil {
			setLastError(mapErrorCode(err), err.Error())
		} else {
			setLastError(C.DISTCONF_ERR_GENERIC, "failed to initialize configuration")
		}
		return 0
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return handle
}

// -----------------------------------------------------------------------------

//export DistConf_Close
func DistConf_Close(handle uintptr) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	distconf_bridge.Close(handle)
	setLastError(C.DISTCONF_SUCCESS, "")
}

// -----------------------------------------------------------------------------

//export DistConf_Get
func DistConf_Get(handle uintptr, section, key *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if section == nil || key == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "section and key pointers must not be null")
		return nil
	}
	val, found, err := distconf_bridge.GetChecked(handle, C.GoString(section), C.GoString(key))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	if !found {
		setLastError(C.DISTCONF_ERR_KEY_NOT_FOUND, "key not found")
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(val)
}

// -----------------------------------------------------------------------------

//export DistConf_Set
func DistConf_Set(handle uintptr, section, key, value *C.char) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if section == nil || key == nil || value == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "section, key, and value pointers must not be null")
		return 0
	}
	if err := distconf_bridge.Set(handle, C.GoString(section), C.GoString(key), C.GoString(value)); err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return 0
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return 1
}

// -----------------------------------------------------------------------------

//export DistConf_Sync
func DistConf_Sync(handle uintptr) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if err := distconf_bridge.Sync(handle); err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return 0
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return 1
}

// -----------------------------------------------------------------------------

//export DistConf_GetAddress
func DistConf_GetAddress(handle uintptr, capability *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if capability == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "capability pointer must not be null")
		return nil
	}
	addr, err := distconf_bridge.GetAddress(handle, C.GoString(capability))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(addr)
}

// -----------------------------------------------------------------------------

//export DistConf_GetGRPCAddress
func DistConf_GetGRPCAddress(handle uintptr, capability *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if capability == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "capability pointer must not be null")
		return nil
	}
	addr, err := distconf_bridge.GetGRPCAddress(handle, C.GoString(capability))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(addr)
}

// -----------------------------------------------------------------------------

//export DistConf_GetRESTAddress
func DistConf_GetRESTAddress(handle uintptr, capability *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if capability == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "capability pointer must not be null")
		return nil
	}
	addr, err := distconf_bridge.GetRESTAddress(handle, C.GoString(capability))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(addr)
}

// -----------------------------------------------------------------------------

//export DistConf_GetCapability
func DistConf_GetCapability(handle uintptr, capability *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if capability == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "capability pointer must not be null")
		return nil
	}
	val, err := distconf_bridge.GetCapability(handle, C.GoString(capability))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(val)
}

// -----------------------------------------------------------------------------

//export DistConf_GetFullConfig
func DistConf_GetFullConfig(handle uintptr) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	val, err := distconf_bridge.GetFullConfig(handle)
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(val)
}

// -----------------------------------------------------------------------------

//export DistConf_GetLastError
func DistConf_GetLastError() *C.char {
	return (*C.char)(unsafe.Pointer(C.unilog_distconf_get_last_error()))
}

// -----------------------------------------------------------------------------

//export DistConf_GetLastErrorCode
func DistConf_GetLastErrorCode() int {
	return int(C.unilog_distconf_get_last_error_code())
}

// -----------------------------------------------------------------------------

//export DistConf_Decrypt
func DistConf_Decrypt(handle uintptr, ciphertext *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if ciphertext == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "ciphertext pointer must not be null")
		return nil
	}
	if handle != 0 && !distconf_bridge.IsValid(handle) {
		setLastError(C.DISTCONF_ERR_INVALID_HANDLE, "invalid handle")
		return nil
	}
	decrypted, err := distconf_bridge.DecryptForHandle(handle, C.GoString(ciphertext))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(decrypted)
}

// -----------------------------------------------------------------------------

//export DistConf_IsValid
func DistConf_IsValid(handle uintptr) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if ok := distconf_bridge.IsValid(handle); ok {
		setLastError(C.DISTCONF_SUCCESS, "")
		return 1
	}
	setLastError(C.DISTCONF_ERR_INVALID_HANDLE, "invalid handle")
	return 0
}

// -----------------------------------------------------------------------------

//export DistConf_ApplyFileOverride
func DistConf_ApplyFileOverride(handle uintptr, filename *C.char) *C.char {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if filename == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "filename pointer must not be null")
		return nil
	}
	localJSON, err := distconf_bridge.ApplyFileOverride(handle, C.GoString(filename))
	if err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return nil
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return C.CString(localJSON)
}

// -----------------------------------------------------------------------------

//export DistConf_ValidateMandatoryServices
func DistConf_ValidateMandatoryServices(handle uintptr) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if err := distconf_bridge.ValidateMandatoryServices(handle); err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return 0
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return 1
}

// -----------------------------------------------------------------------------

//export DistConf_ShareConfig
func DistConf_ShareConfig(handle uintptr, jsonData *C.char) int {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	if jsonData == nil {
		setLastError(C.DISTCONF_ERR_INVALID_INPUT, "jsonData pointer must not be null")
		return 0
	}
	if err := distconf_bridge.ShareConfig(handle, C.GoString(jsonData)); err != nil {
		setLastError(mapErrorCode(err), err.Error())
		return 0
	}
	setLastError(C.DISTCONF_SUCCESS, "")
	return 1
}

// -----------------------------------------------------------------------------
// CALLBACKS
// -----------------------------------------------------------------------------

//export DistConf_OnLiveConfUpdate
func DistConf_OnLiveConfUpdate(handle uintptr, cb C.distconf_update_cb) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	session, err := distconf_bridge.AcquireSession(handle)
	if err != nil {
		setLastError(C.DISTCONF_ERR_INVALID_HANDLE, "invalid handle")
		return
	}
	defer distconf_bridge.ReleaseSession(session)

	setLastError(C.DISTCONF_SUCCESS, "")
	session.Config.OnLiveConfUpdate(func(update map[string]map[string]string) {
		cbSession, acqErr := distconf_bridge.AcquireSession(handle)
		if acqErr != nil {
			return
		}
		defer distconf_bridge.ReleaseSession(cbSession)

		jsonData, marshalErr := json.Marshal(update)
		if marshalErr != nil {
			error_handler.ReportInternalWarning("UniLog.DistConf", "OnLiveConfUpdate", marshalErr.Error())
			return
		}

		cStr := C.CString(string(jsonData))
		C.call_distconf_update_cb(cb, C.uintptr_t(handle), cStr)
		C.free(unsafe.Pointer(cStr))
	})
}

// -----------------------------------------------------------------------------

//export DistConf_OnRegistryUpdate
func DistConf_OnRegistryUpdate(handle uintptr, cb C.distconf_update_cb) {
	runtime.LockOSThread()
	defer runtime.UnlockOSThread()

	session, err := distconf_bridge.AcquireSession(handle)
	if err != nil {
		setLastError(C.DISTCONF_ERR_INVALID_HANDLE, "invalid handle")
		return
	}
	defer distconf_bridge.ReleaseSession(session)

	setLastError(C.DISTCONF_SUCCESS, "")
	session.Config.OnRegistryUpdate(func(registry map[string][]string) {
		cbSession, acqErr := distconf_bridge.AcquireSession(handle)
		if acqErr != nil {
			return
		}
		defer distconf_bridge.ReleaseSession(cbSession)

		jsonData, marshalErr := json.Marshal(registry)
		if marshalErr != nil {
			error_handler.ReportInternalWarning("UniLog.DistConf", "OnRegistryUpdate", marshalErr.Error())
			return
		}

		cStr := C.CString(string(jsonData))
		C.call_distconf_update_cb(cb, C.uintptr_t(handle), cStr)
		C.free(unsafe.Pointer(cStr))
	})
}
