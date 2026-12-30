package main

// =============================================================================
// ESSENTIAL PROCESS:
// CGO export entry points for session initialization, C-level environment sync,
// atomic lifecycle draining, C-heap level slot management, refcounted config leases
// (including borrowed DistConf sessions), string sanitization, and teardown.
// Boundary Failure Policy: Fail-Fast returning 0 and emitting canonical CRITICAL
// via isolated error_handler on empty appName, out-of-range logLevel, invalid
// borrowed configHandle, or bootstrap errors; deterministic drain on Close().
//
// DATA FLOW:
//   1. Syncs C getenv overrides into Go os.Getenv snapshot and sanitizes C string args.
//   2. Initializes UniLog via bootstrap.InitE with refcounted shared config lease and C-heap levelSlot.
//   3. Guards every FFI call with lock-free atomic acquire/release so UniLog_Close drains all calls and pumps before freeing levelSlot.
//
// KEY PARAMETERS:
//   - UniLog_Init: Exports fail-fast session initialization to C ABI v2.
//   - UniLog_Close: Drains in-flight operations/callbacks and releases session resources.
//   - UniLog_FreeString: Releases heap-allocated C strings using the shared library allocator.
// =============================================================================

/*
#include <stdlib.h>
#include <stdint.h>

#ifndef UNILOG_ABI_VERSION
#define UNILOG_ABI_VERSION 2
#endif
*/
import "C"

import (
	"fmt"
	"os"
	"strings"
	"sync"
	"sync/atomic"
	"unsafe"

	"github.com/Bastien-Antigravity/universal-logger/src/bootstrap"
	"github.com/Bastien-Antigravity/universal-logger/src/config"
	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"

	distconf_bridge "github.com/Bastien-Antigravity/distributed-config/src/cgo_bridge"
	error_handler "github.com/Bastien-Antigravity/flexible-logger/src/error_handler"
	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// -----------------------------------------------------------------------------

const (
	unilogOK                = 0
	unilogErrGeneric        = 1
	unilogErrInvalidHandle  = 2
	unilogErrKeyNotFound    = 3
	unilogErrValidation     = 4
	unilogErrBufferTooSmall = 5
	unilogErrClosed         = 6
	unilogErrInvalidInput   = 7
)

const sessionClosingBit = uint64(1) << 63

// configLease reference-counts a DistConfig created by UniLog_Init so borrowed
// sibling UniLog sessions keep the configuration alive even if the original owner closes first.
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
	levelSlot        *C.int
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
	slot := (*C.int)(C.malloc(C.size_t(unsafe.Sizeof(C.int(0)))))
	s := &FacadeSession{
		drainedCh:   make(chan struct{}),
		stopCh:      make(chan struct{}),
		cfgUpdateCh: make(chan string, 64),
		cfgLease:    lease,
		levelSlot:   slot,
		Config:      cfg,
		Logger:      log,
	}
	initialLvl := logger_models.LevelInfo
	if log != nil {
		initialLvl = log.GetLevel()
	}
	s.storeLevel(initialLvl)
	if ul, ok := log.(interface {
		SetOnLevelChange(func(logger_models.Level))
	}); ok {
		ul.SetOnLevelChange(s.storeLevel)
	}
	return s
}

func (s *FacadeSession) storeLevel(lvl logger_models.Level) {
	if s != nil && s.levelSlot != nil {
		atomic.StoreInt32((*int32)(unsafe.Pointer(s.levelSlot)), int32(lvl))
	}
}

func (s *FacadeSession) loadLevel() logger_models.Level {
	if s == nil || s.levelSlot == nil {
		return logger_models.LevelNotSet
	}
	return logger_models.Level(atomic.LoadInt32((*int32)(unsafe.Pointer(s.levelSlot))))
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

	if session.levelSlot != nil {
		C.free(unsafe.Pointer(session.levelSlot))
		session.levelSlot = nil
	}
}

func main() {}

// -----------------------------------------------------------------------------

// syncUniLogEnvFromC propagates live C-level environment overrides (set via Python os.environ,
// Rust std::env::set_var, or C++ setenv after c-shared runtime initialization) into Go's os.Getenv snapshot.
func syncUniLogEnvFromC() {
	for _, key := range []string{
		"CONFIG_PATH",
		"SHARED_CONFIG_PATH",
		"LOG_DIR",
		"BASTIEN_PRIVATE_KEY_PATH",
		"BASTIEN_KEYS_DIR",
		"BASTIEN_PUBLIC_KEYS_DIR",
		"NAME",
	} {
		cKey := C.CString(key)
		cVal := C.getenv(cKey)
		C.free(unsafe.Pointer(cKey))
		if cVal != nil {
			_ = os.Setenv(key, C.GoString(cVal))
		} else {
			_ = os.Unsetenv(key)
		}
	}
}

// -----------------------------------------------------------------------------

// sanitizeFFIString cleans C strings coming across the frontier.
func sanitizeFFIString(cStr *C.char) string {
	if cStr == nil {
		return ""
	}
	goStr := C.GoString(cStr)
	goStr = strings.ReplaceAll(goStr, "\x00", "")
	return strings.TrimSpace(goStr)
}

// -----------------------------------------------------------------------------

// UnilogABIVersion defines the strict C ABI contract version for libunilog.
// Increment whenever any exported UniLog_* C signature, ownership rule, or
// canonical status/level constant breaks backward compatibility.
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
	syncUniLogEnvFromC()

	name := sanitizeFFIString(appName)
	cfgProf := sanitizeFFIString(configProfile)
	logProf := sanitizeFFIString(loggerProfile)

	if name == "" {
		error_handler.ReportInternalCritical("UniLog.CGO", "UniLog_Init", fmt.Errorf("non-empty appName is required"), "")
		return 0
	}
	if logLevel < C.int(logger_models.LevelDebug) || logLevel > C.int(logger_models.LevelCritical) {
		error_handler.ReportInternalCritical(name, "UniLog_Init", fmt.Errorf("invalid logLevel %d (expected %d..%d)", int(logLevel), logger_models.LevelDebug, logger_models.LevelCritical), "")
		return 0
	}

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

		// 2. If not found, validate the handle transiently via the embedded distributed-config bridge
		// and release immediately so single-threaded teardown (DistConf_Close before UniLog_Close) never deadlocks.
		if existingCfg == nil {
			if dcSession, acqErr := distconf_bridge.AcquireSession(configHandle); acqErr == nil && dcSession != nil && dcSession.Config != nil {
				existingCfg = &config.DistConfig{Config: dcSession.Config}
				distconf_bridge.ReleaseSession(dcSession)
			}
		}

		// Fail fast if caller explicitly supplied an invalid or closed configHandle
		if existingCfg == nil {
			error_handler.ReportInternalCritical(name, "UniLog_Init", fmt.Errorf("invalid or closed borrowed configHandle %d", configHandle), "")
			return 0
		}
	}

	cfg, log, err := bootstrap.InitE(name, cfgProf, logProf, logger_models.Level(logLevel).String(), useLocalNotifier != 0, existingCfg)
	if err != nil {
		if lease != nil {
			lease.release()
		}
		error_handler.ReportInternalCritical(name, "UniLog_Init", err, "")
		return 0
	}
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
