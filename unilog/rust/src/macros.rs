//! ESSENTIAL PROCESS:
//! Exports compile-time caller-site logging macros (unilog_debug! through unilog_critical!)
//! that check zero-FFI atomic should_log() before evaluating $msg or calling log_loc()
//! with stack-formatted line!() (zero heap allocations on suppressed logs).
//!
//! DATA FLOW:
//! 1. Checks $logger.should_log($crate::LogLevel::*) via Relaxed atomic load (~1ns).
//! 2. Expands active caller invocations with file!(), line!(), and module_path!() via log_loc().
//!
//! KEY PARAMETERS:
//! - $logger: Reference to an initialized UniLog instance.
//! - $msg: Log message expression (lazily evaluated only when severity passes threshold).

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_info {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Info) {
            $logger.log_loc($crate::LogLevel::Info, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_debug {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Debug) {
            $logger.log_loc($crate::LogLevel::Debug, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_warning {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Warning) {
            $logger.log_loc($crate::LogLevel::Warning, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_critical {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Critical) {
            $logger.log_loc($crate::LogLevel::Critical, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_error {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Error) {
            $logger.log_loc($crate::LogLevel::Error, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_stream {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Stream) {
            $logger.log_loc($crate::LogLevel::Stream, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_logon {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Logon) {
            $logger.log_loc($crate::LogLevel::Logon, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_logout {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Logout) {
            $logger.log_loc($crate::LogLevel::Logout, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_trade {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Trade) {
            $logger.log_loc($crate::LogLevel::Trade, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_schedule {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Schedule) {
            $logger.log_loc($crate::LogLevel::Schedule, $msg, file!(), line!(), "?", module_path!());
        }
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_report {
    ($logger:expr, $msg:expr) => {
        if $logger.should_log($crate::LogLevel::Report) {
            $logger.log_loc($crate::LogLevel::Report, $msg, file!(), line!(), "?", module_path!());
        }
    };
}
