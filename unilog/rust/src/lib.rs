//! ESSENTIAL PROCESS:
//! Rust wrapper crate for universal-logger, providing safe Rust abstractions,
//! RAII lifecycle (Drop), handle-isolated callbacks, logging macros, metadata management, and C FFI bindings.
//!
//! DATA FLOW:
//! 1. Input: Rust string slices (&str), LogLevel enum values, and metadata maps.
//! 2. Logic: Converts Rust types to C-compatible pointers and delegates to ffi::UniLog_* C ABI.
//! 3. Output: Transmits structured logs, flushed buffers, and configuration updates across the FFI frontier.
//!
//! KEY PARAMETERS:
//! - app_name: Name identifier for the calling Rust service or client.
//! - config_profile: Configuration strategy profile ('standalone', 'service').
//! - logger_profile: Log sink configuration profile ('devel', 'production').

use libc::{c_int, uintptr_t};
use std::ffi::{CStr, CString};
use std::sync::Arc;

mod ffi;
mod level;
#[macro_use]
pub mod macros;

pub use level::LogLevel;

//-----------------------------------------------------------------------------------------------

pub struct UniLog {
    handle: uintptr_t,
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

        Ok(UniLog { handle })
    }

    //-----------------------------------------------------------------------------------------------

    /// Logs a message with custom metadata.
    pub fn log_with_metadata(
        &self,
        level: LogLevel,
        msg: &str,
        file: &str,
        line: &str,
        func: &str,
        module: &str,
    ) {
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

    /// Convenience logging methods with accurate caller file/line capture.
    #[track_caller]
    pub fn info(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Info, msg, loc.file(), &loc.line().to_string(), "info", "rust");
    }

    #[track_caller]
    pub fn debug(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Debug, msg, loc.file(), &loc.line().to_string(), "debug", "rust");
    }

    #[track_caller]
    pub fn warning(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Warning, msg, loc.file(), &loc.line().to_string(), "warning", "rust");
    }

    #[track_caller]
    pub fn error(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Error, msg, loc.file(), &loc.line().to_string(), "error", "rust");
    }

    #[track_caller]
    pub fn critical(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Critical, msg, loc.file(), &loc.line().to_string(), "critical", "rust");
    }

    #[track_caller]
    pub fn stream(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Stream, msg, loc.file(), &loc.line().to_string(), "stream", "rust");
    }

    #[track_caller]
    pub fn logon(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Logon, msg, loc.file(), &loc.line().to_string(), "logon", "rust");
    }

    #[track_caller]
    pub fn logout(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Logout, msg, loc.file(), &loc.line().to_string(), "logout", "rust");
    }

    #[track_caller]
    pub fn trade(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Trade, msg, loc.file(), &loc.line().to_string(), "trade", "rust");
    }

    #[track_caller]
    pub fn schedule(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Schedule, msg, loc.file(), &loc.line().to_string(), "schedule", "rust");
    }

    #[track_caller]
    pub fn report(&self, msg: &str) {
        let loc = std::panic::Location::caller();
        self.log_with_metadata(LogLevel::Report, msg, loc.file(), &loc.line().to_string(), "report", "rust");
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
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::sync::{Arc, Mutex, Once};
    use std::time::{Duration, Instant};

    static INIT_TEST_ENV: Once = Once::new();

    fn setup_isolated_test_env() {
        INIT_TEST_ENV.call_once(|| {
            let tmp_dir = std::env::temp_dir().join("unilog_rust_test");
            let log_dir = tmp_dir.join("logs");
            let _ = std::fs::create_dir_all(&log_dir);
            let cfg_path = tmp_dir.join("standalone.yaml");
            let _ = std::fs::write(
                &cfg_path,
                "common:\n  name: \"unilog-rust-test\"\n  public_ip: \"127.0.0.1\"\n",
            );
            std::env::set_var("CONFIG_PATH", &cfg_path);
            std::env::set_var("LOG_DIR", &log_dir);
        });
    }

    #[test]
    fn test_log_level_values() {
        assert_eq!(LogLevel::Debug as i32, 1);
        assert_eq!(LogLevel::Stream as i32, 2);
        assert_eq!(LogLevel::Info as i32, 3);
        assert_eq!(LogLevel::Warning as i32, 9);
        assert_eq!(LogLevel::Error as i32, 10);
        assert_eq!(LogLevel::Critical as i32, 11);
    }

    #[test]
    fn test_logger_lifecycle() {
        setup_isolated_test_env();
        let logger = UniLog::new("rust-test-lifecycle", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to initialize UniLog in test_logger_lifecycle");

        logger.set_level(LogLevel::Debug);
        assert_eq!(logger.get_level(), LogLevel::Debug);

        logger.set_level(LogLevel::Warning);
        assert_eq!(logger.get_level(), LogLevel::Warning);
    }

    #[test]
    fn test_metadata_operations() {
        setup_isolated_test_env();
        let logger = UniLog::new("rust-test-meta", "standalone", "devel", LogLevel::Debug, false, 0)
            .expect("failed to initialize UniLog in test_metadata_operations");

        logger.add_metadata("key1", "val1");
        logger.add_metadata("key2", "val2");

        let mut map = HashMap::new();
        map.insert("environment".to_string(), "test".to_string());
        map.insert("subsystem".to_string(), "rust_wrapper".to_string());
        logger.set_metadata(&map);

        logger.log_with_metadata(
            LogLevel::Info,
            "Rust message with caller metadata",
            "lib.rs",
            "320",
            "test_metadata_operations",
            "unilog::tests",
        );
        logger.stream("stream method check");
        logger.trade("trade method check");
    }

    #[test]
    fn test_logging_macros() {
        setup_isolated_test_env();
        let logger = UniLog::new("rust-test-macros", "standalone", "devel", LogLevel::Debug, false, 0)
            .expect("failed to initialize UniLog in test_logging_macros");

        unilog_debug!(logger, "Testing Rust debug macro");
        unilog_info!(logger, "Testing Rust info macro");
        unilog_warning!(logger, "Testing Rust warning macro");
        unilog_error!(logger, "Testing Rust error macro");
        unilog_critical!(logger, "Testing Rust critical macro");
        unilog_logon!(logger, "Testing Rust logon macro");
        unilog_logout!(logger, "Testing Rust logout macro");
        unilog_schedule!(logger, "Testing Rust schedule macro");
        unilog_report!(logger, "Testing Rust report macro");
    }

    #[test]
    fn test_config_operations() {
        setup_isolated_test_env();
        let logger = UniLog::new("rust-test-config", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to initialize UniLog in test_config_operations");

        logger.set_config("rust_section", "my_key", "my_value");
        let val = logger.get_config("rust_section", "my_key");
        assert_eq!(val, Some("my_value".to_string()));

        let missing = logger.get_config("rust_section", "non_existent");
        assert_eq!(missing, None);
    }

    #[test]
    fn test_flush_and_try_set_config() {
        setup_isolated_test_env();
        let logger = UniLog::new("rust-test-flush", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to initialize UniLog in test_flush_and_try_set_config");

        logger
            .try_set_config("rust_ex", "status", "ok")
            .expect("try_set_config should succeed");
        assert_eq!(
            logger.get_config("rust_ex", "status"),
            Some("ok".to_string())
        );
        assert!(
            logger.try_set_config("bad\0sec", "k", "v").is_err(),
            "interior NUL must return Err"
        );

        logger.info("flush verification message");
        logger.flush().expect("flush should succeed");
    }

    #[test]
    fn test_multi_instance_isolated_callbacks_and_drop() {
        setup_isolated_test_env();
        let logger_a = UniLog::new("rust-cb-a", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to init logger_a");
        let logger_b = UniLog::new("rust-cb-b", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to init logger_b");

        let events_a: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));
        let events_b: Arc<Mutex<Vec<String>>> = Arc::new(Mutex::new(Vec::new()));

        let ea = Arc::clone(&events_a);
        logger_a.on_config_update(move |payload| {
            ea.lock().unwrap().push(payload);
        });

        let eb = Arc::clone(&events_b);
        logger_b.on_config_update(move |payload| {
            eb.lock().unwrap().push(payload);
        });

        logger_a
            .try_set_config("iso_a", "token", "only_a")
            .expect("set_config on A");
        logger_b
            .try_set_config("iso_b", "token", "only_b")
            .expect("set_config on B");

        let deadline = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline {
            let a_ok = events_a
                .lock()
                .unwrap()
                .iter()
                .any(|s| s.contains("only_a"));
            let b_ok = events_b
                .lock()
                .unwrap()
                .iter()
                .any(|s| s.contains("only_b"));
            if a_ok && b_ok {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }

        {
            let a_vals = events_a.lock().unwrap();
            let b_vals = events_b.lock().unwrap();
            assert!(a_vals.iter().any(|s| s.contains("only_a")), "logger_a missed update");
            assert!(a_vals.iter().all(|s| !s.contains("only_b")), "logger_a received logger_b event");
            assert!(b_vals.iter().any(|s| s.contains("only_b")), "logger_b missed update");
            assert!(b_vals.iter().all(|s| !s.contains("only_a")), "logger_b received logger_a event");
        }

        // Dropping logger_a must NOT clear logger_b's callback registration
        drop(logger_a);

        logger_b
            .try_set_config("iso_b", "after_drop", "still_alive")
            .expect("set_config on B after dropping A");

        let deadline2 = Instant::now() + Duration::from_secs(2);
        while Instant::now() < deadline2 {
            if events_b
                .lock()
                .unwrap()
                .iter()
                .any(|s| s.contains("still_alive"))
            {
                break;
            }
            std::thread::sleep(Duration::from_millis(20));
        }
        assert!(
            events_b
                .lock()
                .unwrap()
                .iter()
                .any(|s| s.contains("still_alive")),
            "logger_b callback stopped firing after logger_a dropped"
        );

        // Verify panicking callback is safely caught across the C ABI boundary
        let logger_panic = UniLog::new("rust-cb-panic", "standalone", "devel", LogLevel::Info, false, 0)
            .expect("failed to init logger_panic");
        logger_panic.on_config_update(|_payload| {
            panic!("intentional test panic inside FFI callback");
        });
        logger_panic
            .try_set_config("panic_sec", "k", "v")
            .expect("set_config on panic logger");
        std::thread::sleep(Duration::from_millis(100));
        logger_panic.flush().expect("logger remains healthy after caught callback panic");
    }
}
