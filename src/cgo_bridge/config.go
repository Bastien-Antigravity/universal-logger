package main

// =============================================================================
// ESSENTIAL PROCESS: CGO export functions for distributed configuration access, caller-owned buffer reads, error-reporting writes, and serialized FIFO update callbacks. Failure policy: Return explicit UNILOG_ERR_* status codes on write/buffer failures; Drop-Oldest + WARNING on config update queue saturation.
//
// DATA FLOW:
//   1. Acquires active FacadeSession via lock-free atomic guard.
//   2. Reads/writes configuration keys or copies values into caller-owned buffers.
//   3. Enqueues live configuration diffs into a per-session FIFO pump dispatching sequentially to FFI/VBA callbacks.
//
// KEY PARAMETERS:
//   - UniLog_Config_Get / UniLog_Config_GetInto / UniLog_Config_Get_Safe: Configuration queries across C ABI.
//   - UniLog_Config_Set / UniLog_Config_SetEx: Configuration writes returning explicit status codes.
//   - UniLog_OnConfigUpdate / UniLog_OnConfigUpdateEx: Registers single-arg or handle-aware live update callbacks.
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

static char vba_buffer[4096];

static inline char* get_vba_buffer(void) {
    return vba_buffer;
}
*/
import "C"

import (
	"encoding/json"
	"strings"
	"sync"
	"unsafe"
)

var vbaBufferMu sync.Mutex

// -----------------------------------------------------------------------------

func internalConfigUpdatePump(handle uintptr, session *FacadeSession) {
	defer session.pumpWg.Done()
	for {
		select {
		case <-session.stopCh:
			return
		case payload := <-session.cfgUpdateCh:
			if session.isStopping() {
				return
			}
			dispatchConfigurationUpdate(handle, session, payload)
		}
	}
}

// -----------------------------------------------------------------------------

// ensureConfigPumpLocked subscribes once to DistConfig updates and spawns the
// serialized per-session dispatcher goroutine. Caller must hold session.mu.
func ensureConfigPumpLocked(handle uintptr, session *FacadeSession) {
	if session.cfgPumpStarted || session.Config == nil || session.isStopping() {
		return
	}
	session.cfgPumpStarted = true
	session.pumpWg.Add(1)
	go internalConfigUpdatePump(handle, session)

	session.cfgUnsub = session.Config.SubscribeConfigUpdate(func(update map[string]map[string]string) {
		if session.isStopping() {
			return
		}
		jsonData, err := json.Marshal(update)
		if err != nil {
			if session.Logger != nil {
				session.Logger.Warning("UniLog config update JSON marshal failed: %v", err)
			}
			return
		}

		payload := string(jsonData)
		select {
		case <-session.stopCh:
			return
		case session.cfgUpdateCh <- payload:
		default:
			select {
			case <-session.cfgUpdateCh:
			default:
			}
			if session.Logger != nil {
				session.Logger.Warning("UniLog config update queue saturated; dropped oldest update")
			}
			select {
			case <-session.stopCh:
			case session.cfgUpdateCh <- payload:
			default:
			}
		}
	})
}

// -----------------------------------------------------------------------------

//export UniLog_Config_Get_Safe
func UniLog_Config_Get_Safe(handle uintptr, section, key *C.char) *C.char {
	session, ok := acquireSession(handle)
	if !ok {
		return nil
	}
	defer session.release()

	if session.Config == nil || section == nil || key == nil {
		return nil
	}

	val := session.Config.Get(C.GoString(section), C.GoString(key))
	if val == "" {
		return nil
	}

	vbaBufferMu.Lock()
	defer vbaBufferMu.Unlock()

	bufPtr := C.get_vba_buffer()
	b := []byte(val)
	if len(b) >= 4096 {
		b = b[:4095]
	}
	C.memcpy(unsafe.Pointer(bufPtr), unsafe.Pointer(&b[0]), C.size_t(len(b)))
	*(*C.char)(unsafe.Pointer(uintptr(unsafe.Pointer(bufPtr)) + uintptr(len(b)))) = 0

	return bufPtr
}

// -----------------------------------------------------------------------------

//export UniLog_Config_GetInto
func UniLog_Config_GetInto(handle uintptr, section, key *C.char, outBuf *C.char, capacity C.size_t, required *C.size_t) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.UNILOG_ERR_INVALID_HANDLE
	}
	defer session.release()

	if session.Config == nil {
		return C.UNILOG_ERR_GENERIC
	}
	if section == nil || key == nil {
		return C.UNILOG_ERR_INVALID_INPUT
	}

	val := session.Config.Get(C.GoString(section), C.GoString(key))
	if val == "" {
		if required != nil {
			*required = 0
		}
		return C.UNILOG_ERR_KEY_NOT_FOUND
	}

	need := len(val) + 1
	if required != nil {
		*required = C.size_t(need)
	}
	if outBuf == nil || uintptr(capacity) < uintptr(need) {
		if outBuf != nil && capacity > 0 {
			*outBuf = 0
		}
		return C.UNILOG_ERR_BUFFER_TOO_SMALL
	}

	b := []byte(val)
	C.memcpy(unsafe.Pointer(outBuf), unsafe.Pointer(&b[0]), C.size_t(len(b)))
	*(*C.char)(unsafe.Pointer(uintptr(unsafe.Pointer(outBuf)) + uintptr(len(b)))) = 0
	return C.UNILOG_OK
}

// -----------------------------------------------------------------------------

//export UniLog_Config_Get
func UniLog_Config_Get(handle uintptr, section, key *C.char) *C.char {
	session, ok := acquireSession(handle)
	if !ok {
		return nil
	}
	defer session.release()

	if session.Config == nil || section == nil || key == nil {
		return nil
	}

	val := session.Config.Get(C.GoString(section), C.GoString(key))
	if val == "" {
		return nil
	}
	return C.CString(val)
}

// -----------------------------------------------------------------------------

//export UniLog_Config_SetEx
func UniLog_Config_SetEx(handle uintptr, section, key, value *C.char) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.UNILOG_ERR_INVALID_HANDLE
	}
	defer session.release()

	if session.Config == nil {
		return C.UNILOG_ERR_GENERIC
	}
	if section == nil || key == nil || value == nil {
		return C.UNILOG_ERR_INVALID_INPUT
	}

	sec := C.GoString(section)
	k := C.GoString(key)
	v := C.GoString(value)
	if err := session.Config.SetConfig(sec, k, v); err != nil {
		if session.Logger != nil {
			session.Logger.Error("UniLog_Config_SetEx failed for [%s.%s]: %v", sec, k, err)
		}
		if strings.Contains(strings.ToLower(err.Error()), "validation") {
			return C.UNILOG_ERR_VALIDATION
		}
		return C.UNILOG_ERR_GENERIC
	}
	return C.UNILOG_OK
}

// -----------------------------------------------------------------------------

//export UniLog_Config_Set
func UniLog_Config_Set(handle uintptr, section, key, value *C.char) {
	_ = UniLog_Config_SetEx(handle, section, key, value)
}

// -----------------------------------------------------------------------------

//export UniLog_OnConfigUpdateEx
func UniLog_OnConfigUpdateEx(handle uintptr, cb C.UniLogConfigCallbackEx) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.UNILOG_ERR_INVALID_HANDLE
	}
	defer session.release()

	if session.Config == nil {
		return C.UNILOG_ERR_GENERIC
	}

	session.mu.Lock()
	session.ConfigCallbackEx = unsafe.Pointer(cb)
	if cb != nil {
		ensureConfigPumpLocked(handle, session)
	}
	session.mu.Unlock()
	return C.UNILOG_OK
}

// -----------------------------------------------------------------------------

//export UniLog_OnConfigUpdate
func UniLog_OnConfigUpdate(handle uintptr, cb C.config_update_cb) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if session.Config == nil {
		return
	}

	session.mu.Lock()
	session.ConfigCallback = unsafe.Pointer(cb)
	if cb != nil {
		ensureConfigPumpLocked(handle, session)
	}
	session.mu.Unlock()
}
