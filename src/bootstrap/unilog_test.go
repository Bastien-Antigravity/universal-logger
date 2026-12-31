package bootstrap

// =============================================================================
// ESSENTIAL PROCESS: Unit tests validating bootstrap initialization and default profile behaviors.
//
// DATA FLOW:
//   1. Executes bootstrap routines under test configurations.
//   2. Asserts non-nil sessions, default log levels, and clean shutdown.
//
// KEY PARAMETERS:
//   - TestInitService: Validates zero-config bootstrap entrypoint.
// =============================================================================

import (
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/Bastien-Antigravity/universal-logger/src/utils"

	toolbox_config "github.com/Bastien-Antigravity/microservice-toolbox/go/pkg/config"
)

func setupIsolatedBootstrapConfig(t *testing.T) {
	t.Helper()
	tmpDir := t.TempDir()
	t.Setenv("LOG_DIR", filepath.Join(tmpDir, "logs"))
	cfgPath := filepath.Join(tmpDir, "standalone.yaml")
	yamlContent := `common:
  name: "unilog-test"
  public_ip: "127.0.0.1"
`
	if err := os.WriteFile(cfgPath, []byte(yamlContent), 0o644); err != nil {
		t.Fatalf("Failed to write temp standalone config: %v", err)
	}
	t.Setenv("CONFIG_PATH", cfgPath)
}

func TestInitWithLocalNotifier(t *testing.T) {
	setupIsolatedBootstrapConfig(t)
	// Initialize with useLocalNotifier = true
	_, uniLog := Init("test-app", "standalone", "devel", "INFO", true, nil)
	defer uniLog.Close()

	if uniLog.GetNotifQueue() == nil {
		t.Fatal("Expected NotifQueue to be initialized when useLocalNotifier is true")
	}

	queue := uniLog.GetNotifQueue()
	if queue == nil {
		t.Fatal("Expected GetNotifQueue to return the initialized channel")
	}

	// Verify buffer size
	if cap(queue) != 1024 {
		t.Errorf("Expected NotifQueue buffer size to be 1024, got %d", cap(queue))
	}
}

func TestInitWithoutLocalNotifier(t *testing.T) {
	setupIsolatedBootstrapConfig(t)
	// Initialize with useLocalNotifier = false
	_, uniLog := Init("test-app", "standalone", "devel", "INFO", false, nil)
	defer uniLog.Close()

	if uniLog.GetNotifQueue() != nil {
		t.Fatal("Expected NotifQueue to be nil when useLocalNotifier is false")
	}

	if uniLog.GetNotifQueue() != nil {
		t.Fatal("Expected GetNotifQueue to return nil when not enabled")
	}
}

func TestInit_AsyncAndLegacyNoLockAlias(t *testing.T) {
	setupIsolatedBootstrapConfig(t)

	for _, profile := range []string{"async", "no_lock"} {
		t.Run(profile, func(t *testing.T) {
			_, uniLog := Init("test-async-alias", "standalone", profile, "INFO", true, nil)
			if uniLog == nil {
				t.Fatalf("Expected non-nil logger for profile %q", profile)
			}
			uniLog.Info("Initialized profile %s", profile)
			uniLog.Warning("Alert check for %s", profile)
			uniLog.Close()
		})
	}
}

func TestInitE_FailFastOnInvalidInputs(t *testing.T) {
	setupIsolatedBootstrapConfig(t)

	if _, _, err := InitE("svc", "standalone", "devel", "WARN", false, nil); err == nil {
		t.Fatal("Expected InitE to fail fast on non-canonical log level 'WARN'")
	}
	if _, _, err := InitE("svc", "standalone", "devel", "", false, nil); err == nil {
		t.Fatal("Expected InitE to fail fast on empty log level")
	}

	t.Setenv("CONFIG_PATH", filepath.Join(t.TempDir(), "does-not-exist.yaml"))
	if _, _, err := InitE("svc", "standalone", "devel", "INFO", false, nil); err == nil {
		t.Fatal("Expected InitE to fail fast when explicit CONFIG_PATH is missing")
	}
}

func TestInitWithOptionsE_AppConfigLogDirAndStrictLiveLevel(t *testing.T) {
	tmpDir := t.TempDir()
	customLogDir := filepath.Join(tmpDir, "appconfig-logs")
	cfgPath := filepath.Join(tmpDir, "standalone.yaml")
	yamlBody := "common:\n  name: \"appcfg-svc\"\n  public_ip: \"127.0.0.1\"\nlocal:\n  appcfg_svc:\n    log_dir: \"" + customLogDir + "\"\n"
	if err := os.WriteFile(cfgPath, []byte(yamlBody), 0o644); err != nil {
		t.Fatalf("Failed to write temp YAML: %v", err)
	}
	t.Setenv("CONFIG_PATH", cfgPath)

	ac, err := toolbox_config.LoadConfig("standalone", nil)
	if err != nil {
		t.Fatalf("LoadConfig failed: %v", err)
	}
	defer func() { _ = ac.Close() }()

	distCfg, uniLog, err := InitWithOptionsE(BootstrapOptions{
		Name:            "appcfg-svc",
		LoggerProfile:   "devel",
		InitialLogLevel: utils.LevelInfo,
		AppConfig:       ac,
	})
	if err != nil {
		t.Fatalf("InitWithOptionsE with AppConfig failed: %v", err)
	}

	// Malformed live logger.level must be ignored rather than silently resetting to INFO
	uniLog.SetLevel(utils.LevelError)
	if err := distCfg.SetConfig("logger", "level", "INVALID_ALIAS"); err != nil {
		t.Fatalf("SetConfig failed: %v", err)
	}
	if uniLog.GetLevel() != utils.LevelError {
		t.Fatalf("Expected malformed live level to preserve ERROR, got %v", uniLog.GetLevel())
	}

	uniLog.Error("appconfig-log-dir-sentinel")
	uniLog.Close()

	logFile := filepath.Join(customLogDir, "appcfg-svc.log")
	raw, err := os.ReadFile(logFile)
	if err != nil {
		t.Fatalf("Expected log file under AppConfig local.appcfg_svc.log_dir (%s): %v", logFile, err)
	}
	if !strings.Contains(string(raw), "appconfig-log-dir-sentinel") {
		t.Fatalf("Expected sentinel in %s, got: %s", logFile, string(raw))
	}
}
