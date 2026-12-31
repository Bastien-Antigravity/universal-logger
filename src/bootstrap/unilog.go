package bootstrap

// =============================================================================
// ESSENTIAL PROCESS: Central bootstrap engine initializing distributed-config/AppConfig and flexible-logger into a unified UniLog facade with live level sync and local notification queues. Failure policy: Fail-Fast via InitE/InitWithOptionsE returning explicit errors; legacy 2-value Init/InitWithOptions emit canonical CRITICAL via isolated error_handler and return (nil, nil).
//
// DATA FLOW:
//   1. Resolves injected AppConfig/DistConfig or loads target profile via NewDistributedConfigE.
//   2. Builds the requested flexible-logger ProfileSpec with AppConfig propagation (mTLS, log_dir, rotation/drain).
//   3. Validates initial log level, binds optional local notification channel, and subscribes strict live logger.level updates.
//   4. Returns configured DistConfig and UniLog instances.
//
// KEY PARAMETERS:
//   - InitE / InitWithOptionsE: Fail-fast factory entrypoints returning explicit initialization errors.
//   - Init / InitWithOptions: Compatibility entrypoints delegating to InitE / InitWithOptionsE.
// =============================================================================

import (
	"fmt"
	"strings"

	"github.com/Bastien-Antigravity/universal-logger/src/config"
	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"
	"github.com/Bastien-Antigravity/universal-logger/src/logger"
	"github.com/Bastien-Antigravity/universal-logger/src/utils"

	distributed_config "github.com/Bastien-Antigravity/distributed-config"
	error_handler "github.com/Bastien-Antigravity/flexible-logger/src/error_handler"
	flexible_logger "github.com/Bastien-Antigravity/flexible-logger/src/interfaces"
	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
	"github.com/Bastien-Antigravity/flexible-logger/src/profiles"
	toolbox_config "github.com/Bastien-Antigravity/microservice-toolbox/go/pkg/config"
)

// -----------------------------------------------------------------------------
// Types
// -----------------------------------------------------------------------------

// BootstrapOptions defines the configuration parameters for initializing the subsystems.
type BootstrapOptions struct {
	Name             string
	ConfigProfile    string
	LoggerProfile    string
	InitialLogLevel  interfaces.Level
	UseLocalNotifier bool
	NotifQueueBuffer int                       // Size of the local notification queue (default: 1024)
	ExistingConfig   *config.DistConfig        // OPTIONAL: Inject an existing DistConfig instance
	AppConfig        *toolbox_config.AppConfig // OPTIONAL: Inject validated AppConfig preserving local.<svc>.tls and log_dir
	Metadata         map[string]string         // OPTIONAL: Fields to be added to all logs
}

// -----------------------------------------------------------------------------
// Internal Profile Assembly
// -----------------------------------------------------------------------------

func buildProfileLogger(
	profileName string,
	svcName string,
	ac *toolbox_config.AppConfig,
	rawCfg *distributed_config.Config,
	useLocalNotif bool,
) flexible_logger.Logger {
	baseSpec := func(label string, level logger_models.Level, caller bool) profiles.ProfileSpec {
		return profiles.ProfileSpec{
			Name:              svcName,
			ProfileLabel:      label,
			AppConfig:         ac,
			Config:            rawCfg,
			Level:             level,
			CollectCallerInfo: caller,
			SamplingRate:      1.0,
			UseLocalNotif:     useLocalNotif,
		}
	}

	switch strings.TrimSpace(profileName) {
	case "audit":
		spec := baseSpec("AuditLogger", logger_models.LevelInfo, true)
		spec.Console = profiles.ConsoleSpec{Enabled: true}
		spec.File = profiles.FileSpec{Enabled: true, SyncOnWrite: true, EmergencyFallback: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, Strategy: profiles.NetworkStrategyCritical, BlockingConnect: true, WarnOnMissingCap: true}
		spec.EnableRemoteNotif = true
		spec.WarnMissingNotifCap = true
		return profiles.BuildLogger(spec)

	case "cloud", "cloud_native":
		spec := baseSpec("CloudLogger", logger_models.LevelInfo, true)
		spec.Console = profiles.ConsoleSpec{Enabled: true, AsyncBuffer: 2048, JSON: true}
		spec.File = profiles.FileSpec{Enabled: true, AsyncBuffer: 4096, JSON: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 8192, Strategy: profiles.NetworkStrategyCloud}
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)

	case "devel":
		spec := baseSpec("DevelLogger", logger_models.LevelDebug, true)
		spec.Console = profiles.ConsoleSpec{Enabled: true}
		spec.File = profiles.FileSpec{Enabled: true, WarnOnOpenError: true}
		return profiles.BuildLogger(spec)

	case "high_perf":
		spec := baseSpec("HighPerfLogger", logger_models.LevelInfo, false)
		spec.Console = profiles.ConsoleSpec{FallbackOnly: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 16384, Strategy: profiles.NetworkStrategyPerformance}
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)

	case "minimal":
		spec := baseSpec("MinimalLogger", logger_models.LevelInfo, false)
		spec.Console = profiles.ConsoleSpec{Enabled: true, AsyncBuffer: 1024}
		return profiles.BuildLogger(spec)

	case "async", "no_lock":
		spec := baseSpec("AsyncLogger", logger_models.LevelInfo, false)
		spec.Console = profiles.ConsoleSpec{Enabled: true, AsyncBuffer: 1024}
		spec.File = profiles.FileSpec{Enabled: true, AsyncBuffer: 4096, WarnOnOpenError: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 8192, Strategy: profiles.NetworkStrategyPerformance, WarnOnMissingCap: true}
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)

	case "notif_logger":
		spec := baseSpec("AsyncLogger", logger_models.LevelInfo, false)
		spec.Console = profiles.ConsoleSpec{Enabled: true, AsyncBuffer: 1024}
		spec.File = profiles.FileSpec{Enabled: true, AsyncBuffer: 4096, WarnOnOpenError: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 8192, Strategy: profiles.NetworkStrategyPerformance, WarnOnMissingCap: true}
		spec.UseLocalNotif = true
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)

	case "", "standard":
		spec := baseSpec("StandardLogger", logger_models.LevelInfo, true)
		spec.Console = profiles.ConsoleSpec{Enabled: true}
		spec.File = profiles.FileSpec{Enabled: true, WarnOnOpenError: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 4096, Strategy: profiles.NetworkStrategyPerformance, WarnOnMissingCap: true}
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)

	default:
		error_handler.ReportInternalWarning(
			"UniLog.Bootstrap",
			"LoggerProfile",
			fmt.Sprintf("unrecognized logger profile %q for service %q; defaulting to standard profile", profileName, svcName),
		)
		spec := baseSpec("StandardLogger", logger_models.LevelInfo, true)
		spec.Console = profiles.ConsoleSpec{Enabled: true}
		spec.File = profiles.FileSpec{Enabled: true, WarnOnOpenError: true}
		spec.Network = profiles.NetworkSpec{Enabled: true, AsyncBuffer: 4096, Strategy: profiles.NetworkStrategyPerformance, WarnOnMissingCap: true}
		spec.EnableRemoteNotif = true
		return profiles.BuildLogger(spec)
	}
}

// -----------------------------------------------------------------------------
// Constructors
// -----------------------------------------------------------------------------

// InitE initializes both subsystems and fails fast on invalid level, service name, or config load errors.
func InitE(Name, ConfigProfile, LoggerProfile, LogLevel string, useLocalNotifier bool, existingConfig *config.DistConfig) (*config.DistConfig, interfaces.Logger, error) {
	level, err := utils.ParseLevelStrict(LogLevel)
	if err != nil || level == interfaces.LevelNotSet {
		return nil, nil, fmt.Errorf("bootstrap: invalid log level %q", LogLevel)
	}
	return InitWithOptionsE(BootstrapOptions{
		Name:             Name,
		ConfigProfile:    ConfigProfile,
		LoggerProfile:    LoggerProfile,
		InitialLogLevel:  level,
		UseLocalNotifier: useLocalNotifier,
		ExistingConfig:   existingConfig,
	})
}

// -----------------------------------------------------------------------------

// Init initializes both subsystems and returns both directly.
// Emits a canonical CRITICAL diagnostic via isolated error_handler and returns (nil, nil) on startup failure.
func Init(Name, ConfigProfile, LoggerProfile, LogLevel string, useLocalNotifier bool, existingConfig *config.DistConfig) (*config.DistConfig, interfaces.Logger) {
	cfg, log, err := InitE(Name, ConfigProfile, LoggerProfile, LogLevel, useLocalNotifier, existingConfig)
	if err != nil {
		error_handler.ReportInternalCritical("UniLog.Bootstrap", "Init", err, Name)
		return nil, nil
	}
	return cfg, log
}

// -----------------------------------------------------------------------------

// InitWithOptionsE initializes the subsystems using BootstrapOptions and fails fast on cold-path errors.
func InitWithOptionsE(opts BootstrapOptions) (*config.DistConfig, interfaces.Logger, error) {
	// 1. Validate InitialLogLevel upfront before allocating resources
	if opts.InitialLogLevel > interfaces.LevelCritical {
		return nil, nil, fmt.Errorf("bootstrap: invalid initial log level %d", opts.InitialLogLevel)
	}

	// 2. Initialize or Inject Config Service
	var distConfig *config.DistConfig
	ownsConfig := false
	switch {
	case opts.ExistingConfig != nil:
		distConfig = opts.ExistingConfig
	case opts.AppConfig != nil && opts.AppConfig.Config != nil:
		distConfig = &config.DistConfig{Config: opts.AppConfig.Config}
	default:
		var err error
		distConfig, err = config.NewDistributedConfigE(opts.ConfigProfile)
		if err != nil {
			return nil, nil, fmt.Errorf("bootstrap: load config profile %q: %w", opts.ConfigProfile, err)
		}
		ownsConfig = true
	}

	fail := func(err error) (*config.DistConfig, interfaces.Logger, error) {
		if ownsConfig && distConfig != nil {
			_ = distConfig.Close()
		}
		return nil, nil, err
	}

	// 3. Resolve Service Name without clobbering an injected shared config's existing name
	resolvedName := strings.TrimSpace(opts.Name)
	if resolvedName == "" && opts.AppConfig != nil {
		resolvedName = strings.TrimSpace(opts.AppConfig.GetServiceName())
	}
	if resolvedName == "" && distConfig != nil && distConfig.Config != nil && distConfig.Config.Config != nil {
		resolvedName = strings.TrimSpace(distConfig.Config.Common.Name)
	}
	if resolvedName == "" {
		return fail(fmt.Errorf("bootstrap: non-empty service Name or common.name is required"))
	}

	injectedShared := opts.ExistingConfig != nil || opts.AppConfig != nil
	if distConfig != nil && distConfig.Config != nil && distConfig.Config.Config != nil &&
		(!injectedShared || strings.TrimSpace(distConfig.Config.Common.Name) == "") {
		distConfig.Config.Common.Name = resolvedName
	}

	var rawCfg *distributed_config.Config
	if distConfig != nil {
		rawCfg = distConfig.Config
	}

	// 4. Initialize Logger using the selected profile with AppConfig propagation
	flexLogger := buildProfileLogger(opts.LoggerProfile, resolvedName, opts.AppConfig, rawCfg, opts.UseLocalNotifier)

	// 5. Apply initial Log Level and Metadata
	if opts.InitialLogLevel != interfaces.LevelNotSet {
		flexLogger.SetLevel(opts.InitialLogLevel)
	}
	unilog := logger.NewUniLog(flexLogger)

	if len(opts.Metadata) > 0 {
		unilog.SetMetadata(opts.Metadata)
	}

	// 6. Initialize Local Notifier if requested (or when notif_logger forced local notifier)
	if opts.UseLocalNotifier || strings.TrimSpace(opts.LoggerProfile) == "notif_logger" {
		bufferSize := opts.NotifQueueBuffer
		if bufferSize <= 0 {
			bufferSize = 1024
		}
		notifQueue := make(chan *utils.NotifMessage, bufferSize)
		unilog.NotifQueue = notifQueue
		unilog.OwnedNotifChan = notifQueue

		if wrapper, ok := flexLogger.(interface {
			SetLocalNotifQueue(chan *logger_models.NotifMessage)
		}); ok {
			wrapper.SetLocalNotifQueue(notifQueue)
		}
	}

	// 7. Register strict live LogLevel sync from config and detach on Close()
	unsubLevelSync := distConfig.SubscribeConfigUpdate(func(update map[string]map[string]string) {
		if section, ok := update["logger"]; ok {
			if levelStr, ok := section["level"]; ok {
				parsed, parseErr := logger_models.ParseLevelStrict(levelStr)
				if parseErr != nil || parsed == logger_models.LevelNotSet {
					error_handler.ReportInternalWarning(
						resolvedName,
						"LiveConfig.LogLevel",
						fmt.Sprintf("ignoring invalid live logger.level %q (keeping %s)", levelStr, unilog.GetLevel().String()),
					)
					return
				}
				unilog.SetLevel(parsed)
			}
		}
	})
	unilog.AddCloseHook(unsubLevelSync)

	return distConfig, unilog, nil
}

// -----------------------------------------------------------------------------

// InitWithOptions initializes the subsystems using BootstrapOptions.
// Emits a canonical CRITICAL diagnostic via isolated error_handler and returns (nil, nil) on failure.
func InitWithOptions(opts BootstrapOptions) (*config.DistConfig, interfaces.Logger) {
	cfg, log, err := InitWithOptionsE(opts)
	if err != nil {
		error_handler.ReportInternalCritical("UniLog.Bootstrap", "InitWithOptions", err, opts.Name)
		return nil, nil
	}
	return cfg, log
}
