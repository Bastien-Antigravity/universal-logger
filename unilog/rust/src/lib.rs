//! ESSENTIAL PROCESS:
//! Rust wrapper crate for universal-logger, providing safe Rust abstractions,
//! RAII lifecycle (Drop), zero-FFI atomic level gating via UniLog_GetLevelPtr,
//! stack-allocated caller line formatting, handle-isolated callbacks, and C FFI bindings.
//! Boundary Failure Policy: Fail-Fast returning Err on ABI mismatch, empty app_name,
//! interior NUL strings, or null CGO handles; clear level_ptr before UniLog_Close on Drop.
//!
//! DATA FLOW:
//! 1. Input: Rust string slices (&str), LogLevel enum values, and metadata maps.
//! 2. Logic: Short-circuits suppressed logs via AtomicI32 level_ptr (~1ns), formats line numbers
//!    on the stack without heap allocation, and delegates active events to ffi::UniLog_*.
//! 3. Output: Transmits structured logs, flushed buffers, and configuration updates across C ABI v2.
//!
//! KEY PARAMETERS:
//! - app_name: Non-empty identifier for the calling Rust service or client.
//! - config_profile: Configuration strategy profile ('standalone', 'service').
//! - logger_profile: Log sink configuration profile ('devel', 'standard', 'async', etc.).

use libc::{c_int, uintptr_t};
use std::ffi::{CStr, CString};
use std::sync::atomic::{AtomicI32, Ordering};
use std::sync::Arc;

mod ffi;
mod level;
#[macro_use]
pub mod macros;

pub use level::LogLevel;

//-----------------------------------------------------------------------------------------------

pub struct UniLog {
    handle: uintptr_t,
    level_ptr: *const AtomicI32,
}

// Safety: FacadeSession in Go uses lock-free atomic acquire/release guards and level_ptr
// points to an aligned C-heap int32 updated atomically for the entire lifetime of handle.
unsafe impl Send for UniLog {}
unsafe impl Sync for UniLog {}

//-----------------------------------------------------------------------------------------------

#[inline]
fn format_line_stack(mut line: u32, buf: &mut [u8; 16]) -> &str {
    let mut pos = buf.len();
    if line == 0 {
        pos -= 1;
        buf[pos] = b'0';
    } else {
        while line > 0 {
            pos -= 1;
            buf[pos] = b'0' + (line % 10) as u8;
            line /= 10;
        }
    }
    // Safety: buf[pos..] contains exclusively ASCII digits '0'..='9'.
    unsafe { std::str::from_utf8_unchecked(&buf[pos..]) }
}

//-----------------------------------------------------------------------------------------------

impl UniLog {
    /// Initializes a new logger session via the Go shared library.
    pub fn new(
        app_name: &str,
        config_profile: &str,
        logger_profile: &str,
        log_level: LogLevel,
        use_local_notifier: bool,
        config_handle: uintptr_t,
    ) -> Result<Self, String> {
        if app_name.trim().is_empty() {
            return Err("app_name must not be empty".to_string());
        }

        // Safety: UniLog_GetABIVersion is a pure constant-returning C ABI probe.
        let abi = unsafe { ffi::UniLog_GetABIVersion() };
        if abi != ffi::UNILOG_ABI_VERSION {
            return Err(format!(
                "UniLog ABI mismatch: expected ABI v{}, loaded libunilog ABI v{}",
                ffi::UNILOG_ABI_VERSION,
                abi
            ));
        }

        let c_app = CString::new(app_name).map_err(|e| e.to_string())?;
        let c_conf = CString::new(config_profile).map_err(|e| e.to_string())?;
        let c_log = CString::new(logger_profile).map_err(|e| e.to_string())?;
        // Safety: C strings remain valid for the duration of UniLog_Init.
        let handle = unsafe {
            ffi::UniLog_Init(
                c_app.as_ptr(),
                c_conf.as_ptr(),
                c_log.as_ptr(),
                log_level as c_int,
                if use_local_notifier { 1 } else { 0 },
                config_handle,
            )
        };

        if handle == 0 {
            return Err("Failed to initialize UniLog (Go backend)".to_string());
        }

        // Safety: UniLog_GetLevelPtr returns a valid aligned C-heap int* owned by the session until UniLog_Close.
        let level_ptr = unsafe { ffi::UniLog_GetLevelPtr(handle) as *const AtomicI32 };
        Ok(UniLog { handle, level_ptr })
    }

    //-----------------------------------------------------------------------------------------------

    /// Returns true if the given severity passes the live atomic threshold without crossing CGO.
    #[inline]
    pub fn should_log(&self, level: LogLevel) -> bool {
        if self.level_ptr.is_null() {
            return true;
        }
        // Safety: level_ptr remains valid for the entire lifetime of &self and is nulled before UniLog_Close.
        let min_level = unsafe { (*self.level_ptr).load(Ordering::Relaxed) };
        (level as i32) >= min_level
    }

    //-----------------------------------------------------------------------------------------------

    /// Logs a message with explicit caller metadata, short-circuiting suppressed levels before allocation.
    pub fn log_with_metadata(
        &self,
        level: LogLevel,
        msg: &str,
        file: &str,
        line: &str,
        func: &str,
        module: &str,
    ) {
        if !self.should_log(level) {
            return;
        }

        let c_msg = CString::new(msg).unwrap_or_default();
        let c_file = CString::new(file).unwrap_or_default();
        let c_line = CString::new(line).unwrap_or_default();
        let c_func = CString::new(func).unwrap_or_default();
        let c_module = CString::new(module).unwrap_or_default();

        // Safety: handle is valid for &self and all CStrings stay alive across the call.
        unsafe {
            ffi::UniLog_LogWithMetadata(
                self.handle,
                level as i64,
                c_msg.as_ptr(),
                c_file.as_ptr(),
                c_line.as_ptr(),
                c_func.as_ptr(),
                c_module.as_ptr(),
            );
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Logs a message with stack-formatted u32 line number and zero-FFI level gating.
    #[inline]
    pub fn log_loc(
        &self,
        level: LogLevel,
        msg: &str,
        file: &str,
        line: u32,
        func: &str,
        module: &str,
    ) {
        if !self.should_log(level) {
            return;
        }
        let mut buf = [0u8; 16];
        let line_str = format_line_stack(line, &mut buf);
        self.log_with_metadata(level, msg, file, line_str, func, module);
    }

    //-----------------------------------------------------------------------------------------------

    /// Convenience logging methods with accurate caller file/line capture and zero-FFI suppressed gating.
    #[track_caller]
    pub fn info(&self, msg: &str) {
        if !self.should_log(LogLevel::Info) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Info, msg, loc.file(), loc.line(), "info", "rust");
    }

    #[track_caller]
    pub fn debug(&self, msg: &str) {
        if !self.should_log(LogLevel::Debug) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Debug, msg, loc.file(), loc.line(), "debug", "rust");
    }

    #[track_caller]
    pub fn warning(&self, msg: &str) {
        if !self.should_log(LogLevel::Warning) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Warning, msg, loc.file(), loc.line(), "warning", "rust");
    }

    #[track_caller]
    pub fn error(&self, msg: &str) {
        if !self.should_log(LogLevel::Error) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Error, msg, loc.file(), loc.line(), "error", "rust");
    }

    #[track_caller]
    pub fn critical(&self, msg: &str) {
        if !self.should_log(LogLevel::Critical) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Critical, msg, loc.file(), loc.line(), "critical", "rust");
    }

    #[track_caller]
    pub fn stream(&self, msg: &str) {
        if !self.should_log(LogLevel::Stream) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Stream, msg, loc.file(), loc.line(), "stream", "rust");
    }

    #[track_caller]
    pub fn logon(&self, msg: &str) {
        if !self.should_log(LogLevel::Logon) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Logon, msg, loc.file(), loc.line(), "logon", "rust");
    }

    #[track_caller]
    pub fn logout(&self, msg: &str) {
        if !self.should_log(LogLevel::Logout) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Logout, msg, loc.file(), loc.line(), "logout", "rust");
    }

    #[track_caller]
    pub fn trade(&self, msg: &str) {
        if !self.should_log(LogLevel::Trade) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Trade, msg, loc.file(), loc.line(), "trade", "rust");
    }

    #[track_caller]
    pub fn schedule(&self, msg: &str) {
        if !self.should_log(LogLevel::Schedule) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Schedule, msg, loc.file(), loc.line(), "schedule", "rust");
    }

    #[track_caller]
    pub fn report(&self, msg: &str) {
        if !self.should_log(LogLevel::Report) {
            return;
        }
        let loc = std::panic::Location::caller();
        self.log_loc(LogLevel::Report, msg, loc.file(), loc.line(), "report", "rust");
    }

    //-----------------------------------------------------------------------------------------------

    /// Retrieves a configuration value, freeing the returned string with the library allocator.
    pub fn get_config(&self, section: &str, key: &str) -> Option<String> {
        let c_sec = CString::new(section).ok()?;
        let c_key = CString::new(key).ok()?;

        // Safety: UniLog_Config_Get returns a C-allocated string freed immediately via UniLog_FreeString.
        unsafe {
            let ptr = ffi::UniLog_Config_Get(self.handle, c_sec.as_ptr(), c_key.as_ptr());
            if ptr.is_null() {
                return None;
            }
            let res = CStr::from_ptr(ptr).to_string_lossy().into_owned();
            ffi::UniLog_FreeString(ptr);
            Some(res)
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Updates a configuration value and returns an explicit Result reflecting Go-side errors.
    pub fn try_set_config(&self, section: &str, key: &str, value: &str) -> Result<(), String> {
        let c_sec = CString::new(section).map_err(|e| e.to_string())?;
        let c_key = CString::new(key).map_err(|e| e.to_string())?;
        let c_val = CString::new(value).map_err(|e| e.to_string())?;

        // Safety: handle and CStrings are valid for the duration of the FFI call.
        let rc = unsafe {
            ffi::UniLog_Config_SetEx(self.handle, c_sec.as_ptr(), c_key.as_ptr(), c_val.as_ptr())
        };
        if rc != ffi::UNILOG_OK {
            return Err(format!("UniLog_Config_SetEx failed with code {}", rc));
        }
        Ok(())
    }

    //-----------------------------------------------------------------------------------------------

    /// Updates a configuration value in memory (infallible compatibility wrapper).
    pub fn set_config(&self, section: &str, key: &str, value: &str) {
        let _ = self.try_set_config(section, key, value);
    }

    //-----------------------------------------------------------------------------------------------

    /// Flushes buffered log entries to the underlying sink without closing the session.
    pub fn flush(&self) -> Result<(), String> {
        // Safety: handle is valid for &self.
        let rc = unsafe { ffi::UniLog_FlushEx(self.handle) };
        if rc != ffi::UNILOG_OK {
            return Err(format!("UniLog_FlushEx failed with code {}", rc));
        }
        Ok(())
    }

    //-----------------------------------------------------------------------------------------------

    /// Registers a per-session callback invoked on live configuration updates.
    pub fn on_config_update<F>(&self, cb: F)
    where
        F: Fn(String) + Send + Sync + 'static,
    {
        if let Ok(mut guard) = ffi::CONFIG_CALLBACKS.lock() {
            guard.insert(self.handle, Arc::new(cb));
        }
        // Safety: c_callback_bridge_ex has extern "C" ABI matching UniLog_OnConfigUpdateEx.
        unsafe {
            let _ = ffi::UniLog_OnConfigUpdateEx(self.handle, Some(ffi::c_callback_bridge_ex));
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Registers a per-session callback executed when a local notification is received.
    pub fn on_notification<F>(&self, cb: F)
    where
        F: Fn(String) + Send + Sync + 'static,
    {
        if let Ok(mut guard) = ffi::NOTIF_CALLBACKS.lock() {
            guard.insert(self.handle, Arc::new(cb));
        }
        // Safety: c_notif_callback_bridge_ex has extern "C" ABI matching UniLog_RegisterNotifCallbackEx.
        unsafe {
            let _ = ffi::UniLog_RegisterNotifCallbackEx(
                self.handle,
                Some(ffi::c_notif_callback_bridge_ex),
            );
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Dynamically updates the log level.
    pub fn set_level(&self, level: LogLevel) {
        // Safety: handle is valid for &self.
        unsafe {
            ffi::UniLog_SetLevel(self.handle, level as i64);
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Retrieves the current log level from the Go core.
    pub fn get_level(&self) -> LogLevel {
        // Safety: handle is valid for &self.
        let level = unsafe { ffi::UniLog_GetLevel(self.handle) };
        LogLevel::from_raw(level)
    }

    //-----------------------------------------------------------------------------------------------

    /// Adds a single metadata field to all future logs.
    pub fn add_metadata(&self, key: &str, value: &str) {
        let c_key = CString::new(key).unwrap_or_default();
        let c_val = CString::new(value).unwrap_or_default();
        // Safety: handle and CStrings are valid for the duration of the FFI call.
        unsafe {
            ffi::UniLog_AddMetadata(self.handle, c_key.as_ptr(), c_val.as_ptr());
        }
    }

    //-----------------------------------------------------------------------------------------------

    /// Replaces all metadata with the provided JSON-serializable map.
    pub fn set_metadata(&self, metadata: &std::collections::HashMap<String, String>) {
        if let Ok(json_data) = serde_json::to_string(metadata) {
            let c_json = CString::new(json_data).unwrap_or_default();
            // Safety: handle and c_json remain valid across the FFI call.
            unsafe {
                ffi::UniLog_SetMetadata(self.handle, c_json.as_ptr());
            }
        }
    }
}

//-----------------------------------------------------------------------------------------------

impl Drop for UniLog {
    fn drop(&mut self) {
        // Clear level_ptr BEFORE UniLog_Close frees the underlying C-heap level slot.
        self.level_ptr = std::ptr::null();
        // Close the Go session first so all background callback pumps drain before removing Rust slots.
        // Safety: handle is owned exclusively by this UniLog instance and closed once on Drop.
        unsafe {
            ffi::UniLog_Close(self.handle);
        }
        if let Ok(mut guard) = ffi::CONFIG_CALLBACKS.lock() {
            guard.remove(&self.handle);
        }
        if let Ok(mut guard) = ffi::NOTIF_CALLBACKS.lock() {
            guard.remove(&self.handle);
        }
    }
}

//-----------------------------------------------------------------------------------------------
// TESTS
//-----------------------------------------------------------------------------------------------

#[cfg(test)]
mod tests;
