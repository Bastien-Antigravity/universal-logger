#!/usr/bin/env python
# coding:utf-8
"""
=============================================================================
ESSENTIAL PROCESS:
Asynchronous event listeners and subscription streams for configuration updates
and telemetry notifications in the Python UniLog client with deterministic cleanup.

DATA FLOW:
1. Input: Raw CGO callback events from Go background workers.
2. Logic: Buffers updates into thread-safe queues and yields items to async iterators until closed.
3. Output: Async iterable stream of configuration and notification payloads.

KEY PARAMETERS:
- parent: Owning UniLog instance holding a WeakSet of active listeners.
=============================================================================
"""

from asyncio import CancelledError as asyncioCancelledError, Queue as asyncioQueue, get_event_loop as asyncioGetEventLoop, get_running_loop as asyncioGetRunningLoop
from sys import stderr as sysStderr
from typing import Any as typeAny, Dict as typeDict, TYPE_CHECKING as typeChecking

if typeChecking:
    from unilog.facade import UniLog

# -----------------------------------------------------------------------------------------------


class ConfigUpdateListener:
    """
    An asynchronous iterator for configuration updates.
    Returned by UniLog.on_config_update() when no callback is provided.
    Supports both 'async with' / 'await listener.aclose()' and weak-reference GC cleanup.
    """

    Name = "ConfigUpdateListener"

    # -----------------------------------------------------------------------------------------------

    def __init__(self, parent: 'UniLog') -> None:
        self._parent: 'UniLog' = parent
        self._queue: asyncioQueue[typeDict[str, typeAny]] = asyncioQueue()
        self._closed: bool = False

        # Capture the active event loop to ensure thread-safe dispatching
        try:
            self._loop = asyncioGetRunningLoop()
        except RuntimeError:
            self._loop = asyncioGetEventLoop()

    # -----------------------------------------------------------------------------------------------

    # Internal thread-safe bridge to push data from Go into the Python event loop
    def _put(self, data: typeDict[str, typeAny]) -> None:
        if self._closed:
            return
        try:
            self._loop.call_soon_threadsafe(self._queue.put_nowait, data)
        except RuntimeError as err:
            sysStderr.write(f"ConfigUpdateListener : event loop closed before update delivery ({err})\n")
            self.close()

    # -----------------------------------------------------------------------------------------------

    def close(self) -> None:
        """Detaches this listener from its parent facade immediately."""
        self._closed = True
        if hasattr(self, '_parent'):
            self._parent._async_listeners.discard(self)

    # -----------------------------------------------------------------------------------------------

    async def aclose(self) -> None:
        """Asynchronously closes and detaches this listener."""
        self.close()

    # -----------------------------------------------------------------------------------------------

    def __aiter__(self) -> 'ConfigUpdateListener':
        if not self._closed:
            self._parent._async_listeners.add(self)
        return self

    # -----------------------------------------------------------------------------------------------

    async def __anext__(self) -> typeDict[str, typeAny]:
        if self._closed:
            raise StopAsyncIteration
        try:
            return await self._queue.get()
        except asyncioCancelledError:
            self.close()
            raise

    # -----------------------------------------------------------------------------------------------

    async def __aenter__(self) -> 'ConfigUpdateListener':
        return self

    # -----------------------------------------------------------------------------------------------

    async def __aexit__(self, exc_type: typeAny, exc_val: typeAny, exc_tb: typeAny) -> None:
        await self.aclose()

    # -----------------------------------------------------------------------------------------------

    # Destruction guard to prevent leaks by unhooking from parent
    def __del__(self) -> None:
        if hasattr(self, '_parent'):
            self._parent._async_listeners.discard(self)
