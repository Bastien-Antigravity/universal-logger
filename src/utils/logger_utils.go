package utils

// =============================================================================
// ESSENTIAL PROCESS: Logging utilities providing polyglot caller metadata dispatch and facade bridging. Failure policy: Ignore nil logger safely on cold/hot dispatch without panicking.
//
// DATA FLOW:
//   1. Receives explicit caller stack metadata from polyglot CGO bridge.
//   2. Delegates execution directly to LogWithCaller preserving filtering, sampling, and alerts.
//
// KEY PARAMETERS:
//   - LogWithMetadata: Injects explicit caller metadata (file, line, function, module).
// =============================================================================

import (
	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"
)

// -----------------------------------------------------------------------------

// Logger mirrors the universal-logger main interface using a type alias.
// This allows consumers to use the Logger interface without direct dependency on flexible-logger.
type Logger = interfaces.Logger

// -----------------------------------------------------------------------------

// LogWithMetadata allows manual injection of stack metadata.
// It delegates directly to LogWithCaller on the Logger interface for maximum performance.
func LogWithMetadata(logger Logger, level Level, msg, file, line, function, module string) {
	if logger == nil {
		return
	}
	logger.LogWithCaller(level, msg, file, line, function, module)
}
