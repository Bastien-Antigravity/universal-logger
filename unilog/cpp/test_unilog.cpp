// =============================================================================
// ESSENTIAL PROCESS:
// Unit test runner verifying C++17 UniLog instantiation, fail-fast empty
// app_name rejection, move semantics, zero-CGO live level_ptr gating,
// caller-owned config roundtrips, explicit error/flush status, handle-aware
// callbacks, metadata, zero-alloc macros, and embedded DistConf C ABI v1.
//
// DATA FLOW:
// 1. Input: Programmatic test cases exercising UniLog and DistConf_* C ABI exports.
// 2. Logic: Executes methods and asserts expected states via assert().
// 3. Output: Pass/fail exit code and console execution diagnostics.
//
// KEY PARAMETERS:
// - None
// =============================================================================

#include "UniversalLogger.hpp"
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <stdexcept>
#include <string>
#include <thread>
#include <unistd.h>

static std::atomic<uintptr_t> g_last_cb_handle(0);
static std::atomic<bool> g_cb_received(false);

static void on_config_update_ex_cb(uintptr_t handle, const char* json_data) {
    if (json_data != nullptr && std::string(json_data).find("cpp_cb_val") != std::string::npos) {
        g_last_cb_handle.store(handle);
        g_cb_received.store(true);
    }
}

int main() {
    std::cout << ">>> Running C++17 Unit Tests..." << std::endl;

    std::string cfg_path = "/tmp/unilog_cpp_test_standalone_" + std::to_string(getpid()) + ".yaml";
    {
        std::ofstream cfg_file(cfg_path);
        cfg_file << "common:\n  name: \"cpp-test-suite\"\n  public_ip: \"127.0.0.1\"\n";
    }
    setenv("CONFIG_PATH", cfg_path.c_str(), 1);
    setenv("LOG_DIR", "/tmp/unilog_cpp_test_logs", 1);

    try {
        // 0. Test Fail-Fast on Empty app_name
        bool threw_empty = false;
        try {
            UniLog bad_logger("", "standalone", "devel", UniLog::INFO, false, 0);
        } catch (const std::invalid_argument&) {
            threw_empty = true;
        }
        assert(threw_empty == true);
        std::cout << "  - Fail-fast empty app_name check passed" << std::endl;

        // 1. Test Instantiation & Move Semantics
        UniLog initial_logger("cpp-test-suite", "standalone", "devel", UniLog::DEBUG, false, 0);
        UniLog logger(std::move(initial_logger));
        assert(logger.handle() != 0);
        std::cout << "  - Instantiation & move semantics passed" << std::endl;

        // 2. Test Get/Set Log Level & Zero-CGO Atomic level_ptr Live Sync
        assert(logger.get_level() == UniLog::DEBUG);
        assert(logger.should_log(UniLog::DEBUG) == true);
        logger.set_level(UniLog::WARNING);
        assert(logger.get_level() == UniLog::WARNING);
        assert(logger.should_log(UniLog::INFO) == false);
        assert(logger.should_log(UniLog::WARNING) == true);

        assert(logger.set_config("logger", "level", "ERROR") == true);
        assert(logger.should_log(UniLog::WARNING) == false);
        assert(logger.should_log(UniLog::ERROR) == true);
        logger.set_level(UniLog::DEBUG);
        assert(logger.should_log(UniLog::DEBUG) == true);
        std::cout << "  - Level Get/Set & live atomic level_ptr sync passed" << std::endl;

        // 3. Test Config Get/Set, try_get_config (small & >64B resize), and UniLog_FreeString
        assert(logger.set_config("test_section", "test_key", "value_123") == true);
        std::string val = logger.get_config("test_section", "test_key", "default");
        assert(val == "value_123");

        std::string large_val(120, 'Z');
        assert(logger.set_config("test_section", "large_key", large_val) == true);
        std::string out_large;
        assert(logger.try_get_config("test_section", "large_key", out_large) == true);
        assert(out_large == large_val);

        std::string missing_out;
        assert(logger.try_get_config("test_section", "non_existent_key", missing_out) == false);
        std::string missing = logger.get_config("test_section", "non_existent_key", "default_val");
        assert(missing == "default_val");
        std::cout << "  - Config Get/Set & try_get_config resize passed" << std::endl;

        // 4. Test Handle-Aware Config Callback
        g_cb_received.store(false);
        g_last_cb_handle.store(0);
        assert(logger.on_config_update(on_config_update_ex_cb) == true);
        assert(logger.set_config("cb_section", "cb_key", "cpp_cb_val") == true);
        for (int i = 0; i < 100 && !g_cb_received.load(); ++i) {
            std::this_thread::sleep_for(std::chrono::milliseconds(20));
        }
        assert(g_cb_received.load() == true);
        assert(g_last_cb_handle.load() == static_cast<uintptr_t>(logger.handle()));
        std::cout << "  - Handle-aware config callback passed" << std::endl;

        // 5. Test Metadata Manipulation
        logger.add_metadata("test_meta_key", "meta_val");
        logger.set_metadata("{\"test_env\":\"ci\"}");
        std::cout << "  - Metadata management passed" << std::endl;

        // 6. Test Direct Caller Metadata
        logger.log_with_metadata(UniLog::INFO, "Explicit caller from C++ test", "test_unilog.cpp", "42", "main", "cpp_tests");
        std::cout << "  - Direct log_with_metadata passed" << std::endl;

        // 7. Test Zero-Alloc Macros (both const char* and std::string) & Explicit Flush
        std::string dynamic_msg = "C++ std::string message from automated test";
        UNILOG_INFO(logger, "C++ Info literal from automated test");
        UNILOG_INFO(logger, dynamic_msg);
        UNILOG_DEBUG(logger, "C++ Debug message from automated test");
        UNILOG_STREAM(logger, "C++ Stream message from automated test");
        UNILOG_LOGON(logger, "C++ Logon message from automated test");
        UNILOG_LOGOUT(logger, "C++ Logout message from automated test");
        UNILOG_TRADE(logger, "C++ Trade message from automated test");
        UNILOG_SCHEDULE(logger, "C++ Schedule message from automated test");
        UNILOG_REPORT(logger, "C++ Report message from automated test");
        UNILOG_WARNING(logger, "C++ Warning message from automated test");
        UNILOG_ERROR(logger, "C++ Error message from automated test");
        UNILOG_CRITICAL(logger, "C++ Critical message from automated test");
        assert(logger.flush() == true);
        std::cout << "  - Zero-alloc logging macros & flush passed" << std::endl;

        // 8. Test Embedded DistConf C ABI v1 Handshake
        assert(DistConf_GetABIVersion() == DISTCONF_ABI_VERSION);
        GoUintptr dc_h = DistConf_New(const_cast<char*>("standalone"));
        assert(dc_h != 0);
        assert(DistConf_IsValid(dc_h) == 1);
        DistConf_Close(dc_h);
        assert(DistConf_IsValid(dc_h) == 0);
        std::cout << "  - Embedded DistConf C ABI v1 parity passed" << std::endl;

        std::cout << ">>> ALL C++ UNIT TESTS PASSED SUCCESSFULLY!" << std::endl;
    } catch (const std::exception& e) {
        std::remove(cfg_path.c_str());
        std::cerr << ">>> C++ UNIT TEST FAILED: " << e.what() << std::endl;
        return 1;
    }

    std::remove(cfg_path.c_str());
    return 0;
}
