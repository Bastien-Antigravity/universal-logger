package main

// =============================================================================
// ESSENTIAL PROCESS: CGO export entry points for session initialization, string sanitization, and lifecycle termination.
//
// DATA FLOW:
//   1. Ingests C strings and parameters from polyglot callers (Python, Rust, C++, VBA).
//   2. Initializes UniLog session and registers handle in session store.
//   3. Manages thread-safe session lookup and resource deallocation.
//
// KEY PARAMETERS:
//   - UniLog_Init: Exports session initialization to C ABI.
//   - UniLog_Close: Releases session resources and closes loggers.
// =============================================================================

/*
#include <stdlib.h>
*/
import "C"

import (
	"strings"
	"sync"
	"sync/atomic"
	"unsafe"

	"github.com/Bastien-Antigravity/universal-logger/src/bootstrap"
	"github.com/Bastien-Antigravity/universal-logger/src/config"
	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"

	distconf_bridge "github.com/Bastien-Antigravity/distributed-config/src/cgo_bridge"
	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// FacadeSession holds the state for a single library instantiation.
type FacadeSession struct {
	mu               sync.Mutex
	Config           *config.DistConfig
	Logger           interfaces.Logger
	OwnsConfig       bool
	NotifCallback    unsafe.Pointer
	NotifPumpStarted bool
	VbaHwnd          uintptr // Windows HWND for Message Pump (VBA only)
	VbaMsgId         uint32  // Windows Message ID (VBA only)
}

var (
	facadeSessions sync.Map
	nextFacadeID   atomic.Uintptr
)

func init() {
	// Start at a high base to avoid collisions with distributed-config IDs (which start at 1)
	nextFacadeID.Store(0xFFFF)
}

func getSession(handle uintptr) (*FacadeSession, bool) {
	val, ok := facadeSessions.Load(handle)
	if !ok || val == nil {
		return nil, false
	}
	session, valid := val.(*FacadeSession)
	return session, valid && session != nil
}

func main() {}

// -----------------------------------------------------------------------------

// sanitizeFFIString cleans C strings coming across the frontier
func sanitizeFFIString(cStr *C.char) string {
	if cStr == nil {
		return ""
	}
	goStr := C.GoString(cStr)
	// Remove standard null chars and embedded controls
	goStr = strings.ReplaceAll(goStr, "\x00", "")
	// Trim surrounding spaces, tabs, and newlines
	return strings.TrimSpace(goStr)
}

//export UniLog_Init
func UniLog_Init(appName, configProfile, loggerProfile *C.char, logLevel C.int, useLocalNotifier C.int, configHandle uintptr) uintptr {
	name := sanitizeFFIString(appName)
	cfgProf := sanitizeFFIString(configProfile)
	logProf := sanitizeFFIString(loggerProfile)

	// Attempt to recover an existing config if handle is provided
	var existingCfg *config.DistConfig
	if configHandle != 0 {
		// 1. First, check if it's one of OUR handles (from UniLog_Init or UniLog_Config_New)
		if session, ok := getSession(configHandle); ok && session.Config != nil {
			existingCfg = session.Config
		}

		// 2. If not found, check if it's a handle from the distributed-config bridge
		if existingCfg == nil {
			distconf_bridge.FacadeMu.RLock()
			if session, ok := distconf_bridge.FacadeStore[configHandle]; ok && session.Config != nil {
				existingCfg = &config.DistConfig{Config: session.Config}
			}
			distconf_bridge.FacadeMu.RUnlock()
		}

		// SAFETY: NEVER attempt a raw pointer cast here. Handles are IDs, not memory addresses.
	}

	cfg, log := bootstrap.Init(name, cfgProf, logProf, logger_models.Level(logLevel).String(), useLocalNotifier != 0, existingCfg)

	id := nextFacadeID.Add(1)
	facadeSessions.Store(id, &FacadeSession{
		Config:     cfg,
		Logger:     log,
		OwnsConfig: existingCfg == nil,
	})
	return id
}

// -----------------------------------------------------------------------------

//export UniLog_Close
func UniLog_Close(handle uintptr) {
	val, ok := facadeSessions.LoadAndDelete(handle)
	if !ok || val == nil {
		return
	}
	session, valid := val.(*FacadeSession)
	if valid && session != nil {
		if session.Logger != nil {
			session.Logger.Close()
		}
		if session.OwnsConfig && session.Config != nil {
			_ = session.Config.Close()
		}
	}
}
