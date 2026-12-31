//! ESSENTIAL PROCESS:
//! Unit and FFI integration tests for the unilog-rs Rust wrapper verifying log
//! level parity, zero-FFI atomic level_ptr gating, metadata operations, macros,
//! isolated per-handle callbacks, panic containment, and embedded DistConf C ABI v1.
//!
//! DATA FLOW:
//! 1. Provisions isolated temp standalone.yaml + LOG_DIR environment once per test binary.
//! 2. Exercises UniLog and embedded DistConf_* exports across lifecycle and error paths.
//!
//! KEY PARAMETERS:
//! - INIT_TEST_ENV: Once guard initializing hermetic temporary test configuration.

use super::*;
use std::collections::HashMap;
use std::sync::{Arc, Mutex, Once};
use std::time::{Duration, Instant};

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

#[test]
fn test_log_level_values() {
    assert_eq!(LogLevel::Debug as i32, 1);
    assert_eq!(LogLevel::Stream as i32, 2);
    assert_eq!(LogLevel::Info as i32, 3);
    assert_eq!(LogLevel::Warning as i32, 9);
    assert_eq!(LogLevel::Error as i32, 10);
    assert_eq!(LogLevel::Critical as i32, 11);
}

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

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

//-----------------------------------------------------------------------------------------------

#[test]
fn test_empty_app_name_live_level_ptr_and_embedded_distconf() {
    setup_isolated_test_env();

    assert!(
        UniLog::new("", "standalone", "devel", LogLevel::Info, false, 0).is_err(),
        "empty app_name must fail fast"
    );
    assert!(
        UniLog::new("   ", "standalone", "devel", LogLevel::Info, false, 0).is_err(),
        "blank app_name must fail fast"
    );

    let logger = UniLog::new("rust-live-ptr", "standalone", "devel", LogLevel::Info, false, 0)
        .expect("failed to initialize UniLog for level_ptr test");
    assert!(logger.should_log(LogLevel::Info));
    assert!(!logger.should_log(LogLevel::Debug));

    logger
        .try_set_config("logger", "level", "ERROR")
        .expect("live logger.level update should succeed");
    assert!(!logger.should_log(LogLevel::Info), "level_ptr must reflect live ERROR threshold");
    assert!(logger.should_log(LogLevel::Error));

    // Embedded DistConf C ABI v1 handshake + empty-value GetChecked roundtrip
    unsafe {
        assert_eq!(ffi::DistConf_GetABIVersion(), ffi::DISTCONF_ABI_VERSION);
        let prof = CString::new("standalone").unwrap();
        let h = ffi::DistConf_New(prof.as_ptr());
        assert_ne!(h, 0);
        assert_eq!(ffi::DistConf_IsValid(h), 1);

        let sec = CString::new("rust_dc").unwrap();
        let key = CString::new("empty_k").unwrap();
        let val = CString::new("").unwrap();
        assert_eq!(ffi::DistConf_Set(h, sec.as_ptr(), key.as_ptr(), val.as_ptr()), 1);

        let ptr = ffi::DistConf_Get(h, sec.as_ptr(), key.as_ptr());
        assert!(!ptr.is_null(), "DistConf_Get must return non-null for present empty string");
        assert_eq!(CStr::from_ptr(ptr).to_str().unwrap(), "");
        ffi::DistConf_FreeString(ptr);
        assert_eq!(ffi::DistConf_GetLastErrorCode(), 0);

        ffi::DistConf_Close(h);
        assert_eq!(ffi::DistConf_IsValid(h), 0);
    }
}

//-----------------------------------------------------------------------------------------------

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
