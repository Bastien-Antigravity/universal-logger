package utils

// =============================================================================
// ESSENTIAL PROCESS: Log level parsing and string conversion utilities for polyglot interoperability. Failure policy: ParseLevelStrict fails fast on unknown or non-canonical level aliases.
//
// DATA FLOW:
//   1. Ingests string severity representations.
//   2. Maps strictly or permissively to canonical Level enumeration constants.
//
// KEY PARAMETERS:
//   - ParseLevelStrict: Strict canonical level parser returning an explicit error for invalid labels.
//   - GetLogLevel: Permissive parser retained for backward-compatible callers.
// =============================================================================

import (
	"github.com/Bastien-Antigravity/universal-logger/src/interfaces"

	logger_models "github.com/Bastien-Antigravity/flexible-logger/src/models"
)

// -----------------------------------------------------------------------------

// Level mirrors the universal-logger Level using a type alias.
type Level = interfaces.Level

// -----------------------------------------------------------------------------

// Log level constants mirrored from universal-logger interfaces for easy access.
const (
	LevelNotSet   = interfaces.LevelNotSet
	LevelDebug    = interfaces.LevelDebug
	LevelStream   = interfaces.LevelStream
	LevelInfo     = interfaces.LevelInfo
	LevelLogon    = interfaces.LevelLogon
	LevelLogout   = interfaces.LevelLogout
	LevelTrade    = interfaces.LevelTrade
	LevelSchedule = interfaces.LevelSchedule
	LevelReport   = interfaces.LevelReport
	LevelWarning  = interfaces.LevelWarning
	LevelError    = interfaces.LevelError
	LevelCritical = interfaces.LevelCritical
)

// -----------------------------------------------------------------------------

// ParseLevelStrict parses a canonical 12-level string token and fails fast on unknown aliases.
func ParseLevelStrict(logLevel string) (Level, error) {
	return logger_models.ParseLevelStrict(logLevel)
}

// -----------------------------------------------------------------------------

// GetLogLevel converts string to Level.
func GetLogLevel(LogLevel string) Level {
	return logger_models.ParseLevel(LogLevel)
}
