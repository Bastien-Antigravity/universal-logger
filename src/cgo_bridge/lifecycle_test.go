package main

// =============================================================================
// ESSENTIAL PROCESS:
// Unit tests validating atomic CGO FacadeSession acquire/release/close draining,
// atomic C-heap levelSlot synchronization, refcounted configLease survival, and
// borrowed distributed-config session lifecycle under -race.
//
// DATA FLOW:
//   1. Registers synthetic FacadeSessions in facadeSessions without direct C callers.
//   2. Races concurrent acquireSession/release operations against closeSession.
//   3. Verifies shared configLease, live levelSlot sync, and borrowed DistConf refcounting.
//
// KEY PARAMETERS:
//   - TestFacadeSession_ConcurrentAcquireReleaseAndClose: Asserts zero races and strict drain on Close().
//   - TestConfigLease_SharedConfigSurvivesOwnerClose: Asserts refcounted config survival across borrowed sessions.
//   - TestFacadeSession_LevelSlotAtomicSync: Asserts SetLevel & live config updates sync levelSlot atomically.
//   - TestBorrowedDistconfHandle_NoSingleThreadTeardownDeadlock: Asserts single-threaded DistConf_Close -> UniLog_Close teardown never deadlocks.
// =============================================================================

import (
	"os"
	"path/filepath"
	"sync"
	"sync/atomic"
	"testing"
	"time"

	"github.com/Bastien-Antigravity/universal-logger/src/bootstrap"
	"github.com/Bastien-Antigravity/universal-logger/src/config"

	distconf_bridge "github.com/Bastien-Antigravity/distributed-config/src/cgo_bridge"
	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// -----------------------------------------------------------------------------

func setupIsolatedCGOConfig(t *testing.T) {
	t.Helper()
	tmpDir := t.TempDir()
	t.Setenv("LOG_DIR", filepath.Join(tmpDir, "logs"))
	cfgPath := filepath.Join(tmpDir, "standalone.yaml")
	yamlContent := "common:\n  name: \"cgo-lifecycle-test\"\n  public_ip: \"127.0.0.1\"\n"
	if err := os.WriteFile(cfgPath, []byte(yamlContent), 0o644); err != nil {
		t.Fatalf("failed to write temp standalone config: %v", err)
	}
	t.Setenv("CONFIG_PATH", cfgPath)
}

// -----------------------------------------------------------------------------

func TestFacadeSession_ConcurrentAcquireReleaseAndClose(t *testing.T) {
	setupIsolatedCGOConfig(t)

	cfg, log := bootstrap.Init("cgo-race-test", "standalone", "devel", "INFO", false, nil)
	lease := newConfigLease(cfg)
	session := newFacadeSession(cfg, log, lease)
	handle := registerFacadeSession(session)

	// Hold an explicit in-flight operation so closeSession must wait for release()
	held, ok := acquireSession(handle)
	if !ok {
		t.Fatal("expected initial acquireSession to succeed")
	}

	var completedWorkers atomic.Int32
	var wg sync.WaitGroup
	for i := 0; i < 16; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for j := 0; j < 200; j++ {
				s, active := acquireSession(handle)
				if !active {
					return
				}
				_ = s.Logger.GetLevel()
				s.release()
			}
			completedWorkers.Add(1)
		}()
	}

	closeDone := make(chan struct{})
	go func() {
		closeSession(handle)
		close(closeDone)
	}()

	// closeSession MUST remain blocked while 'held' is still in-flight
	select {
	case <-closeDone:
		t.Fatal("closeSession returned while an in-flight operation still held the session")
	case <-time.After(40 * time.Millisecond):
	}

	// Once released, closeSession must drain and complete promptly
	held.release()
	select {
	case <-closeDone:
	case <-time.After(2 * time.Second):
		t.Fatal("timed out waiting for closeSession to drain")
	}

	wg.Wait()

	if _, stillOpen := acquireSession(handle); stillOpen {
		t.Fatal("expected acquireSession to reject handle after closeSession completed")
	}
}

// -----------------------------------------------------------------------------

func TestConfigLease_SharedConfigSurvivesOwnerClose(t *testing.T) {
	setupIsolatedCGOConfig(t)

	cfgA, logA := bootstrap.Init("lease-owner", "standalone", "devel", "INFO", false, nil)
	lease := newConfigLease(cfgA)
	handleA := registerFacadeSession(newFacadeSession(cfgA, logA, lease))

	parent, ok := acquireSession(handleA)
	if !ok {
		t.Fatal("expected acquireSession on owner handleA to succeed")
	}
	if !parent.cfgLease.retain() {
		parent.release()
		t.Fatal("expected parent configLease retain to succeed")
	}
	cfgB, logB := bootstrap.Init("lease-child", "standalone", "devel", "INFO", false, parent.Config)
	handleB := registerFacadeSession(newFacadeSession(cfgB, logB, parent.cfgLease))
	parent.release()

	if lease.refs.Load() != 2 {
		t.Fatalf("expected refcount 2 before owner close, got %d", lease.refs.Load())
	}

	// Closing owner A decrements refcount to 1 and keeps shared config live for child B
	closeSession(handleA)
	if lease.refs.Load() != 1 {
		t.Fatalf("expected refcount 1 after owner close, got %d", lease.refs.Load())
	}

	child, ok := acquireSession(handleB)
	if !ok {
		t.Fatal("expected child session B to remain active after owner A closed")
	}
	if err := child.Config.SetConfig("lease_test", "state", "alive"); err != nil {
		child.release()
		t.Fatalf("expected SetConfig on shared config to succeed after owner closed: %v", err)
	}
	if got := child.Config.GetConfig("lease_test", "state"); got != "alive" {
		child.release()
		t.Fatalf("expected 'alive' from shared config, got %q", got)
	}
	child.release()

	// Closing child B brings refcount to 0 and releases the shared config
	closeSession(handleB)
	if lease.refs.Load() != 0 {
		t.Fatalf("expected refcount 0 after all borrowers closed, got %d", lease.refs.Load())
	}
}

// -----------------------------------------------------------------------------

func TestFacadeSession_LevelSlotAtomicSync(t *testing.T) {
	setupIsolatedCGOConfig(t)

	cfg, log, err := bootstrap.InitE("level-slot-test", "standalone", "devel", "INFO", false, nil)
	if err != nil {
		t.Fatalf("bootstrap.InitE failed: %v", err)
	}
	session := newFacadeSession(cfg, log, newConfigLease(cfg))
	handle := registerFacadeSession(session)

	if got := session.loadLevel(); got != logger_models.LevelInfo {
		t.Fatalf("expected initial levelSlot=INFO, got %v", got)
	}

	session.Logger.SetLevel(logger_models.LevelWarning)
	if got := session.loadLevel(); got != logger_models.LevelWarning {
		t.Fatalf("expected levelSlot=WARNING after SetLevel, got %v", got)
	}

	if err := session.Config.SetConfig("logger", "level", "ERROR"); err != nil {
		t.Fatalf("SetConfig(logger.level=ERROR) failed: %v", err)
	}
	if got := session.loadLevel(); got != logger_models.LevelError {
		t.Fatalf("expected levelSlot=ERROR after live config update, got %v", got)
	}

	// Invalid live alias must NOT corrupt levelSlot
	if err := session.Config.SetConfig("logger", "level", "WARN"); err != nil {
		t.Fatalf("SetConfig(logger.level=WARN) failed: %v", err)
	}
	if got := session.loadLevel(); got != logger_models.LevelError {
		t.Fatalf("expected levelSlot to remain ERROR on invalid live alias, got %v", got)
	}

	closeSession(handle)
	if session.levelSlot != nil {
		t.Fatal("expected closeSession to free and clear levelSlot")
	}
}

// -----------------------------------------------------------------------------

func TestBorrowedDistconfHandle_NoSingleThreadTeardownDeadlock(t *testing.T) {
	setupIsolatedCGOConfig(t)

	dcHandle, err := distconf_bridge.NewE("standalone")
	if err != nil || dcHandle == 0 {
		t.Fatalf("distconf_bridge.NewE failed: handle=%d err=%v", dcHandle, err)
	}

	dcSession, err := distconf_bridge.AcquireSession(dcHandle)
	if err != nil {
		distconf_bridge.Close(dcHandle)
		t.Fatalf("AcquireSession failed: %v", err)
	}
	existingCfg := &config.DistConfig{Config: dcSession.Config}
	distconf_bridge.ReleaseSession(dcSession)

	cfg, log, err := bootstrap.InitE("borrowed-dc-test", "standalone", "devel", "INFO", false, existingCfg)
	if err != nil {
		distconf_bridge.Close(dcHandle)
		t.Fatalf("bootstrap.InitE with borrowed DistConf failed: %v", err)
	}
	uniHandle := registerFacadeSession(newFacadeSession(cfg, log, nil))

	// Reproduce single-threaded Python GC teardown order: DistConf_Close runs BEFORE UniLog_Close
	// on the exact same thread/goroutine and MUST return without deadlocking.
	distconf_bridge.Close(dcHandle)

	// Closed DistConf handle must no longer be borrowable by subsequent UniLog_Init calls
	if _, acqErr := distconf_bridge.AcquireSession(dcHandle); acqErr == nil {
		closeSession(uniHandle)
		t.Fatal("expected AcquireSession to reject closed DistConf handle")
	}

	// Active UniLog session remains safe to log and close cleanly afterwards
	log.Info("post-distconf-close-safe")
	closeSession(uniHandle)
}
