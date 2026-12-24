//! ESSENTIAL PROCESS:
//! Declares raw C ABI FFI bindings to libunilog (UniLog_* and DistConf_*) and manages
//! per-session handle-keyed Rust callback registries with panic containment across FFI.
//!
//! DATA FLOW:
//! 1. Receives handle-tagged C pointers across the FFI boundary from Go c-shared libunilog.
//! 2. Looks up the exact session closure by handle, releases the registry lock, and invokes it under catch_unwind.
//!
//! KEY PARAMETERS:
//! - CONFIG_CALLBACKS: Per-handle callback registry for live configuration updates.
//! - NOTIF_CALLBACKS: Per-handle callback registry for local notification callbacks.

use libc::{c_char, c_int, size_t, uintptr_t};
use once_cell::sync::Lazy;
use std::collections::HashMap;
use std::ffi::CStr;
use std::panic::{catch_unwind, AssertUnwindSafe};
use std::sync::{Arc, Mutex};

//-----------------------------------------------------------------------------------------------

pub(crate) const UNILOG_OK: c_int = 0;
pub(crate) const UNILOG_ABI_VERSION: c_int = 2;

pub(crate) type CallbackFn = Arc<dyn Fn(String) + Send + Sync + 'static>;

//-----------------------------------------------------------------------------------------------

#[link(name = "unilog")]
#[allow(dead_code)]
extern "C" {
    pub(crate) fn UniLog_GetABIVersion() -> c_int;
    pub(crate) fn UniLog_Init(
        app_name: *const c_char,
        config_profile: *const c_char,
        logger_profile: *const c_char,
        log_level: c_int,
        use_local_notifier: c_int,
        config_handle: uintptr_t,
    ) -> uintptr_t;
    pub(crate) fn UniLog_Close(handle: uintptr_t);
    pub(crate) fn UniLog_FreeString(ptr: *mut c_char);
    pub(crate) fn UniLog_Config_Get(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
    ) -> *mut c_char;
    pub(crate) fn UniLog_Config_GetInto(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
        out_buf: *mut c_char,
        capacity: size_t,
        required: *mut size_t,
    ) -> c_int;
    pub(crate) fn UniLog_Config_Set(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
        value: *const c_char,
    );
    pub(crate) fn UniLog_Config_SetEx(
        handle: uintptr_t,
        section: *const c_char,
        key: *const c_char,
        value: *const c_char,
    ) -> c_int;
    pub(crate) fn UniLog_OnConfigUpdate(
        handle: uintptr_t,
        cb: Option<extern "C" fn(*const c_char)>,
    );
    pub(crate) fn UniLog_OnConfigUpdateEx(
        handle: uintptr_t,
        cb: Option<extern "C" fn(uintptr_t, *const c_char)>,
    ) -> c_int;
    pub(crate) fn UniLog_RegisterNotifCallback(
        handle: uintptr_t,
        cb: Option<extern "C" fn(*const c_char)>,
    );
    pub(crate) fn UniLog_RegisterNotifCallbackEx(
        handle: uintptr_t,
        cb: Option<extern "C" fn(uintptr_t, *const c_char)>,
    ) -> c_int;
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
    pub(crate) fn UniLog_GetLevel(handle: uintptr_t) -> i64;
    pub(crate) fn UniLog_AddMetadata(
        handle: uintptr_t,
        key: *const c_char,
        value: *const c_char,
    );
    pub(crate) fn UniLog_SetMetadata(handle: uintptr_t, json_metadata: *const c_char);
    pub(crate) fn UniLog_Flush(handle: uintptr_t);
    pub(crate) fn UniLog_FlushEx(handle: uintptr_t) -> c_int;

    // DISTCONF COMPATIBILITY LAYER
    pub(crate) fn DistConf_FreeString(ptr: *mut c_char);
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
    ) -> i64;
    pub(crate) fn DistConf_GetFullConfig(handle: uintptr_t) -> *mut c_char;
    pub(crate) fn DistConf_Close(handle: uintptr_t);
}

//-----------------------------------------------------------------------------------------------

/// Per-session callback registries keyed by UniLog handle.
/// Clones Arc under the lock and invokes outside the lock inside catch_unwind.
pub(crate) static CONFIG_CALLBACKS: Lazy<Mutex<HashMap<uintptr_t, CallbackFn>>> =
    Lazy::new(|| Mutex::new(HashMap::new()));
pub(crate) static NOTIF_CALLBACKS: Lazy<Mutex<HashMap<uintptr_t, CallbackFn>>> =
    Lazy::new(|| Mutex::new(HashMap::new()));

//-----------------------------------------------------------------------------------------------

pub(crate) extern "C" fn c_callback_bridge_ex(handle: uintptr_t, json_data: *const c_char) {
    if json_data.is_null() {
        return;
    }
    let cb_opt = if let Ok(guard) = CONFIG_CALLBACKS.lock() {
        guard.get(&handle).cloned()
    } else {
        None
    };
    if let Some(cb) = cb_opt {
        // Safety: json_data is a valid null-terminated UTF-8 C string produced by Go libunilog.
        let s = unsafe { CStr::from_ptr(json_data).to_string_lossy().into_owned() };
        let _ = catch_unwind(AssertUnwindSafe(|| cb(s)));
    }
}

//-----------------------------------------------------------------------------------------------

pub(crate) extern "C" fn c_notif_callback_bridge_ex(handle: uintptr_t, json_data: *const c_char) {
    if json_data.is_null() {
        return;
    }
    let cb_opt = if let Ok(guard) = NOTIF_CALLBACKS.lock() {
        guard.get(&handle).cloned()
    } else {
        None
    };
    if let Some(cb) = cb_opt {
        // Safety: json_data is a valid null-terminated UTF-8 C string produced by Go libunilog.
        let s = unsafe { CStr::from_ptr(json_data).to_string_lossy().into_owned() };
        let _ = catch_unwind(AssertUnwindSafe(|| cb(s)));
    }
}
