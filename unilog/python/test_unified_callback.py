#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
ESSENTIAL PROCESS:
Validation test suite for CGO callback dispatching, testing configuration updates
and notification callbacks from Go to Python runtimes.

DATA FLOW:
1. Input: Simulated configuration modifications and local alerts.
2. Logic: Dispatches callbacks across CGO bridge and captures received payloads in Python.
3. Output: Assertions confirming accurate receipt of callback events.

KEY PARAMETERS:
- None
=============================================================================
"""


from asyncio import run as asyncioRun, create_task as asyncioCreateTask, sleep as asyncioSleep, wait_for as asyncioWaitFor
from gc import collect as gcCollect
from os import environ as osEnviron
from os.path import join as osPathJoin
from tempfile import TemporaryDirectory as tempTemporaryDirectory
from unittest import main as unitMain, TestCase as unitTestCase

from unilog import UniLog


##########################################################################
# Unified Callback verification (Sync & Async)

class TestUnifiedCallback(unitTestCase):

    @classmethod
    def setUpClass(cls):
        cls._tmp_dir = tempTemporaryDirectory()
        cfg_path = osPathJoin(cls._tmp_dir.name, "standalone.yaml")
        with open(cfg_path, "w", encoding="utf-8") as fh:
            fh.write('common:\n  name: "unilog-py-cb-test"\n  public_ip: "127.0.0.1"\n')
        osEnviron["CONFIG_PATH"] = cfg_path
        osEnviron["LOG_DIR"] = osPathJoin(cls._tmp_dir.name, "logs")

    @classmethod
    def tearDownClass(cls):
        osEnviron.pop("CONFIG_PATH", None)
        osEnviron.pop("LOG_DIR", None)
        cls._tmp_dir.cleanup()

    ##########################################################################
    # Synchronous Callback Tests

    # Verify that traditional sync callbacks triggered from Go reach Python
    def test_sync_callback(self):
        print("\n>>> Testing Synchronous Callback...")
        updates = []
        def my_cb(data):
            print(f"Sync Callback received: {data}")
            updates.append(data)

        with UniLog(config_profile="standalone", app_name="test-sync", logger_profile="devel") as logger:
            logger.on_config_update(my_cb)
            
            # Trigger update
            logger.set_config("test", "key", "value1")
            
            # Give a small amount of time for the background Go thread to call back
            from time import sleep as timeSleep
            timeSleep(0.2)
            
        self.assertGreater(len(updates), 0)
        self.assertEqual(updates[-1]["test"]["key"], "value1")


    ##########################################################################
    # Asynchronous Iterator Tests

    # Verify that the async iterator correctly marshals data using call_soon_threadsafe
    def test_async_iterator(self):
        print("\n>>> Testing Async Iterator...")
        
        async def run_test():
            async with UniLog(config_profile="standalone", app_name="test-async", logger_profile="devel") as logger:
                # Get the listener
                listener = logger.on_config_update()
                
                # We'll run the listener in a task so we can trigger updates
                received = []
                
                async def listen_task():
                    async for update in listener:
                        print(f"Async Iterator received: {update}")
                        received.append(update)
                        if len(received) >= 1:
                            break
                
                t = asyncioCreateTask(listen_task())
                
                # Trigger update
                await asyncioSleep(0.1)
                logger.set_config("async_test", "status", "active")
                
                # Wait for listener to finish
                await asyncioWaitFor(t, timeout=2.0)
                
                self.assertEqual(len(received), 1)
                self.assertEqual(received[0]["async_test"]["status"], "active")

        asyncioRun(run_test())


    ##########################################################################
    # Dual Mode Interaction Tests

    # Verify that both sync and async systems can coexist on the same logger session
    def test_dual_mode(self):
        print("\n>>> Testing Dual Mode (Sync + Async simultaneously)...")
        
        async def run_test():
            sync_received = []
            def sync_cb(data):
                sync_received.append(data)

            async with UniLog(config_profile="standalone", app_name="test-dual", logger_profile="devel") as logger:
                # Register Sync
                logger.on_config_update(sync_cb)
                
                # Start Async
                received = []
                async def listen_task():
                    async for update in logger.on_config_update():
                        received.append(update)
                        if len(received) >= 1:
                            break
                
                t = asyncioCreateTask(listen_task())
                
                # Trigger update
                await asyncioSleep(0.1)
                logger.set_config("dual", "mode", "enabled")
                
                await asyncioWaitFor(t, timeout=2.0)
                
                # Wait a bit for sync (though it should be immediate)
                await asyncioSleep(0.1)
                
                self.assertEqual(len(received), 1)
                self.assertEqual(sync_received[-1]["dual"]["mode"], "enabled")

        asyncioRun(run_test())


    ##########################################################################
    # Notification Callback Tests

    # Verify that local alert notifications triggered from Go reach Python callbacks
    def test_notification_callback(self):
        print("\n>>> Testing Notification Callback...")
        from time import sleep as timeSleep

        received_notifs = []
        def notif_cb(data):
            print(f"Notification received: {data}")
            received_notifs.append(data)

        with UniLog(config_profile="standalone", app_name="test-notif-cb", logger_profile="devel", use_local_notifier=True) as logger:
            logger.on_notification(notif_cb)

            # Debug and Info should be ignored by local notifier
            logger.debug("Python debug message - no alert")
            logger.info("Python info message - no alert")

            # Warning and Error should trigger notifications
            logger.warning("Python warning alert")
            logger.error("Python error alert")

            # Wait for background Go notification pump
            timeSleep(0.3)

        self.assertEqual(len(received_notifs), 2)
        self.assertEqual(received_notifs[0]["level"], "WARNING")
        self.assertIn("Python warning alert", received_notifs[0]["message"])
        self.assertEqual(received_notifs[1]["level"], "ERROR")
        self.assertIn("Python error alert", received_notifs[1]["message"])

    def test_abandoned_async_listener_weakref_cleanup(self):
        """Verify breaking out of async for allows WeakSet GC cleanup without leaking listeners."""

        async def run_test():
            async with UniLog(config_profile="standalone", app_name="test-weakref", logger_profile="devel") as logger:
                received = []

                async def consume_once():
                    async for update in logger.on_config_update():
                        received.append(update)
                        break

                task = asyncioCreateTask(consume_once())
                await asyncioSleep(0.05)
                logger.set_config("weakref_test", "k", "v1")
                await asyncioWaitFor(task, timeout=2.0)

                del task
                gcCollect()
                self.assertEqual(len(received), 1)
                self.assertEqual(len(logger._async_listeners), 0)

        asyncioRun(run_test())

    def test_explicit_listener_aclose(self):
        """Verify async with / aclose() immediately detaches ConfigUpdateListener."""

        async def run_test():
            async with UniLog(config_profile="standalone", app_name="test-aclose", logger_profile="devel") as logger:
                listener = logger.on_config_update()
                async with listener:
                    _ = listener.__aiter__()
                    self.assertEqual(len(logger._async_listeners), 1)
                self.assertEqual(len(logger._async_listeners), 0)

        asyncioRun(run_test())


##########################################################################
# Entry point

if __name__ == "__main__":
    unitMain()
