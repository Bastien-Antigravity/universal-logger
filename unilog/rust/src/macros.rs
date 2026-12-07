//! ESSENTIAL PROCESS:
//! Exports compile-time caller-site logging macros (unilog_debug! through unilog_critical!)
//! that capture file!(), line!(), and module_path!() before delegating to UniLog.
//!
//! DATA FLOW:
//! 1. Expands caller macro invocations with source location metadata.
//! 2. Invokes $logger.log_with_metadata with the matching canonical $crate::LogLevel.
//!
//! KEY PARAMETERS:
//! - $logger: Reference to an initialized UniLog instance.
//! - $msg: Log message string slice.

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_info {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Info, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_debug {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Debug, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_warning {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Warning, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_critical {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Critical, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_error {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Error, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_stream {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Stream, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_logon {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Logon, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_logout {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Logout, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_trade {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Trade, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_schedule {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Schedule, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}

//-----------------------------------------------------------------------------------------------

#[macro_export]
macro_rules! unilog_report {
    ($logger:expr, $msg:expr) => {
        $logger.log_with_metadata($crate::LogLevel::Report, $msg, file!(), &line!().to_string(), "?", module_path!());
    };
}
