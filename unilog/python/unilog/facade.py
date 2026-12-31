#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Primary Python facade for the universal-logger library, providing synchronous
and asynchronous logging methods, zero-CGO atomic level gating via UniLog_GetLevelPtr,
cached caller-bytes encoding, explicit error-checked config/flush calls, and
deterministic CGO teardown.
Boundary Failure Policy: Fail-Fast raising ValueError on empty app_name or
invalid canonical level, and RuntimeError on missing libunilog, null handle,
or closed-session config/flush calls.

DATA FLOW:
1. Input: Application log messages, canonical log levels, metadata, and config keys.
2. Logic: Reads live atomic Go threshold directly via _level_ptr[0] (~1ns), resolves
   pre-encoded caller bytes from bounded _CALLER_BYTES_CACHE, and calls libunilog.
3. Output: Dispatches logs, config updates, and local alerts across the C ABI v2 boundary.

KEY PARAMETERS:
- app_name: Non-empty identifier of the calling microservice or application.
- config_profile: Configuration strategy ('standalone' or 'service').
- logger_profile: Logging sink configuration profile ('devel', 'standard', 'async', etc.).
=============================================================================
"""

from asyncio import get_running_loop as asyncioGetRunningLoop
from ctypes import c_int as ctypesCInt, string_at as ctypesStringAt
from json import dumps as jsonDumps, loads as jsonLoads
from os.path import basename as osPathBasename
from sys import _getframe as sysGetFrame, stderr as sysStderr
from typing import Any as typeAny, Callable as typeCallable, Dict as typeDict, List as typeList, Optional as typeOptional, Tuple as typeTuple, Union as typeUnion
from weakref import WeakSet as weakrefWeakSet

from .models import LogLevel
from .listeners import ConfigUpdateListener
from .lib_loader import lib, CALLBACK_TYPE

# -----------------------------------------------------------------------------------------------

_SMALL_LINE_BYTES: typeTuple[bytes, ...] = tuple(str(i).encode("utf-8") for i in range(8192))
_CALLER_BYTES_CACHE: typeDict[typeTuple[object, str], typeTuple[bytes, bytes, bytes]] = {}
_CALLER_BYTES_CACHE_MAX = 512
_UNKNOWN_BYTES = b"unknown"
_ZERO_BYTES = b"0"

# -----------------------------------------------------------------------------------------------


class UniLog:
    """
    Python Facade for the Universal Logger (Go) shared library.
    Provides integrated configuration management and high-performance logging.
    """

    Name = "UniLog"

    # -----------------------------------------------------------------------------------------------

    def __init__(
        self,
        app_name: str,
        config_profile: str = "standalone",
        logger_profile: str = "standard",
        log_level: typeUnion[str, int, LogLevel] = "info",
        use_local_notifier: bool = False,
        config_handle: int = 0,
    ) -> None:
        if not isinstance(app_name, str) or not app_name.strip():
            raise ValueError("app_name must be a non-empty string")
        if not lib:
            raise RuntimeError("libunilog shared library not found. Please ensure it is built.")

        level_val = LogLevel.from_str(log_level) if isinstance(log_level, str) else LogLevel(int(log_level))

        self._handle: typeOptional[int] = lib.UniLog_Init(
            app_name.encode("utf-8"),
            config_profile.encode("utf-8"),
            logger_profile.encode("utf-8"),
            ctypesCInt(int(level_val)),
            ctypesCInt(1 if use_local_notifier else 0),
            config_handle,
        )
        if not self._handle:
            raise RuntimeError("UniLog_Init returned invalid null handle.")
        self._level_ptr: typeAny = lib.UniLog_GetLevelPtr(self._handle)
        self._callback_ref: typeOptional[typeAny] = None
        self._notif_callback_ref: typeOptional[typeAny] = None
        self._sync_subscribers: typeList[typeCallable[[typeDict[str, typeAny]], None]] = []
        self._async_listeners: weakrefWeakSet[ConfigUpdateListener] = weakrefWeakSet()
        self._initialized_bridge: bool = False

    # -----------------------------------------------------------------------------------------------

    def debug(self, msg: str) -> None: self._log(LogLevel.DEBUG, msg)
    def info(self, msg: str) -> None: self._log(LogLevel.INFO, msg)
    def warning(self, msg: str) -> None: self._log(LogLevel.WARNING, msg)
    def error(self, msg: str) -> None: self._log(LogLevel.ERROR, msg)
    def critical(self, msg: str) -> None: self._log(LogLevel.CRITICAL, msg)

    async def async_debug(self, msg: str) -> None: await self._async_log(LogLevel.DEBUG, msg)
    async def async_info(self, msg: str) -> None: await self._async_log(LogLevel.INFO, msg)
    async def async_warning(self, msg: str) -> None: await self._async_log(LogLevel.WARNING, msg)
    async def async_error(self, msg: str) -> None: await self._async_log(LogLevel.ERROR, msg)
    async def async_critical(self, msg: str) -> None: await self._async_log(LogLevel.CRITICAL, msg)

    # Specialized Domain Methods
    def logon(self, msg: str) -> None: self._log(LogLevel.LOGON, msg)
    def logout(self, msg: str) -> None: self._log(LogLevel.LOGOUT, msg)
    def trade(self, msg: str) -> None: self._log(LogLevel.TRADE, msg)
    def schedule(self, msg: str) -> None: self._log(LogLevel.SCHEDULE, msg)
    def report(self, msg: str) -> None: self._log(LogLevel.REPORT, msg)
    def stream(self, msg: str) -> None: self._log(LogLevel.STREAM, msg)

    # Async Specialized Domain Methods
    async def async_logon(self, msg: str) -> None: await self._async_log(LogLevel.LOGON, msg)
    async def async_logout(self, msg: str) -> None: await self._async_log(LogLevel.LOGOUT, msg)
    async def async_trade(self, msg: str) -> None: await self._async_log(LogLevel.TRADE, msg)
    async def async_schedule(self, msg: str) -> None: await self._async_log(LogLevel.SCHEDULE, msg)
    async def async_report(self, msg: str) -> None: await self._async_log(LogLevel.REPORT, msg)
    async def async_stream(self, msg: str) -> None: await self._async_log(LogLevel.STREAM, msg)

    # -----------------------------------------------------------------------------------------------

    def set_level(self, level: typeUnion[str, int, LogLevel]) -> None:
        """Change the current log level dynamically."""
        resolved = LogLevel.from_str(level) if isinstance(level, str) else LogLevel(int(level))
        lib.UniLog_SetLevel(self._handle, int(resolved))

    # -----------------------------------------------------------------------------------------------

    def get_level(self) -> LogLevel:
        """Retrieve the current log level from the Go core."""
        return LogLevel(lib.UniLog_GetLevel(self._handle))

    # -----------------------------------------------------------------------------------------------

    def add_metadata(self, key: str, value: str) -> None:
        """Add a single key-value pair to all future logs."""
        lib.UniLog_AddMetadata(self._handle, key.encode("utf-8"), value.encode("utf-8"))

    # -----------------------------------------------------------------------------------------------

    def set_metadata(self, metadata: typeDict[str, typeAny]) -> None:
        """Replace all existing metadata with the provided dictionary."""
        json_data = jsonDumps(metadata)
        lib.UniLog_SetMetadata(self._handle, json_data.encode("utf-8"))

    # -----------------------------------------------------------------------------------------------

    def get_config(self, section: str, key: str, default: typeOptional[str] = None) -> typeOptional[str]:
        """Retrieve a configuration value from the distributed config service (Zero-Leak FFI)."""
        res_ptr = lib.UniLog_Config_Get(self._handle, section.encode("utf-8"), key.encode("utf-8"))
        if not res_ptr:
            return default
        try:
            return ctypesStringAt(res_ptr).decode("utf-8")
        finally:
            lib.UniLog_FreeString(res_ptr)

    # -----------------------------------------------------------------------------------------------

    def set_config(self, section: str, key: str, value: str) -> None:
        """Update a configuration value and raise RuntimeError if the Go core reports a failure."""
        if not self._handle:
            raise RuntimeError("UniLog session is closed")
        rc = lib.UniLog_Config_SetEx(
            self._handle,
            section.encode("utf-8"),
            key.encode("utf-8"),
            value.encode("utf-8"),
        )
        if rc != 0:
            raise RuntimeError(f"UniLog_Config_SetEx failed for [{section}.{key}] with code {rc}")

    # -----------------------------------------------------------------------------------------------

    def flush(self) -> None:
        """Flush buffered log entries to underlying sinks and raise on error."""
        if not self._handle:
            raise RuntimeError("UniLog session is closed")
        rc = lib.UniLog_FlushEx(self._handle)
        if rc != 0:
            raise RuntimeError(f"UniLog_FlushEx failed with code {rc}")

    # -----------------------------------------------------------------------------------------------

    def _dispatch_update(self, json_data: bytes) -> None:
        """Internal bridge called from Go shared library background thread."""
        try:
            raw_val = json_data.decode("utf-8")
            data = jsonLoads(raw_val)

            # 1. Dispatch to synchronous subscribers
            for cb in list(self._sync_subscribers):
                try:
                    cb(data)
                except Exception as err:
                    sysStderr.write(f"UniLog : subscriber callback failed ({err})\n")

            # 2. Dispatch to asynchronous listeners (thread-safe)
            for listener in list(self._async_listeners):
                listener._put(data)
        except Exception as err:
            sysStderr.write(f"UniLog : failed to dispatch config update ({err})\n")

    # -----------------------------------------------------------------------------------------------

    def on_config_update(
        self,
        callback: typeOptional[typeCallable[[typeDict[str, typeAny]], None]] = None,
    ) -> typeOptional[ConfigUpdateListener]:
        """Registers a synchronous callback or returns an async ConfigUpdateListener."""
        if not self._initialized_bridge:
            self._callback_ref = CALLBACK_TYPE(self._dispatch_update)
            lib.UniLog_OnConfigUpdate(self._handle, self._callback_ref)
            self._initialized_bridge = True

        if callback is not None:
            self._sync_subscribers.append(callback)
            return None

        return ConfigUpdateListener(self)

    # -----------------------------------------------------------------------------------------------

    def on_notification(self, callback: typeCallable[[typeDict[str, typeAny]], None]) -> None:
        """Registers a callback for local notifications parsed from notification JSON."""
        def _bridge_cb(json_data: bytes) -> None:
            try:
                data = jsonLoads(json_data.decode("utf-8"))
                callback(data)
            except Exception as err:
                sysStderr.write(f"UniLog : notification callback failed ({err})\n")

        self._notif_callback_ref = CALLBACK_TYPE(_bridge_cb)
        lib.UniLog_RegisterNotifCallback(self._handle, self._notif_callback_ref)

    # -----------------------------------------------------------------------------------------------

    def _should_log(self, lvl_int: int) -> bool:
        handle = self._handle
        if not handle:
            return False
        level_ptr = self._level_ptr
        if level_ptr and lvl_int < level_ptr[0]:
            return False
        return True

    # -----------------------------------------------------------------------------------------------

    def _log(self, level: typeUnion[int, LogLevel], msg: str) -> None:
        lvl_int = int(level)
        if not self._should_log(lvl_int):
            return
        file_b, line_b, func_b, mod_b = self._get_caller_bytes(3)
        self._dispatch_log_bytes_to_cgo(lvl_int, msg, file_b, line_b, func_b, mod_b)

    # -----------------------------------------------------------------------------------------------

    async def _async_log(self, level: typeUnion[int, LogLevel], msg: str) -> None:
        lvl_int = int(level)
        if not self._should_log(lvl_int):
            return
        file_b, line_b, func_b, mod_b = self._get_caller_bytes(3)
        await asyncioGetRunningLoop().run_in_executor(
            None,
            self._dispatch_log_bytes_to_cgo,
            lvl_int,
            str(msg),
            file_b,
            line_b,
            func_b,
            mod_b,
        )

    # -----------------------------------------------------------------------------------------------

    def _get_caller_info(self, depth: int) -> typeTuple[str, str, str, str]:
        """Captures string caller metadata from the Python stack frame at depth."""
        try:
            frame = sysGetFrame(depth)
            filename = osPathBasename(frame.f_code.co_filename)
            lineno = str(frame.f_lineno)
            function = frame.f_code.co_name
            module = frame.f_globals.get("__name__", "unknown")
            return filename, lineno, function, module
        except (ValueError, AttributeError):
            return "unknown", "0", "unknown", "unknown"

    # -----------------------------------------------------------------------------------------------

    def _get_caller_bytes(self, depth: int) -> typeTuple[bytes, bytes, bytes, bytes]:
        """Captures pre-encoded UTF-8 caller bytes using bounded code-object cache and line table."""
        try:
            frame = sysGetFrame(depth)
            code = frame.f_code
            mod_name = frame.f_globals.get("__name__", "unknown")
            cache_key = (code, mod_name)
            cached = _CALLER_BYTES_CACHE.get(cache_key)
            if cached is None:
                if len(_CALLER_BYTES_CACHE) >= _CALLER_BYTES_CACHE_MAX:
                    _CALLER_BYTES_CACHE.clear()
                cached = (
                    osPathBasename(code.co_filename).encode("utf-8"),
                    code.co_name.encode("utf-8"),
                    str(mod_name).encode("utf-8"),
                )
                _CALLER_BYTES_CACHE[cache_key] = cached
            lineno = frame.f_lineno
            line_b = _SMALL_LINE_BYTES[lineno] if 0 <= lineno < len(_SMALL_LINE_BYTES) else str(lineno).encode("utf-8")
            return cached[0], line_b, cached[1], cached[2]
        except (ValueError, AttributeError):
            return _UNKNOWN_BYTES, _ZERO_BYTES, _UNKNOWN_BYTES, _UNKNOWN_BYTES

    # -----------------------------------------------------------------------------------------------

    def _dispatch_log_bytes_to_cgo(
        self,
        level: int,
        msg: str,
        file_b: bytes,
        line_b: bytes,
        func_b: bytes,
        mod_b: bytes,
    ) -> None:
        handle = self._handle
        if not handle:
            return
        msg_b = msg.encode("utf-8") if isinstance(msg, str) else str(msg).encode("utf-8")
        lib.UniLog_LogWithMetadata(handle, level, msg_b, file_b, line_b, func_b, mod_b)

    # -----------------------------------------------------------------------------------------------

    def close(self) -> None:
        """Manually release the logger session, clearing _level_ptr before draining Go callbacks."""
        self._level_ptr = None
        handle = getattr(self, "_handle", None)
        if handle:
            self._handle = None
            lib.UniLog_Close(handle)
        if hasattr(self, "_async_listeners"):
            for listener in list(self._async_listeners):
                listener.close()
            self._async_listeners.clear()
        if hasattr(self, "_sync_subscribers"):
            self._sync_subscribers.clear()
        self._callback_ref = None
        self._notif_callback_ref = None
        self._initialized_bridge = False

    # -----------------------------------------------------------------------------------------------

    def __del__(self) -> None:
        self.close()

    # -----------------------------------------------------------------------------------------------

    def __enter__(self) -> "UniLog":
        return self

    # -----------------------------------------------------------------------------------------------

    def __exit__(self, exc_type: typeAny, exc_val: typeAny, exc_tb: typeAny) -> None:
        self.close()

    # -----------------------------------------------------------------------------------------------

    async def __aenter__(self) -> "UniLog":
        return self.__enter__()

    # -----------------------------------------------------------------------------------------------

    async def __aexit__(self, exc_type: typeAny, exc_val: typeAny, exc_tb: typeAny) -> None:
        return self.__exit__(exc_type, exc_val, exc_tb)
