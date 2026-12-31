// =============================================================================
// ESSENTIAL PROCESS:
// Header-only C++17 facade for the universal-logger library, providing RAII
// lifecycle management, move semantics, zero-CGO atomic level gating via
// UniLog_GetLevelPtr, zero-allocation log_raw() macros with compile-time
// stringified __LINE__, caller-owned config reads, library-owned deallocation,
// and explicit flush/write status.
// Boundary Failure Policy: Fail-Fast throwing std::invalid_argument on empty
// app_name and std::runtime_error on ABI mismatch or null CGO handle; clear
// level_ptr_ before UniLog_Close on destruction or move-assignment.
//
// DATA FLOW:
// 1. Input: C++ string or const char* log messages, severity levels, and config updates.
// 2. Logic: Evaluates live atomic threshold via level_ptr_ (~1ns), wraps libunilog C ABI v2,
//    and captures __FILE__ and stringified __LINE__ without temporary allocations.
// 3. Output: Dispatches logs, flushes, and configuration queries to the shared Go core.
//
// KEY PARAMETERS:
// - app_name: Non-empty identifier for the calling C++ service or client.
// - config_profile: Configuration strategy profile ('standalone', 'service').
// - logger_profile: Log sink configuration profile ('devel', 'standard', 'async', etc.).
// =============================================================================

#ifndef UNIVERSAL_LOGGER_HPP
#define UNIVERSAL_LOGGER_HPP

#include <atomic>
#include <stdexcept>
#include <string>
#include <vector>

#if defined(__has_include)
#  if __has_include("../../libunilog/libunilog.h")
#    include "../../libunilog/libunilog.h"
#  else
#    include "libunilog.h"
#  endif
#else
#  include "../../libunilog/libunilog.h"
#endif

// -----------------------------------------------------------------------------

namespace unilog_detail {

inline const char* cstr(const char* s) noexcept {
    return s != nullptr ? s : "";
}

inline const char* cstr(const std::string& s) noexcept {
    return s.c_str();
}

} // namespace unilog_detail

// -----------------------------------------------------------------------------

/**
 * @class UniLog
 * @brief C++17 RAII Wrapper for the Universal Logger (Go) shared library.
 */
class UniLog {
public:
    enum Level {
        NOTSET = 0,
        DEBUG = 1,
        STREAM = 2,
        INFO = 3,
        LOGON = 4,
        LOGOUT = 5,
        TRADE = 6,
        SCHEDULE = 7,
        REPORT = 8,
        WARNING = 9,
        ERROR = 10,
        CRITICAL = 11
    };

    /**
     * @brief Initialize a new logger session (app_name must be non-empty).
     */
    explicit UniLog(const std::string& app_name,
                    const std::string& config_profile = "standalone",
                    const std::string& logger_profile = "standard",
                    int log_level = INFO,
                    bool use_local_notifier = false,
                    uintptr_t config_handle = 0)
        : handle_(0), level_ptr_(nullptr) {
        if (app_name.empty() || app_name.find_first_not_of(" \t\r\n") == std::string::npos) {
            throw std::invalid_argument("UniLog app_name must not be empty.");
        }

        const int abi = UniLog_GetABIVersion();
        if (abi != UNILOG_ABI_VERSION) {
            throw std::runtime_error(
                "UniversalLogger ABI mismatch: expected ABI v" +
                std::to_string(UNILOG_ABI_VERSION) + ", loaded libunilog ABI v" +
                std::to_string(abi)
            );
        }

        handle_ = UniLog_Init(
            const_cast<char*>(app_name.c_str()),
            const_cast<char*>(config_profile.c_str()),
            const_cast<char*>(logger_profile.c_str()),
            log_level,
            use_local_notifier ? 1 : 0,
            config_handle
        );

        if (handle_ == 0) {
            throw std::runtime_error("Failed to initialize Universal Logger Go backend.");
        }
        level_ptr_ = UniLog_GetLevelPtr(handle_);
    }

    /**
     * @brief Cleanup the logger session, clearing level_ptr_ before UniLog_Close frees it.
     */
    ~UniLog() {
        level_ptr_ = nullptr;
        if (handle_ != 0) {
            UniLog_Close(handle_);
            handle_ = 0;
        }
    }

    // Disable copying to prevent double-close of the handle
    UniLog(const UniLog&) = delete;
    UniLog& operator=(const UniLog&) = delete;

    // Enable move semantics for ownership transfer
    UniLog(UniLog&& other) noexcept
        : handle_(other.handle_), level_ptr_(other.level_ptr_) {
        other.handle_ = 0;
        other.level_ptr_ = nullptr;
    }

    UniLog& operator=(UniLog&& other) noexcept {
        if (this != &other) {
            level_ptr_ = nullptr;
            if (handle_ != 0) {
                UniLog_Close(handle_);
            }
            handle_ = other.handle_;
            level_ptr_ = other.level_ptr_;
            other.handle_ = 0;
            other.level_ptr_ = nullptr;
        }
        return *this;
    }

    GoUintptr handle() const noexcept {
        return handle_;
    }

    // -------------------------------------------------------------------------
    // Zero-CGO Atomic Level Gate & Logging Methods
    // -------------------------------------------------------------------------

    bool should_log(int level) const noexcept {
        if (handle_ == 0) {
            return false;
        }
        if (level_ptr_ == nullptr) {
            return true;
        }
#if defined(__GNUC__) || defined(__clang__)
        const int min_level = __atomic_load_n(level_ptr_, __ATOMIC_RELAXED);
#else
        const int min_level = *reinterpret_cast<const volatile int*>(level_ptr_);
#endif
        return level >= min_level;
    }

    void log_raw(int level,
                 const char* msg,
                 const char* file = "unknown",
                 const char* line = "0",
                 const char* func = "unknown",
                 const char* module = "cpp") {
        if (!should_log(level) || msg == nullptr) {
            return;
        }
        UniLog_LogWithMetadata(
            handle_, level,
            const_cast<char*>(msg),
            const_cast<char*>(file != nullptr ? file : "unknown"),
            const_cast<char*>(line != nullptr ? line : "0"),
            const_cast<char*>(func != nullptr ? func : "unknown"),
            const_cast<char*>(module != nullptr ? module : "cpp")
        );
    }

    void log(int level, const std::string& msg,
             const std::string& file = "unknown",
             const std::string& line = "0",
             const std::string& func = "unknown",
             const std::string& module = "cpp") {
        if (!should_log(level)) {
            return;
        }
        log_raw(level, msg.c_str(), file.c_str(), line.c_str(), func.c_str(), module.c_str());
    }

    void log_with_metadata(int level, const std::string& msg,
                           const std::string& file = "unknown",
                           const std::string& line = "0",
                           const std::string& func = "unknown",
                           const std::string& module = "cpp") {
        log(level, msg, file, line, func, module);
    }

    void debug(const std::string& msg) { log(DEBUG, msg); }
    void stream(const std::string& msg) { log(STREAM, msg); }
    void info(const std::string& msg) { log(INFO, msg); }
    void logon(const std::string& msg) { log(LOGON, msg); }
    void logout(const std::string& msg) { log(LOGOUT, msg); }
    void trade(const std::string& msg) { log(TRADE, msg); }
    void schedule(const std::string& msg) { log(SCHEDULE, msg); }
    void report(const std::string& msg) { log(REPORT, msg); }
    void warning(const std::string& msg) { log(WARNING, msg); }
    void error(const std::string& msg) { log(ERROR, msg); }
    void critical(const std::string& msg) { log(CRITICAL, msg); }

    bool flush() {
        return UniLog_FlushEx(handle_) == UNILOG_OK;
    }

    // -------------------------------------------------------------------------
    // Configuration & Callback Methods
    // -------------------------------------------------------------------------

    bool try_get_config(const std::string& section, const std::string& key, std::string& out_value) {
        std::vector<char> buf(64, '\0');
        size_t required = 0;
        int rc = UniLog_Config_GetInto(
            handle_,
            const_cast<char*>(section.c_str()),
            const_cast<char*>(key.c_str()),
            buf.data(),
            buf.size(),
            &required
        );
        if (rc == UNILOG_ERR_BUFFER_TOO_SMALL && required > 0) {
            buf.resize(required, '\0');
            rc = UniLog_Config_GetInto(
                handle_,
                const_cast<char*>(section.c_str()),
                const_cast<char*>(key.c_str()),
                buf.data(),
                buf.size(),
                &required
            );
        }
        if (rc != UNILOG_OK) {
            return false;
        }
        out_value.assign(buf.data());
        return true;
    }

    std::string get_config(const std::string& section, const std::string& key, const std::string& default_val = "") {
        char* val = UniLog_Config_Get(handle_, const_cast<char*>(section.c_str()), const_cast<char*>(key.c_str()));
        if (!val) {
            return default_val;
        }
        std::string result(val);
        UniLog_FreeString(val);
        return result;
    }

    bool set_config(const std::string& section, const std::string& key, const std::string& value) {
        return UniLog_Config_SetEx(
            handle_,
            const_cast<char*>(section.c_str()),
            const_cast<char*>(key.c_str()),
            const_cast<char*>(value.c_str())
        ) == UNILOG_OK;
    }

    void set_level(int level) {
        UniLog_SetLevel(handle_, level);
    }

    Level get_level() {
        return static_cast<Level>(UniLog_GetLevel(handle_));
    }

    void add_metadata(const std::string& key, const std::string& value) {
        UniLog_AddMetadata(handle_, const_cast<char*>(key.c_str()), const_cast<char*>(value.c_str()));
    }

    void set_metadata(const std::string& json_metadata) {
        UniLog_SetMetadata(handle_, const_cast<char*>(json_metadata.c_str()));
    }

    void on_config_update(config_update_cb cb) {
        UniLog_OnConfigUpdate(handle_, cb);
    }

    bool on_config_update(UniLogConfigCallbackEx cb) {
        return UniLog_OnConfigUpdateEx(handle_, cb) == UNILOG_OK;
    }

    void set_notification_callback(UniLogNotifCallback cb) {
        UniLog_RegisterNotifCallback(handle_, cb);
    }

    bool set_notification_callback(UniLogNotifCallbackEx cb) {
        return UniLog_RegisterNotifCallbackEx(handle_, cb) == UNILOG_OK;
    }

private:
    GoUintptr handle_;
    const int* level_ptr_;
};

// -----------------------------------------------------------------------------
// ZERO-ALLOC LOGGING MACROS (Compile-Time __LINE__ Stringification + should_log)
// -----------------------------------------------------------------------------

#define UNILOG_DETAIL_STR2(x) #x
#define UNILOG_DETAIL_STR(x) UNILOG_DETAIL_STR2(x)

#define UNILOG_EMIT_MACRO(logger, lvl, msg) \
    do { \
        if ((logger).should_log(lvl)) { \
            (logger).log_raw((lvl), ::unilog_detail::cstr(msg), __FILE__, UNILOG_DETAIL_STR(__LINE__), __FUNCTION__, "cpp-module"); \
        } \
    } while (0)

#define UNILOG_INFO(logger, msg)     UNILOG_EMIT_MACRO(logger, UniLog::INFO, (msg))
#define UNILOG_DEBUG(logger, msg)    UNILOG_EMIT_MACRO(logger, UniLog::DEBUG, (msg))
#define UNILOG_STREAM(logger, msg)   UNILOG_EMIT_MACRO(logger, UniLog::STREAM, (msg))
#define UNILOG_LOGON(logger, msg)    UNILOG_EMIT_MACRO(logger, UniLog::LOGON, (msg))
#define UNILOG_LOGOUT(logger, msg)   UNILOG_EMIT_MACRO(logger, UniLog::LOGOUT, (msg))
#define UNILOG_TRADE(logger, msg)    UNILOG_EMIT_MACRO(logger, UniLog::TRADE, (msg))
#define UNILOG_SCHEDULE(logger, msg) UNILOG_EMIT_MACRO(logger, UniLog::SCHEDULE, (msg))
#define UNILOG_REPORT(logger, msg)   UNILOG_EMIT_MACRO(logger, UniLog::REPORT, (msg))
#define UNILOG_WARNING(logger, msg)  UNILOG_EMIT_MACRO(logger, UniLog::WARNING, (msg))
#define UNILOG_ERROR(logger, msg)    UNILOG_EMIT_MACRO(logger, UniLog::ERROR, (msg))
#define UNILOG_CRITICAL(logger, msg) UNILOG_EMIT_MACRO(logger, UniLog::CRITICAL, (msg))

#endif // UNIVERSAL_LOGGER_HPP
