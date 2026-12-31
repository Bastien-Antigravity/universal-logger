package logger_test

// =============================================================================
// ESSENTIAL PROCESS: Reproducible Go -benchmem benchmarks quantifying UniLog facade hot-path latency and allocations across suppressed, 0-arg, formatted, metadata-enriched, and explicit caller paths.
//
// DATA FLOW:
//   1. Binds UniLog over a zero-allocation benchmark delegate logger.
//   2. Measures steady-state allocations and nanoseconds per operation via testing.B.
//
// KEY PARAMETERS:
//   - b: Go testing benchmark harness.
// =============================================================================

import (
	"testing"

	"github.com/Bastien-Antigravity/universal-logger/src/logger"
	"github.com/Bastien-Antigravity/universal-logger/src/utils"

	flex_interfaces "github.com/Bastien-Antigravity/flexible-logger/src/interfaces"
	flex_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// -----------------------------------------------------------------------------

type benchNoOpFlexLogger struct {
	level flex_models.Level
	count int64
}

func (b *benchNoOpFlexLogger) Debug(format string, args ...any)    {}
func (b *benchNoOpFlexLogger) Info(format string, args ...any)     {}
func (b *benchNoOpFlexLogger) Warning(format string, args ...any)  {}
func (b *benchNoOpFlexLogger) Error(format string, args ...any)    {}
func (b *benchNoOpFlexLogger) Critical(format string, args ...any) {}
func (b *benchNoOpFlexLogger) Stream(format string, args ...any)   {}
func (b *benchNoOpFlexLogger) Logon(format string, args ...any)    {}
func (b *benchNoOpFlexLogger) Logout(format string, args ...any)   {}
func (b *benchNoOpFlexLogger) Trade(format string, args ...any)    {}
func (b *benchNoOpFlexLogger) Schedule(format string, args ...any) {}
func (b *benchNoOpFlexLogger) Report(format string, args ...any)   {}
func (b *benchNoOpFlexLogger) Log(level flex_models.Level, format string, args ...any) {
	b.count++
}
func (b *benchNoOpFlexLogger) LogWithCaller(level flex_models.Level, msg, file, line, function, module string) {
	b.count++
}
func (b *benchNoOpFlexLogger) SetLevel(level flex_models.Level) { b.level = level }
func (b *benchNoOpFlexLogger) GetLevel() flex_models.Level      { return b.level }
func (b *benchNoOpFlexLogger) SetCallerSkip(skip int)           {}
func (b *benchNoOpFlexLogger) Close()                           {}

var _ flex_interfaces.Logger = (*benchNoOpFlexLogger)(nil)

// -----------------------------------------------------------------------------

func BenchmarkUniLog_SuppressedLevel(b *testing.B) {
	ul := logger.NewUniLog(&benchNoOpFlexLogger{level: flex_models.LevelInfo})
	defer ul.Close()
	ul.AddMetadata("env", "prod")

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ul.Debug("suppressed hot-path tick")
	}
}

// -----------------------------------------------------------------------------

func BenchmarkUniLog_ZeroArgNoMeta(b *testing.B) {
	ul := logger.NewUniLog(&benchNoOpFlexLogger{level: flex_models.LevelDebug})
	defer ul.Close()

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ul.Info("orderbook depth nominal")
	}
}

// -----------------------------------------------------------------------------

func BenchmarkUniLog_ZeroArgWithMeta(b *testing.B) {
	ul := logger.NewUniLog(&benchNoOpFlexLogger{level: flex_models.LevelDebug})
	defer ul.Close()
	ul.AddMetadata("mission_id", "RC-009")

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ul.Info("orderbook depth nominal")
	}
}

// -----------------------------------------------------------------------------

func BenchmarkUniLog_FormattedWithMeta(b *testing.B) {
	ul := logger.NewUniLog(&benchNoOpFlexLogger{level: flex_models.LevelDebug})
	defer ul.Close()
	ul.AddMetadata("mission_id", "RC-009")

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ul.Info("processed batch %d status=%s", i, "ok")
	}
}

// -----------------------------------------------------------------------------

func BenchmarkUniLog_LogWithCaller(b *testing.B) {
	ul := logger.NewUniLog(&benchNoOpFlexLogger{level: flex_models.LevelDebug})
	defer ul.Close()
	ul.AddMetadata("mission_id", "RC-009")

	b.ReportAllocs()
	b.ResetTimer()
	for i := 0; i < b.N; i++ {
		ul.LogWithCaller(utils.LevelInfo, "polyglot bridge event", "worker.py", "42", "run", "svc.worker")
	}
}
