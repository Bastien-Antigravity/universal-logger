/*
=============================================================================
ESSENTIAL PROCESS:
Thread-local and mutex-guarded fallback fixed-buffer error storage for the
embedded distributed-config C ABI v1 bridge compiled into libunilog.
Boundary Failure Policy: Truncates oversized messages safely via snprintf into
fixed 512-byte buffers (zero strdup leaks, zero allocation failures).

DATA FLOW:
1. Input: Integer DISTCONF_* error code and null-terminated message from CGO exports.
2. Logic: Writes error state into C11 _Thread_local and mutex-protected global fallback storage.
3. Output: Safe const char* descriptions and int error codes across Go scheduler OS-thread migrations.

KEY PARAMETERS:
- code: Standardized DISTCONF_* integer error code.
- err: Null-terminated error description string (or NULL to clear).
=============================================================================
*/

#include <pthread.h>
#include <stdio.h>

#define UNILOG_DISTCONF_ERR_BUF_SIZE 512

static _Thread_local char last_error_buf[UNILOG_DISTCONF_ERR_BUF_SIZE] = {0};
static _Thread_local int last_error_code = 0;

static pthread_mutex_t global_err_mu = PTHREAD_MUTEX_INITIALIZER;
static char global_last_error_buf[UNILOG_DISTCONF_ERR_BUF_SIZE] = {0};
static int global_last_error_code = 0;

// -----------------------------------------------------------------------------

void unilog_distconf_set_last_error(int code, const char* err) {
    last_error_code = code;
    if (err == NULL || err[0] == '\0') {
        last_error_buf[0] = '\0';
    } else {
        snprintf(last_error_buf, sizeof(last_error_buf), "%s", err);
    }

    pthread_mutex_lock(&global_err_mu);
    global_last_error_code = code;
    if (err == NULL || err[0] == '\0') {
        global_last_error_buf[0] = '\0';
    } else {
        snprintf(global_last_error_buf, sizeof(global_last_error_buf), "%s", err);
    }
    pthread_mutex_unlock(&global_err_mu);
}

// -----------------------------------------------------------------------------

const char* unilog_distconf_get_last_error(void) {
    if (last_error_code != 0 && last_error_buf[0] != '\0') {
        return last_error_buf;
    }
    pthread_mutex_lock(&global_err_mu);
    const char* res = (global_last_error_code != 0 && global_last_error_buf[0] != '\0') ? global_last_error_buf : NULL;
    pthread_mutex_unlock(&global_err_mu);
    return res;
}

// -----------------------------------------------------------------------------

int unilog_distconf_get_last_error_code(void) {
    if (last_error_code != 0) {
        return last_error_code;
    }
    pthread_mutex_lock(&global_err_mu);
    int code = global_last_error_code;
    pthread_mutex_unlock(&global_err_mu);
    return code;
}
