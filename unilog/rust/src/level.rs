//! ESSENTIAL PROCESS:
//! Defines the canonical Bastien-Antigravity LogLevel enum for the Rust universal-logger
//! crate and provides C/Go integer conversions matching flexible-logger/src/models/level.go.
//!
//! DATA FLOW:
//! 1. Maps canonical numeric severity codes (1..11) between Rust enum variants and libunilog C ABI.
//!
//! KEY PARAMETERS:
//! - LogLevel: Canonical severity levels (Debug through Critical).

use libc::c_int;

//-----------------------------------------------------------------------------------------------

#[derive(Debug, PartialEq, Eq, Clone, Copy)]
pub enum LogLevel {
    Debug = 1,
    Stream = 2,
    Info = 3,
    Logon = 4,
    Logout = 5,
    Trade = 6,
    Schedule = 7,
    Report = 8,
    Warning = 9,
    Error = 10,
    Critical = 11,
}

//-----------------------------------------------------------------------------------------------

impl LogLevel {
    /// Converts a raw GoInt (i64) severity returned by libunilog into a canonical LogLevel.
    pub fn from_raw(level: i64) -> Self {
        match level {
            1 => LogLevel::Debug,
            2 => LogLevel::Stream,
            3 => LogLevel::Info,
            4 => LogLevel::Logon,
            5 => LogLevel::Logout,
            6 => LogLevel::Trade,
            7 => LogLevel::Schedule,
            8 => LogLevel::Report,
            9 => LogLevel::Warning,
            10 => LogLevel::Error,
            11 => LogLevel::Critical,
            _ => LogLevel::Info,
        }
    }

    /// Converts a raw C integer severity returned by libunilog into a canonical LogLevel.
    pub fn from_c_int(level: c_int) -> Self {
        Self::from_raw(level as i64)
    }
}
