//! ESSENTIAL PROCESS:
//! Declares raw C ABI FFI bindings to libunilog (UniLog_* and DistConf_*) and manages
//! thread-safe Rust callback trampolines for live config and notification updates.
//!
//! DATA FLOW:
//! 1. Receives C pointers across the FFI boundary from Go c-shared libunilog.
//! 2. Dispatches UTF-8 JSON payloads to registered Rust closures via Arc clones.
//!
//! KEY PARAMETERS:
//! - GLOBAL_CONFIG_CB: Thread-safe callback slot for live configuration updates.
//! - GLOBAL_NOTIF_CB: Thread-safe callback slot for local notification callbacks.

use libc::{c_char, c_int, uintptr_t};
use once_cell::sync::Lazy;
use std::ffi::CStr;
use std::sync::{Arc, Mutex};

//-----------------------------------------------------------------------------------------------

#[link(name = "unilog")]
#[allow(dead_code)]
extern "C" {
    pub(crate) fn UniLog_Init(
        app_name: *const c_char,
        config_profile: *const c_char,
        logger_profile: *const c_char,
        log_level: c_int,
        use_local_notifier: c_int,
        config_handle: uintptr_t,
    ) -> uintptr_t;
    pub(crate) fn UniLog_Close(handle: uintptr_t);
    pub(crate) fn UniLog_Config_Get(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
    ) -> *mut c_char;
    pub(crate) fn UniLog_Config_Set(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
        value: *const c_char,
    );
    pub(crate) fn UniLog_OnConfigUpdate(handle: uintptr_t, cb: extern "C" fn(*const c_char));
    pub(crate) fn UniLog_RegisterNotifCallback(
        handle: uintptr_t,
        cb: extern "C" fn(*const c_char),
    );
    pub(crate) fn UniLog_LogWithMetadata(
        handle: uintptr_t,
        level: i64,
        msg: *const c_char,
        file: *const c_char,
        line: *const c_char,
        function: *const c_char,
        module: *const c_char,
    );
    pub(crate) fn UniLog_SetLevel(handle: uintptr_t, level: i64);
    pub(crate) fn UniLog_GetLevel(handle: uintptr_t) -> c_int;
    pub(crate) fn UniLog_AddMetadata(
        handle: uintptr_t,
        key: *const c_char,
        value: *const c_char,
    );
    pub(crate) fn UniLog_SetMetadata(handle: uintptr_t, json_metadata: *const c_char);

    // DISTCONF COMPATIBILITY LAYER
    pub(crate) fn DistConf_New(profile: *const c_char) -> uintptr_t;
    pub(crate) fn DistConf_Get(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
    ) -> *mut c_char;
    pub(crate) fn DistConf_Set(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
        value: *const c_char,
    );
    pub(crate) fn DistConf_GetFullConfig(handle: uintptr_t) -> *mut c_char;
    pub(crate) fn DistConf_Close(handle: uintptr_t);
}

//-----------------------------------------------------------------------------------------------

/// Global callback storage for C -> Rust bridge.
/// Uses Arc to allow releasing the lock before invoking callbacks, preventing deadlocks.
pub(crate) static GLOBAL_CONFIG_CB: Lazy<
    Mutex<Option<Arc<dyn Fn(String) + Send + Sync + 'static>>>,
> = Lazy::new(|| Mutex::new(None));
pub(crate) static GLOBAL_NOTIF_CB: Lazy<
    Mutex<Option<Arc<dyn Fn(String) + Send + Sync + 'static>>>,
> = Lazy::new(|| Mutex::new(None));

//-----------------------------------------------------------------------------------------------

pub(crate) extern "C" fn c_callback_bridge(json_data: *const c_char) {
    let cb_opt = if let Ok(guard) = GLOBAL_CONFIG_CB.lock() {
        guard.clone()
    } else {
        None
    };
    if let Some(cb) = cb_opt {
        // Safety: json_data is a valid null-terminated UTF-8 C string produced by Go libunilog.
        let s = unsafe { CStr::from_ptr(json_data).to_string_lossy().into_owned() };
        cb(s);
    }
}

//-----------------------------------------------------------------------------------------------

pub(crate) extern "C" fn c_notif_callback_bridge(json_data: *const c_char) {
    let cb_opt = if let Ok(guard) = GLOBAL_NOTIF_CB.lock() {
        guard.clone()
    } else {
        None
    };
    if let Some(cb) = cb_opt {
        // Safety: json_data is a valid null-terminated UTF-8 C string produced by Go libunilog.
        let s = unsafe { CStr::from_ptr(json_data).to_string_lossy().into_owned() };
        cb(s);
    }
}
