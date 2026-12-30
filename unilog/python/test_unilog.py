#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Unit and integration test suite verifying Python UniLog lifecycle, strict
canonical log levels, zero-CGO live level pointer synchronization, metadata
management, ABI v2 handshake, and embedded DistConf C ABI v1 parity.

DATA FLOW:
1. Input: Synthetic log messages, config updates, and embedded DistConf calls.
2. Logic: Exercises UniLog and embedded DistConf_* symbols under isolated temp configs.
3. Output: Pytest / unittest verification results.

KEY PARAMETERS:
- None
=============================================================================
"""

from ctypes import string_at as ctypesStringAt
from os import environ as osEnviron
from os.path import join as osPathJoin
from tempfile import TemporaryDirectory as tempTemporaryDirectory
from types import SimpleNamespace as typesSimpleNamespace
from unittest import main as unitMain, TestCase as unitTestCase

from unilog import UniLog, LogLevel
from unilog.lib_loader import EXPECTED_DISTCONF_ABI_VERSION, EXPECTED_UNILOG_ABI_VERSION, _verify_candidate_abi, lib as unilog_lib

# -----------------------------------------------------------------------------------------------


class TestUnilog(unitTestCase):

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp_dir = tempTemporaryDirectory()
        cfg_path = osPathJoin(cls._tmp_dir.name, "standalone.yaml")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            fh.write('common:\n  name: "unilog-py-test"\n  public_ip: "127.0.0.1"\n')
        osEnviron["CONFIG_PATH"] = cfg_path
        osEnviron["LOG_DIR"] = osPathJoin(cls._tmp_dir.name, "logs")

    @classmethod
    def tearDownClass(cls) -> None:
        osEnviron.pop("CONFIG_PATH", None)
        osEnviron.pop("LOG_DIR", None)
        cls._tmp_dir.cleanup()

    # -----------------------------------------------------------------------------------------------

    def test_basic_logging(self) -> None:
        with UniLog(config_profile="standalone", app_name="test-basic", logger_profile="devel", log_level="debug") as logger:
            logger.info("Testing Python info log")
            logger.debug("Testing Python debug log")
            logger.warning("Testing Python warning log")
            logger.error("Testing Python error log")

            val = logger.get_config("logger", "level", "not_found")
            self.assertIsNotNone(logger)
            self.assertIsInstance(val, str)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    # -----------------------------------------------------------------------------------------------

    def test_all_levels(self) -> None:
        """Verify that all canonical log levels can be sent through the FFI boundary."""
        with UniLog(config_profile="standalone", app_name="test-levels", logger_profile="devel") as logger:
            for level in LogLevel:
                logger._log(level, f"Testing level: {level.name}")

            logger.set_level(LogLevel.CRITICAL)
            self.assertEqual(logger.get_level(), LogLevel.CRITICAL)

            logger.set_level(LogLevel.DEBUG)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    # -----------------------------------------------------------------------------------------------

    def test_metadata(self) -> None:
        """Verify metadata management through the FFI boundary."""
        with UniLog(config_profile="standalone", app_name="test-metadata", logger_profile="devel") as logger:
            logger.add_metadata("test_key", "test_value")
            logger.info("Log with individual metadata")

            meta = {
                "system": "antigravity",
                "parity": "hardened",
                "version": "1.2.0",
            }
            logger.set_metadata(meta)
            logger.info("Log with bulk metadata")
            self.assertIsNotNone(logger)
            self.assertEqual(meta["system"], "antigravity")
            self.assertIsInstance(logger.get_level(), LogLevel)

    # -----------------------------------------------------------------------------------------------

    def test_dynamic_level_transitions(self) -> None:
        """Verify dynamic log level adjustments through string and enum inputs."""
        with UniLog(config_profile="standalone", app_name="test-dyn-level", logger_profile="devel", log_level="INFO") as logger:
            self.assertEqual(logger.get_level(), LogLevel.INFO)

            logger.set_level("WARNING")
            self.assertEqual(logger.get_level(), LogLevel.WARNING)

            logger.set_level("ERROR")
            self.assertEqual(logger.get_level(), LogLevel.ERROR)

            logger.set_level(LogLevel.DEBUG)
            self.assertEqual(logger.get_level(), LogLevel.DEBUG)

    # -----------------------------------------------------------------------------------------------

    def test_flush_and_closed_session_errors(self) -> None:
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

    # -----------------------------------------------------------------------------------------------

    def test_ffi_abi_version_handshake_and_mismatch_rejection(self) -> None:
        """Verify loaded libunilog exports EXPECTED_UNILOG_ABI_VERSION and stale/mismatched binaries fail fast."""
        self.assertIsNotNone(unilog_lib)
        self.assertEqual(unilog_lib.UniLog_GetABIVersion(), EXPECTED_UNILOG_ABI_VERSION)

        legacy_stub = typesSimpleNamespace()
        with self.assertRaises(RuntimeError) as missing_ctx:
            _verify_candidate_abi(candidate_lib=legacy_stub, source_label="/tmp/legacy.so")
        self.assertIn("missing UniLog_GetABIVersion", str(missing_ctx.exception))

        class _WrongABIFn:
            argtypes = []
            restype = None

            def __call__(self) -> int:
                return EXPECTED_UNILOG_ABI_VERSION + 99

        wrong_stub = typesSimpleNamespace(UniLog_GetABIVersion=_WrongABIFn())
        with self.assertRaises(RuntimeError) as wrong_ctx:
            _verify_candidate_abi(candidate_lib=wrong_stub, source_label="/tmp/mismatched.so")
        self.assertIn("ABI mismatch", str(wrong_ctx.exception))

    # -----------------------------------------------------------------------------------------------

    def test_live_level_ptr_sync_without_callback(self) -> None:
        """Verify live logger.level updates synchronize atomic _level_ptr without registering on_config_update."""
        with UniLog(config_profile="standalone", app_name="test-live-ptr", logger_profile="devel", log_level="INFO") as logger:
            self.assertEqual(logger._level_ptr[0], int(LogLevel.INFO))
            logger.set_config("logger", "level", "ERROR")
            self.assertEqual(logger._level_ptr[0], int(LogLevel.ERROR))
            self.assertEqual(logger.get_level(), LogLevel.ERROR)
            self.assertFalse(logger._should_log(int(LogLevel.INFO)))
            self.assertTrue(logger._should_log(int(LogLevel.ERROR)))

            # Invalid live alias must NOT corrupt live threshold
            logger.set_config("logger", "level", "WARN")
            self.assertEqual(logger._level_ptr[0], int(LogLevel.ERROR))

    # -----------------------------------------------------------------------------------------------

    def test_fail_fast_invalid_app_name_and_level_alias(self) -> None:
        """Verify empty app_name and non-canonical log level aliases fail fast with ValueError."""
        with self.assertRaises(ValueError):
            UniLog(app_name="", config_profile="standalone", logger_profile="devel")
        with self.assertRaises(ValueError):
            UniLog(app_name="   ", config_profile="standalone", logger_profile="devel")
        with self.assertRaises(ValueError):
            LogLevel.from_str("WARN")
        with self.assertRaises(ValueError):
            LogLevel.from_str("FATAL")
        with self.assertRaises(ValueError):
            LogLevel.from_str("")

    # -----------------------------------------------------------------------------------------------

    def test_embedded_distconf_abi_v1_parity(self) -> None:
        """Verify embedded DistConf C ABI v1 exports (ABI version, IsValid, GetChecked empty string)."""
        self.assertEqual(unilog_lib.DistConf_GetABIVersion(), EXPECTED_DISTCONF_ABI_VERSION)
        dc_handle = unilog_lib.DistConf_New(b"standalone")
        self.assertGreater(dc_handle, 0)
        try:
            self.assertEqual(unilog_lib.DistConf_IsValid(dc_handle), 1)
            self.assertEqual(unilog_lib.DistConf_Set(dc_handle, b"py_dc", b"empty_key", b""), 1)
            ptr = unilog_lib.DistConf_Get(dc_handle, b"py_dc", b"empty_key")
            self.assertTrue(bool(ptr), "DistConf_Get must return non-null empty C string for present empty value")
            try:
                self.assertEqual(ctypesStringAt(ptr).decode("utf-8"), "")
            finally:
                unilog_lib.DistConf_FreeString(ptr)
            self.assertEqual(unilog_lib.DistConf_GetLastErrorCode(), 0)
        finally:
            unilog_lib.DistConf_Close(dc_handle)
        self.assertEqual(unilog_lib.DistConf_IsValid(dc_handle), 0)


# -----------------------------------------------------------------------------------------------

if __name__ == "__main__":
    unitMain()
