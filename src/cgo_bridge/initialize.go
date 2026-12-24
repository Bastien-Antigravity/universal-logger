package main

// =============================================================================
// ESSENTIAL PROCESS: CGO export entry points for session initialization, atomic lifecycle draining, refcounted config leases, string sanitization, and teardown. Failure policy: Fail-Fast returning 0 on invalid borrowed config handle; deterministic drain of in-flight calls and callback goroutines on Close().
//
// DATA FLOW:
//   1. Ingests C strings and parameters from polyglot callers (Python, Rust, C++, VBA).
//   2. Initializes UniLog session with refcounted shared config lease and registers handle in session store.
//   3. Guards every FFI call with lock-free atomic acquire/release so UniLog_Close drains all active calls and callback pumps before releasing resources.
//
// KEY PARAMETERS:
//   - UniLog_Init: Exports session initialization to C ABI.
//   - UniLog_Close: Drains in-flight operations/callbacks and releases session resources.
//   - UniLog_FreeString: Releases heap-allocated C strings using the shared library allocator.
// =============================================================================

/*
#include <stdlib.h>

#ifndef UNILOG_ABI_VERSION
#define UNILOG_ABI_VERSION 2
#endif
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

// -----------------------------------------------------------------------------

const sessionClosingBit = uint64(1) << 63

// configLease reference-counts a DistConfig created by UniLog_Init so borrowed
// child sessions keep the configuration alive even if the original owner closes first.
type configLease struct {
	cfg  *config.DistConfig
	refs atomic.Int32
}

func newConfigLease(cfg *config.DistConfig) *configLease {
	lease := &configLease{cfg: cfg}
	lease.refs.Store(1)
	return lease
}

func (l *configLease) retain() bool {
	if l == nil {
		return false
	}
	for {
		cur := l.refs.Load()
		if cur <= 0 {
			return false
		}
		if l.refs.CompareAndSwap(cur, cur+1) {
			return true
		}
	}
}

func (l *configLease) release() {
	if l == nil {
		return
	}
	if l.refs.Add(-1) == 0 && l.cfg != nil {
		_ = l.cfg.Close()
	}
}

// -----------------------------------------------------------------------------

// FacadeSession holds the state and lifecycle guards for a single library instantiation.
type FacadeSession struct {
	mu               sync.Mutex
	lifecycleState   atomic.Uint64
	drainedCh        chan struct{}
	stopCh           chan struct{}
	stopOnce         sync.Once
	pumpWg           sync.WaitGroup
	cfgUpdateCh      chan string
	cfgPumpStarted   bool
	cfgUnsub         func()
	cfgLease         *configLease
	Config           *config.DistConfig
	Logger           interfaces.Logger
	ConfigCallback   unsafe.Pointer
	ConfigCallbackEx unsafe.Pointer
	NotifCallback    unsafe.Pointer
	NotifCallbackEx  unsafe.Pointer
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

func newFacadeSession(cfg *config.DistConfig, log interfaces.Logger, lease *configLease) *FacadeSession {
	return &FacadeSession{
		drainedCh:   make(chan struct{}),
		stopCh:      make(chan struct{}),
		cfgUpdateCh: make(chan string, 64),
		cfgLease:    lease,
		Config:      cfg,
		Logger:      log,
	}
}

func registerFacadeSession(session *FacadeSession) uintptr {
	id := nextFacadeID.Add(1)
	facadeSessions.Store(id, session)
	return id
}

func acquireSession(handle uintptr) (*FacadeSession, bool) {
	val, ok := facadeSessions.Load(handle)
	if !ok || val == nil {
		return nil, false
	}
	session, valid := val.(*FacadeSession)
	if !valid || session == nil {
		return nil, false
	}
	for {
		cur := session.lifecycleState.Load()
		if cur&sessionClosingBit != 0 {
			return nil, false
		}
		if session.lifecycleState.CompareAndSwap(cur, cur+1) {
			return session, true
		}
	}
}

func (s *FacadeSession) release() {
	if s.lifecycleState.Add(^uint64(0)) == sessionClosingBit {
		close(s.drainedCh)
	}
}

func (s *FacadeSession) closeAndWait() {
	for {
		cur := s.lifecycleState.Load()
		if cur&sessionClosingBit != 0 {
			<-s.drainedCh
			return
		}
		if s.lifecycleState.CompareAndSwap(cur, cur|sessionClosingBit) {
			if cur == 0 {
				close(s.drainedCh)
			} else {
				<-s.drainedCh
			}
			return
		}
	}
}

func (s *FacadeSession) isStopping() bool {
	select {
	case <-s.stopCh:
		return true
	default:
		return false
	}
}

func closeSession(handle uintptr) {
	val, ok := facadeSessions.LoadAndDelete(handle)
	if !ok || val == nil {
		return
	}
	session, valid := val.(*FacadeSession)
	if !valid || session == nil {
		return
	}

	session.mu.Lock()
	unsub := session.cfgUnsub
	session.cfgUnsub = nil
	session.ConfigCallback = nil
	session.ConfigCallbackEx = nil
	session.NotifCallback = nil
	session.NotifCallbackEx = nil
	session.VbaHwnd = 0
	session.VbaMsgId = 0
	session.mu.Unlock()

	if unsub != nil {
		unsub()
	}
	session.stopOnce.Do(func() {
		close(session.stopCh)
	})

	session.closeAndWait()

	if session.Logger != nil {
		session.Logger.Close()
	}

	session.pumpWg.Wait()

	if session.cfgLease != nil {
		session.cfgLease.release()
	}
}

func main() {}

// -----------------------------------------------------------------------------

// sanitizeFFIString cleans C strings coming across the frontier.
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

// -----------------------------------------------------------------------------

// UnilogABIVersion defines the strict C ABI contract version for libunilog.
// Increment whenever any exported UniLog_* or DistConf_* C signature, ownership
// rule, or canonical status/level constant changes.
const UnilogABIVersion = 2

//export UniLog_GetABIVersion
func UniLog_GetABIVersion() C.int {
	return C.int(UnilogABIVersion)
}

// -----------------------------------------------------------------------------

//export UniLog_FreeString
func UniLog_FreeString(ptr *C.char) {
	if ptr != nil {
		C.free(unsafe.Pointer(ptr))
	}
}

// -----------------------------------------------------------------------------

//export UniLog_Init
func UniLog_Init(appName, configProfile, loggerProfile *C.char, logLevel C.int, useLocalNotifier C.int, configHandle uintptr) uintptr {
	name := sanitizeFFIString(appName)
	cfgProf := sanitizeFFIString(configProfile)
	logProf := sanitizeFFIString(loggerProfile)

	var existingCfg *config.DistConfig
	var lease *configLease

	if configHandle != 0 {
		// 1. First, check if it's one of OUR active UniLog handles and retain its shared lease
		if parent, ok := acquireSession(configHandle); ok {
			if parent.Config != nil {
				if parent.cfgLease != nil {
					if !parent.cfgLease.retain() {
						parent.release()
						return 0
					}
					lease = parent.cfgLease
				}
				existingCfg = parent.Config
			}
			parent.release()
		}

		// 2. If not found, check if it's a handle from the distributed-config bridge
		if existingCfg == nil {
			distconf_bridge.FacadeMu.RLock()
			if session, ok := distconf_bridge.FacadeStore[configHandle]; ok && session.Config != nil {
				existingCfg = &config.DistConfig{Config: session.Config}
			}
			distconf_bridge.FacadeMu.RUnlock()
		}

		// Fail fast if caller explicitly supplied an invalid or closed configHandle
		if existingCfg == nil {
			return 0
		}
	}

	cfg, log := bootstrap.Init(name, cfgProf, logProf, logger_models.Level(logLevel).String(), useLocalNotifier != 0, existingCfg)
	if configHandle == 0 {
		lease = newConfigLease(cfg)
	}

	return registerFacadeSession(newFacadeSession(cfg, log, lease))
}

// -----------------------------------------------------------------------------

//export UniLog_Close
func UniLog_Close(handle uintptr) {
	closeSession(handle)
}
