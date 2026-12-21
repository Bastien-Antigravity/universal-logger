package main

// =============================================================================
// ESSENTIAL PROCESS: Notification callback registry bridging local alerts from Go channels to C function pointers with deterministic shutdown draining. Failure policy: Drop unserializable payloads with WARNING; exit pump cleanly on session stopCh or queue close.
//
// DATA FLOW:
//   1. Listens on UniLog NotifQueue channel for high-severity alerts alongside session stopCh.
//   2. Serializes notification payloads to JSON and dispatches to registered single-arg or handle-aware C callbacks.
//   3. Exits deterministically before UniLog_Close returns via session pumpWg.
//
// KEY PARAMETERS:
//   - UniLog_RegisterNotifCallback: Binds legacy single-arg notification handler across C ABI.
//   - UniLog_RegisterNotifCallbackEx: Binds handle-aware notification handler across C ABI.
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

#ifndef UNILOG_NOTIF_TYPES_H
#define UNILOG_NOTIF_TYPES_H
// Typedefs for the C notification callbacks
typedef void (*UniLogNotifCallback)(const char* json_msg);
typedef void (*UniLogNotifCallbackEx)(uintptr_t handle, const char* json_msg);

// Helpers to safely execute C notification callbacks from Go
static void call_notif_callback(UniLogNotifCallback cb, const char* json_msg) {
    if (cb != NULL) {
        cb(json_msg);
    }
}

static void call_notif_callback_ex(UniLogNotifCallbackEx cb, uintptr_t handle, const char* json_msg) {
    if (cb != NULL) {
        cb(handle, json_msg);
    }
}
#endif
*/
import "C"

import (
	"encoding/json"
	"unsafe"

	"github.com/Bastien-Antigravity/universal-logger/src/utils"
)

// -----------------------------------------------------------------------------

// internalNotificationPump drains the Go channel and pumps messages to registered C callbacks.
func internalNotificationPump(handle uintptr, session *FacadeSession, notifQueue <-chan *utils.NotifMessage) {
	defer session.pumpWg.Done()
	for {
		select {
		case <-session.stopCh:
			return
		case msg, ok := <-notifQueue:
			if !ok {
				return
			}
			if msg == nil || session.isStopping() {
				continue
			}

			session.mu.Lock()
			cbPtr := session.NotifCallback
			cbExPtr := session.NotifCallbackEx
			session.mu.Unlock()

			if cbPtr == nil && cbExPtr == nil {
				continue
			}

			jsonBytes, err := json.Marshal(msg)
			if err != nil {
				if session.Logger != nil {
					session.Logger.Warning("UniLog notification JSON marshal failed: %v", err)
				}
				continue
			}

			cStr := C.CString(string(jsonBytes))
			if cbPtr != nil {
				C.call_notif_callback(C.UniLogNotifCallback(cbPtr), cStr)
			}
			if cbExPtr != nil {
				C.call_notif_callback_ex(C.UniLogNotifCallbackEx(cbExPtr), C.uintptr_t(handle), cStr)
			}
			C.free(unsafe.Pointer(cStr))
		}
	}
}

// -----------------------------------------------------------------------------

//export UniLog_RegisterNotifCallbackEx
func UniLog_RegisterNotifCallbackEx(handle uintptr, callback C.UniLogNotifCallbackEx) C.int {
	session, ok := acquireSession(handle)
	if !ok {
		return C.UNILOG_ERR_INVALID_HANDLE
	}
	defer session.release()

	if session.Logger == nil {
		return C.UNILOG_ERR_GENERIC
	}

	if callback == nil {
		session.mu.Lock()
		session.NotifCallbackEx = nil
		session.mu.Unlock()
		return C.UNILOG_OK
	}

	queue := session.Logger.GetNotifQueue()
	if queue == nil {
		return C.UNILOG_ERR_GENERIC
	}

	session.mu.Lock()
	session.NotifCallbackEx = unsafe.Pointer(callback)
	shouldStart := !session.NotifPumpStarted
	if shouldStart {
		session.NotifPumpStarted = true
		session.pumpWg.Add(1)
	}
	session.mu.Unlock()

	if shouldStart {
		go internalNotificationPump(handle, session, queue)
	}
	return C.UNILOG_OK
}

// -----------------------------------------------------------------------------

//export UniLog_RegisterNotifCallback
func UniLog_RegisterNotifCallback(handle uintptr, callback C.UniLogNotifCallback) {
	session, ok := acquireSession(handle)
	if !ok {
		return
	}
	defer session.release()

	if session.Logger == nil {
		return
	}

	if callback == nil {
		session.mu.Lock()
		session.NotifCallback = nil
		session.mu.Unlock()
		return
	}

	queue := session.Logger.GetNotifQueue()
	if queue == nil {
		return
	}

	session.mu.Lock()
	session.NotifCallback = unsafe.Pointer(callback)
	shouldStart := !session.NotifPumpStarted
	if shouldStart {
		session.NotifPumpStarted = true
		session.pumpWg.Add(1)
	}
	session.mu.Unlock()

	if shouldStart {
		go internalNotificationPump(handle, session, queue)
	}
}
