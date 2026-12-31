package logger

// =============================================================================
// ESSENTIAL PROCESS: Unified logger facade coordinating flexible-logger delegates, lock-free metadata enrichment, zero-boxing 0-arg dispatch, atomic level observation, and polyglot caller forwarding. Failure policy: Short-circuit nil/suppressed calls cleanly; never panic on Close() or queue rebinding.
//
// DATA FLOW:
//   1. Receives logging calls across standard, domain, or polyglot FFI paths.
//   2. Evaluates severity threshold lock-free and reads pre-computed atomic.Pointer metadata snapshot.
//   3. Forwards 0-arg or single-buffer formatted entries to underlying flexible-logger engine with exact SetCallerSkip(2).
//
// KEY PARAMETERS:
//   - UniLog: Primary facade wrapper around flexible-logger Logger.
//   - atomicMeta: Lock-free pre-formatted metadata suffix and default module snapshot.
//   - levelHook: Optional atomic observer notified synchronously whenever SetLevel updates the threshold.
// =============================================================================

import (
	"fmt"
	"sort"
	"strings"
	"sync"
	"sync/atomic"

	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"
	"github.com/Bastien-Antigravity/universal-logger/src/utils"

	flex_interfaces "github.com/Bastien-Antigravity/flexible-logger/src/interfaces"
)

var _ interfaces.Logger = (*UniLog)(nil)

type metaSnapshot struct {
	suffix     string
	defaultMod string
}

type localNotifQueueSetter interface {
	SetLocalNotifQueue(chan *interfaces.NotifMessage)
}

// UniLog wraps the flexible-logger library.
type UniLog struct {
	Logger         flex_interfaces.Logger
	NotifQueue     <-chan *utils.NotifMessage
	OwnedNotifChan chan *utils.NotifMessage
	Metadata       map[string]string
	metaMu         sync.RWMutex
	atomicMeta     atomic.Pointer[metaSnapshot]
	levelHook      atomic.Pointer[func(utils.Level)]
	closeHooksMu   sync.Mutex
	closeHooks     []func()
	closeOnce      sync.Once
}

// -----------------------------------------------------------------------------

// NewUniLog initializes a new logger service from an existing logger instance.
func NewUniLog(logger flex_interfaces.Logger) *UniLog {
	res := &UniLog{
		Logger:   logger,
		Metadata: make(map[string]string),
	}

	// Initialize with 2 to skip both UniLog.logInternal and UniLog.<Helper/Log>
	if res.Logger != nil {
		res.Logger.SetCallerSkip(2)
	}

	return res
}

// -----------------------------------------------------------------------------

func (s *UniLog) updateMetaSnapshotLocked() {
	if len(s.Metadata) == 0 {
		s.atomicMeta.Store(nil)
		return
	}
	keys := make([]string, 0, len(s.Metadata))
	for k := range s.Metadata {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	tags := make([]string, 0, len(keys))
	for _, k := range keys {
		tags = append(tags, fmt.Sprintf("%s=%s", k, s.Metadata[k]))
	}
	defaultMod := s.Metadata["mod"]
	if defaultMod == "" {
		defaultMod = s.Metadata["module"]
	}
	s.atomicMeta.Store(&metaSnapshot{
		suffix:     fmt.Sprintf(" [meta: %s]", strings.Join(tags, " ")),
		defaultMod: defaultMod,
	})
}

// -----------------------------------------------------------------------------

// SetMetadata replaces all existing metadata with the provided map.
func (s *UniLog) SetMetadata(metadata map[string]string) {
	s.metaMu.Lock()
	defer s.metaMu.Unlock()
	s.Metadata = make(map[string]string, len(metadata))
	for k, v := range metadata {
		s.Metadata[k] = v
	}
	s.updateMetaSnapshotLocked()
}

// -----------------------------------------------------------------------------

// AddMetadata adds a single key-value pair to the logger's metadata.
func (s *UniLog) AddMetadata(key, value string) {
	s.metaMu.Lock()
	defer s.metaMu.Unlock()
	if s.Metadata == nil {
		s.Metadata = make(map[string]string)
	}
	s.Metadata[key] = value
	s.updateMetaSnapshotLocked()
}

// -----------------------------------------------------------------------------

// GetMetadata returns a thread-safe copy of the logger's metadata.
func (s *UniLog) GetMetadata() map[string]string {
	s.metaMu.RLock()
	defer s.metaMu.RUnlock()
	if s.Metadata == nil {
		return nil
	}
	res := make(map[string]string, len(s.Metadata))
	for k, v := range s.Metadata {
		res[k] = v
	}
	return res
}

// -----------------------------------------------------------------------------

func (s *UniLog) logInternal(level utils.Level, format string, args ...any) {
	if s.Logger == nil || level < s.Logger.GetLevel() {
		return
	}
	snap := s.atomicMeta.Load()
	if len(args) == 0 {
		if snap == nil || snap.suffix == "" {
			s.Logger.Log(level, format)
			return
		}
		s.Logger.Log(level, format+snap.suffix)
		return
	}
	if snap == nil || snap.suffix == "" {
		s.Logger.Log(level, format, args...)
		return
	}
	buf := make([]byte, 0, len(format)+len(snap.suffix)+32)
	buf = fmt.Appendf(buf, format, args...)
	buf = append(buf, snap.suffix...)
	s.Logger.Log(level, string(buf))
}

// -----------------------------------------------------------------------------

// Debug logs a message at Debug level.
func (s *UniLog) Debug(format string, args ...any) {
	s.logInternal(utils.LevelDebug, format, args...)
}

// -----------------------------------------------------------------------------

// Info logs a message at Info level.
func (s *UniLog) Info(format string, args ...any) {
	s.logInternal(utils.LevelInfo, format, args...)
}

// -----------------------------------------------------------------------------

// Warning logs a message at Warning level.
func (s *UniLog) Warning(format string, args ...any) {
	s.logInternal(utils.LevelWarning, format, args...)
}

// -----------------------------------------------------------------------------

// Error logs a message at Error level.
func (s *UniLog) Error(format string, args ...any) {
	s.logInternal(utils.LevelError, format, args...)
}

// -----------------------------------------------------------------------------

// Critical logs a message at Critical level.
func (s *UniLog) Critical(format string, args ...any) {
	s.logInternal(utils.LevelCritical, format, args...)
}

// -----------------------------------------------------------------------------

// Stream logs a message at Stream level.
func (s *UniLog) Stream(format string, args ...any) {
	s.logInternal(utils.LevelStream, format, args...)
}

// -----------------------------------------------------------------------------

// Logon logs a message at Logon level.
func (s *UniLog) Logon(format string, args ...any) {
	s.logInternal(utils.LevelLogon, format, args...)
}

// -----------------------------------------------------------------------------

// Logout logs a message at Logout level.
func (s *UniLog) Logout(format string, args ...any) {
	s.logInternal(utils.LevelLogout, format, args...)
}

// -----------------------------------------------------------------------------

// Trade logs a message at Trade level.
func (s *UniLog) Trade(format string, args ...any) {
	s.logInternal(utils.LevelTrade, format, args...)
}

// -----------------------------------------------------------------------------

// Schedule logs a message at Schedule level.
func (s *UniLog) Schedule(format string, args ...any) {
	s.logInternal(utils.LevelSchedule, format, args...)
}

// -----------------------------------------------------------------------------

// Report logs a message at Report level.
func (s *UniLog) Report(format string, args ...any) {
	s.logInternal(utils.LevelReport, format, args...)
}

// -----------------------------------------------------------------------------

// SetOnLevelChange registers an optional observer invoked whenever SetLevel updates the threshold.
func (s *UniLog) SetOnLevelChange(fn func(utils.Level)) {
	if fn == nil {
		s.levelHook.Store(nil)
		return
	}
	s.levelHook.Store(&fn)
}

// -----------------------------------------------------------------------------

// SetLevel sets the current log level and notifies any registered level-change observer.
func (s *UniLog) SetLevel(level utils.Level) {
	if s.Logger != nil {
		s.Logger.SetLevel(level)
	}
	if hook := s.levelHook.Load(); hook != nil && *hook != nil {
		(*hook)(level)
	}
}

// -----------------------------------------------------------------------------

// GetLevel returns the current log level.
func (s *UniLog) GetLevel() utils.Level {
	if s.Logger == nil {
		return utils.LevelNotSet
	}
	return s.Logger.GetLevel()
}

// -----------------------------------------------------------------------------

// Log logs a message at a specific level.
func (s *UniLog) Log(level utils.Level, format string, args ...any) {
	s.logInternal(level, format, args...)
}

// -----------------------------------------------------------------------------

// LogWithCaller logs a message with explicit caller stack metadata.
func (s *UniLog) LogWithCaller(level utils.Level, msg, file, line, function, module string) {
	if s.Logger == nil || level < s.Logger.GetLevel() {
		return
	}
	if snap := s.atomicMeta.Load(); snap != nil {
		if snap.suffix != "" {
			msg += snap.suffix
		}
		if module == "" {
			module = snap.defaultMod
		}
	}
	s.Logger.LogWithCaller(level, msg, file, line, function, module)
}

// -----------------------------------------------------------------------------

// SetCallerSkip sets the number of stack frames to skip when detecting source info.
// It automatically adds 2 to the provided skip value to account for UniLog facade layers.
func (s *UniLog) SetCallerSkip(skip int) {
	if s.Logger != nil {
		s.Logger.SetCallerSkip(skip + 2)
	}
}

// -----------------------------------------------------------------------------

// SetLocalNotifQueue binds a manual notification channel on underlying loggers supporting it.
// If UniLog previously owned an internal channel, it unbinds and closes that channel safely first.
func (s *UniLog) SetLocalNotifQueue(notifChan chan *interfaces.NotifMessage) {
	setter, ok := s.Logger.(localNotifQueueSetter)
	if !ok {
		return
	}
	if s.OwnedNotifChan != nil && s.OwnedNotifChan != notifChan {
		setter.SetLocalNotifQueue(nil)
		close(s.OwnedNotifChan)
		s.OwnedNotifChan = nil
	}
	setter.SetLocalNotifQueue(notifChan)
	s.NotifQueue = notifChan
}

// -----------------------------------------------------------------------------

// GetNotifQueue returns the internal notification queue for this logger.
// If the notifier was not enabled during Init, this will return nil.
func (s *UniLog) GetNotifQueue() <-chan *utils.NotifMessage {
	return s.NotifQueue
}

// -----------------------------------------------------------------------------

// Unwrap returns the underlying flexible-logger instance.
// This is used by internal utilities for high-performance sink access.
func (s *UniLog) Unwrap() any {
	return s.Logger
}

// -----------------------------------------------------------------------------

// Flush drains any buffered log entries to the underlying sink without closing the logger.
func (s *UniLog) Flush() error {
	if s.Logger == nil {
		return nil
	}
	type flusher interface {
		Flush() error
	}
	if fl, ok := s.Logger.(flusher); ok {
		return fl.Flush()
	}
	if unwrapper, ok := s.Logger.(interface{ Unwrap() any }); ok {
		if fl, ok := unwrapper.Unwrap().(flusher); ok {
			return fl.Flush()
		}
	}
	return nil
}

// -----------------------------------------------------------------------------

// AddCloseHook registers a teardown callback invoked once during Close().
func (s *UniLog) AddCloseHook(fn func()) {
	if fn == nil {
		return
	}
	s.closeHooksMu.Lock()
	s.closeHooks = append(s.closeHooks, fn)
	s.closeHooksMu.Unlock()
}

// -----------------------------------------------------------------------------

// Close closes the underlying logger idempotently and unbinds local notification queues safely.
func (s *UniLog) Close() {
	s.closeOnce.Do(func() {
		s.closeHooksMu.Lock()
		hooks := s.closeHooks
		s.closeHooks = nil
		s.closeHooksMu.Unlock()
		for _, hook := range hooks {
			hook()
		}

		s.levelHook.Store(nil)

		if setter, ok := s.Logger.(localNotifQueueSetter); ok {
			setter.SetLocalNotifQueue(nil)
		}
		if s.Logger != nil {
			s.Logger.Close()
		}
		if s.OwnedNotifChan != nil {
			close(s.OwnedNotifChan)
			s.OwnedNotifChan = nil
		}
	})
}
