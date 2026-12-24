// =============================================================================
// ESSENTIAL PROCESS:
// Header-only C++ facade for the universal-logger library, providing RAII
// lifecycle management, move semantics, caller-owned config reads, library-owned
// deallocation, explicit flush/write status, and CGO bridge bindings.
//
// DATA FLOW:
// 1. Input: C++ string log messages, severity levels, and configuration updates.
// 2. Logic: Wraps libunilog C ABI via root libunilog.h, captures __FILE__ and __LINE__, and manages handles.
// 3. Output: Dispatches logs, flushes, and configuration queries to the shared Go core.
//
// KEY PARAMETERS:
// - app_name: Name identifier for the calling C++ service or client.
// - config_profile: Configuration strategy profile ('standalone', 'service').
// - logger_profile: Log sink configuration profile ('devel', 'production').
// =============================================================================

#ifndef UNIVERSAL_LOGGER_HPP
#define UNIVERSAL_LOGGER_HPP

#include <iostream>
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

/**
 * @class UniLog
 * @brief C++ RAII Wrapper for the Universal Logger (Go) shared library.
 *
 * Provides an idiomatic C++ interface with automated resource management.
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
     * @brief Initialize a new logger session.
     */
    UniLog(const std::string& app_name = "cpp-app",
           const std::string& config_profile = "standalone",
           const std::string& logger_profile = "standard",
           int log_level = INFO,
           bool use_local_notifier = false,
           uintptr_t config_handle = 0) {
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
    }

    /**
     * @brief Cleanup the logger session.
     */
    ~UniLog() {
        if (handle_ != 0) {
            UniLog_Close(handle_);
            handle_ = 0;
        }
    }

    // Disable copying to prevent double-close of the handle
    UniLog(const UniLog&) = delete;
    UniLog& operator=(const UniLog&) = delete;

    // Enable move semantics for ownership transfer
    UniLog(UniLog&& other) noexcept : handle_(other.handle_) {
        other.handle_ = 0;
    }

    UniLog& operator=(UniLog&& other) noexcept {
        if (this != &other) {
            if (handle_ != 0) {
                UniLog_Close(handle_);
            }
            handle_ = other.handle_;
            other.handle_ = 0;
        }
        return *this;
    }

    GoUintptr handle() const {
        return handle_;
    }

    // -------------------------------------------------------------------------
    // Logging & Flush Methods
    // -------------------------------------------------------------------------

    void log(int level, const std::string& msg,
             const std::string& file = "unknown",
             const std::string& line = "0",
             const std::string& func = "unknown",
             const std::string& module = "cpp") {
        UniLog_LogWithMetadata(
            handle_, level,
            const_cast<char*>(msg.c_str()),
            const_cast<char*>(file.c_str()),
            const_cast<char*>(line.c_str()),
            const_cast<char*>(func.c_str()),
            const_cast<char*>(module.c_str())
        );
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

    /**
     * @brief Flush buffered log entries without closing the logger session.
     * @return true when UniLog_FlushEx returns UNILOG_OK.
     */
    bool flush() {
        return UniLog_FlushEx(handle_) == UNILOG_OK;
    }

    // -------------------------------------------------------------------------
    // Configuration & Callback Methods
    // -------------------------------------------------------------------------

    /**
     * @brief Read a configuration value into a caller-owned buffer via UniLog_Config_GetInto.
     * @return true if found and copied into out_value, false otherwise.
     */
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

    /**
     * @brief Get a configuration value, freeing returned storage via UniLog_FreeString.
     */
    std::string get_config(const std::string& section, const std::string& key, const std::string& default_val = "") {
        char* val = UniLog_Config_Get(handle_, const_cast<char*>(section.c_str()), const_cast<char*>(key.c_str()));
        if (!val) {
            return default_val;
        }
        std::string result(val);
        UniLog_FreeString(val);
        return result;
    }

    /**
     * @brief Update a configuration value in memory.
     * @return true when UniLog_Config_SetEx returns UNILOG_OK.
     */
    bool set_config(const std::string& section, const std::string& key, const std::string& value) {
        return UniLog_Config_SetEx(
            handle_,
            const_cast<char*>(section.c_str()),
            const_cast<char*>(key.c_str()),
            const_cast<char*>(value.c_str())
        ) == UNILOG_OK;
    }

    /**
     * @brief Dynamically update log level.
     */
    void set_level(int level) {
        UniLog_SetLevel(handle_, level);
    }

    /**
     * @brief Get the current log level from the Go core.
     */
    Level get_level() {
        return static_cast<Level>(UniLog_GetLevel(handle_));
    }

    /**
     * @brief Add a single metadata field to all future logs.
     */
    void add_metadata(const std::string& key, const std::string& value) {
        UniLog_AddMetadata(handle_, const_cast<char*>(key.c_str()), const_cast<char*>(value.c_str()));
    }

    /**
     * @brief Set all metadata using a JSON string.
     */
    void set_metadata(const std::string& json_metadata) {
        UniLog_SetMetadata(handle_, const_cast<char*>(json_metadata.c_str()));
    }

    /**
     * @brief Set a legacy single-argument callback for live config updates.
     */
    void on_config_update(config_update_cb cb) {
        UniLog_OnConfigUpdate(handle_, cb);
    }

    /**
     * @brief Set a handle-aware callback for live config updates.
     */
    bool on_config_update(UniLogConfigCallbackEx cb) {
        return UniLog_OnConfigUpdateEx(handle_, cb) == UNILOG_OK;
    }

    /**
     * @brief Set a legacy single-argument callback for notifications.
     */
    void set_notification_callback(UniLogNotifCallback cb) {
        UniLog_RegisterNotifCallback(handle_, cb);
    }

    /**
     * @brief Set a handle-aware callback for notifications.
     */
    bool set_notification_callback(UniLogNotifCallbackEx cb) {
        return UniLog_RegisterNotifCallbackEx(handle_, cb) == UNILOG_OK;
    }

private:
    GoUintptr handle_;
};

// -----------------------------------------------------------------------------
// LOGGING MACROS (for automatic metadata capture)
// -----------------------------------------------------------------------------

#define UNILOG_INFO(logger, msg) \
    (logger).log(UniLog::INFO, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_DEBUG(logger, msg) \
    (logger).log(UniLog::DEBUG, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_STREAM(logger, msg) \
    (logger).log(UniLog::STREAM, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_LOGON(logger, msg) \
    (logger).log(UniLog::LOGON, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_LOGOUT(logger, msg) \
    (logger).log(UniLog::LOGOUT, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_TRADE(logger, msg) \
    (logger).log(UniLog::TRADE, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_SCHEDULE(logger, msg) \
    (logger).log(UniLog::SCHEDULE, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_REPORT(logger, msg) \
    (logger).log(UniLog::REPORT, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_WARNING(logger, msg) \
    (logger).log(UniLog::WARNING, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_ERROR(logger, msg) \
    (logger).log(UniLog::ERROR, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#define UNILOG_CRITICAL(logger, msg) \
    (logger).log(UniLog::CRITICAL, (msg), __FILE__, std::to_string(__LINE__), __FUNCTION__, "cpp-module")

#endif // UNIVERSAL_LOGGER_HPP
