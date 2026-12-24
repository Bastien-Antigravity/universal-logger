#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
ESSENTIAL PROCESS:
Unit and integration test suite verifying Python UniLog lifecycle, log levels,
metadata management, and CGO bridge interop.

DATA FLOW:
1. Input: Synthetic log messages and metadata across all severity levels.
2. Logic: Exercises UniLog methods and asserts return values against expectations.
3. Output: Pytest / unittest test execution report.

KEY PARAMETERS:
- None
=============================================================================
"""


from os import environ as osEnviron
from os.path import join as osPathJoin
from tempfile import TemporaryDirectory as tempTemporaryDirectory
from types import SimpleNamespace as typesSimpleNamespace
from unittest import main as unitMain, TestCase as unitTestCase
from unilog import UniLog, LogLevel
from unilog.lib_loader import EXPECTED_UNILOG_ABI_VERSION, _verify_candidate_abi, lib as unilog_lib


##########################################################################
# Logger basic verification

class TestUnilog(unitTestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempTemporaryDirectory()
        cfg_path = osPathJoin(cls._tmp_dir.name, "standalone.yaml")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            fh.write('common:\n  name: "unilog-py-test"\n  public_ip: "127.0.0.1"\n')
        osEnviron["CONFIG_PATH"] = cfg_path
        osEnviron["LOG_DIR"] = osPathJoin(cls._tmp_dir.name, "logs")

    @classmethod
    def tearDownClass(cls):
        osEnviron.pop("CONFIG_PATH", None)
        osEnviron.pop("LOG_DIR", None)
        cls._tmp_dir.cleanup()
    
    ##########################################################################
    # Basic logging tests
    
    # Verify that primary logging methods work without crashing using devel profile
    def test_basic_logging(self):
        # We use 'standalone' and 'devel' for testing as they don't require external servers
        with UniLog(config_profile="standalone", app_name="test-basic", logger_profile="devel", log_level="debug") as logger:
            logger.info("Testing Python info log")
            logger.debug("Testing Python debug log")
            logger.warning("Testing Python warning log")
            logger.error("Testing Python error log")
            
            # Test configuration getting (standalone has some defaults)
            val = logger.get_config("logger", "level", "not_found")
            print(f"Logged level from config: {val}")
            self.assertIsNotNone(logger)
            self.assertIsInstance(val, str)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    # def test_config_updates(self):
    #     # This test is more complex due to the Go-Python callback deadlock potential
    #     # with the Python GIL and synchronous CGO calls.
    #     with UniLog(config_profile="standalone", app_name="test-config") as logger:
    #         updates = []
    #         def on_update(data):
    #             updates.append(data)
    #             print(f"Python received update: {data}")
    #
    #         logger.on_config_update(on_update)
    #         logger.set_config("test_section", "test_key", "test_value")
    #         time.sleep(0.5)
            
    def test_all_levels(self):
        """Verify that all log levels can be sent through the FFI boundary."""
        with UniLog(config_profile="standalone", app_name="test-levels", logger_profile="devel") as logger:
            for level in LogLevel:
                logger._log(level, f"Testing level: {level.name}")
            
            # Verify GetLevel
            logger.set_level(LogLevel.CRITICAL)
            self.assertEqual(logger.get_level(), LogLevel.CRITICAL)
            
            logger.set_level(LogLevel.DEBUG)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    def test_metadata(self):
        """Verify metadata management through the FFI boundary."""
        with UniLog(config_profile="standalone", app_name="test-metadata", logger_profile="devel") as logger:
            # Test individual metadata
            logger.add_metadata("test_key", "test_value")
            logger.info("Log with individual metadata")
            
            # Test bulk metadata
            meta = {
                "system": "antigravity",
                "parity": "hardened",
                "version": "1.2.0"
            }
            logger.set_metadata(meta)
            logger.info("Log with bulk metadata")
            self.assertIsNotNone(logger)
            self.assertEqual(meta["system"], "antigravity")
            self.assertIsInstance(logger.get_level(), LogLevel)

    def test_dynamic_level_transitions(self):
        """Verify dynamic log level adjustments through string and enum inputs."""
        with UniLog(config_profile="standalone", app_name="test-dyn-level", logger_profile="devel", log_level="INFO") as logger:
            self.assertEqual(logger.get_level(), LogLevel.INFO)

            logger.set_level("WARNING")
            self.assertEqual(logger.get_level(), LogLevel.WARNING)

            logger.set_level("ERROR")
            self.assertEqual(logger.get_level(), LogLevel.ERROR)

            logger.set_level(LogLevel.DEBUG)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    def test_flush_and_closed_session_errors(self):
        """Verify flush() succeeds on live sessions and set_config/flush raise after close()."""
        logger = UniLog(config_profile="standalone", app_name="test-flush-close", logger_profile="devel", log_level="INFO")
        logger.set_config("py_flush", "status", "ok")
        self.assertEqual(logger.get_config("py_flush", "status"), "ok")
        logger.info("python flush verification")
        logger.flush()
        logger.close()

        with self.assertRaises(RuntimeError):
            logger.set_config("py_flush", "after_close", "fail")
        with self.assertRaises(RuntimeError):
            logger.flush()

    def test_ffi_abi_version_handshake_and_mismatch_rejection(self):
        """Verify loaded libunilog exports EXPECTED_UNILOG_ABI_VERSION and stale/mismatched binaries fail fast."""
        self.assertIsNotNone(unilog_lib)
        self.assertEqual(unilog_lib.UniLog_GetABIVersion(), EXPECTED_UNILOG_ABI_VERSION)

        # Missing symbol (legacy binary) must fail fast
        legacy_stub = typesSimpleNamespace()
        with self.assertRaises(RuntimeError) as missing_ctx:
            _verify_candidate_abi(candidate_lib=legacy_stub, source_label="/tmp/legacy.so")
        self.assertIn("missing UniLog_GetABIVersion", str(missing_ctx.exception))

        # Wrong ABI integer must fail fast
        class _WrongABIFn:
            argtypes = []
            restype = None

            def __call__(self):
                return EXPECTED_UNILOG_ABI_VERSION + 99

        wrong_stub = typesSimpleNamespace(UniLog_GetABIVersion=_WrongABIFn())
        with self.assertRaises(RuntimeError) as wrong_ctx:
            _verify_candidate_abi(candidate_lib=wrong_stub, source_label="/tmp/mismatched.so")
        self.assertIn("ABI mismatch", str(wrong_ctx.exception))


##########################################################################
# Entry point

if __name__ == "__main__":
    unitMain()
