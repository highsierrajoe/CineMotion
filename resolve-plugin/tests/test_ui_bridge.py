import os
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, ROOT)

from cinemotion.resolve_bridge import ResolveBridgeError
from cinemotion.ui import (
    _get_fusion,
    _get_resolve,
    _load_script_module,
    _scriptapp_with_pinghosts,
    run_ui,
)


class FakeProject:
    def GetMediaPool(self):
        return object()


class FakeManager:
    def GetCurrentProject(self):
        return FakeProject()


class FakeResolve:
    def GetProjectManager(self):
        return FakeManager()


class FakeFusion:
    def __init__(self):
        self.UIManager = object()


class FakeBmd:
    def __init__(self, resolve, fusion, dispatcher_error="opened-ui"):
        self._resolve = resolve
        self._fusion = fusion
        self.dispatcher_error = dispatcher_error
        self.dispatcher_ui = None

    def scriptapp(self, name):
        if name == "Resolve":
            return self._resolve
        if name == "Fusion":
            return self._fusion
        return None

    def UIDispatcher(self, ui):
        self.dispatcher_ui = ui
        raise RuntimeError(self.dispatcher_error)


def _fake_script_module(resolve, fusion, dispatcher_error="script-module"):
    module = types.ModuleType("fake_script_module")

    def scriptapp(name):
        if name == "Resolve":
            return resolve
        if name == "Fusion":
            return fusion
        return None

    def UIDispatcher(ui):
        raise RuntimeError(dispatcher_error)

    module.scriptapp = scriptapp
    module.UIDispatcher = UIDispatcher
    return module


class ScriptModuleLoadTests(unittest.TestCase):
    def setUp(self):
        self._saved_modules = {
            name: sys.modules.get(name) for name in ("fusionscript", "DaVinciResolveScript")
        }
        self._saved_path = list(sys.path)

    def tearDown(self):
        sys.path[:] = self._saved_path
        for name, module in self._saved_modules.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module

    def test_load_script_module_prefers_injected_bmd(self):
        resolve = FakeResolve()
        fusion = FakeFusion()
        bmd = FakeBmd(resolve, fusion)
        self.assertIs(_load_script_module(bmd), bmd)

    def test_fusionscript_fallback_when_davinci_resolve_script_missing(self):
        resolve = FakeResolve()
        fusion = FakeFusion()
        fake = _fake_script_module(resolve, fusion, dispatcher_error="used-fusionscript")
        sys.modules["fusionscript"] = fake
        sys.modules.pop("DaVinciResolveScript", None)

        with mock.patch.dict(sys.modules, {"DaVinciResolveScript": None}):
            loaded = _load_script_module()
            self.assertIs(loaded, fake)
            self.assertIs(_get_resolve(), resolve)
            self.assertIs(_get_fusion(), fusion)
            with self.assertRaisesRegex(RuntimeError, "used-fusionscript"):
                run_ui()

    def test_macos_scripting_modules_sys_path_fallback(self):
        resolve = FakeResolve()
        fusion = FakeFusion()
        with tempfile.TemporaryDirectory() as tmp:
            module_path = os.path.join(tmp, "DaVinciResolveScript.py")
            with open(module_path, "w", encoding="utf-8") as handle:
                handle.write(
                    "RESOLVE = None\n"
                    "FUSION = None\n"
                    "def scriptapp(name):\n"
                    "    return RESOLVE if name == 'Resolve' else FUSION\n"
                    "def UIDispatcher(ui):\n"
                    "    return ui\n"
                )

            sys.modules.pop("DaVinciResolveScript", None)
            sys.modules["fusionscript"] = None
            with mock.patch("cinemotion.ui._scripting_module_dirs", return_value=[tmp]), mock.patch(
                "cinemotion.ui._load_fusionscript_extension", return_value=None
            ):
                loaded = _load_script_module()

            self.assertIn(tmp, sys.path)
            self.assertIsNotNone(loaded)
            self.assertTrue(callable(loaded.scriptapp))
            # Bind the fake apps after import so the temp module can return them.
            loaded.RESOLVE = resolve
            loaded.FUSION = fusion
            self.assertIs(loaded.scriptapp("Resolve"), resolve)
            self.assertIs(loaded.scriptapp("Fusion"), fusion)
            self.assertIs(_get_resolve(), resolve)
            self.assertIs(_get_fusion(), fusion)


class UtilityScriptLaunchTests(unittest.TestCase):
    def test_utility_script_treats_app_as_fusion_and_resolves_via_bmd(self):
        resolve = FakeResolve()
        fusion = FakeFusion()
        bmd = FakeBmd(resolve, fusion)

        self.assertIs(_get_resolve(app=fusion, bmd=bmd), resolve)
        self.assertIs(_get_fusion(fu=fusion, app=fusion, bmd=bmd), fusion)
        self.assertIsNot(_get_resolve(app=fusion, bmd=bmd), fusion)

        with self.assertRaisesRegex(RuntimeError, "opened-ui"):
            run_ui(fu=fusion, bmd=bmd, app=fusion)

        self.assertIs(bmd.dispatcher_ui, fusion.UIManager)

    def test_run_ui_reports_missing_resolve_and_fusion(self):
        with mock.patch("cinemotion.ui._load_script_module", return_value=None):
            with self.assertRaises(ResolveBridgeError) as raised:
                run_ui()
        message = str(raised.exception)
        self.assertIn("Workspace > Scripts > CineMotion", message)
        self.assertIn("resolve=False", message)
        self.assertIn("fusion=False", message)

    def test_app_with_project_manager_is_treated_as_resolve(self):
        resolve = FakeResolve()
        fusion = FakeFusion()
        self.assertIs(_get_resolve(app=resolve), resolve)
        self.assertIs(_get_fusion(app=fusion), fusion)
        # Without this, a running copy of Resolve on this machine is found instead.
        with mock.patch("cinemotion.ui._load_script_module", return_value=None):
            self.assertIsNone(_get_fusion(app=resolve))

    def test_builtins_injection_is_a_resolve_fusion_bmd_safety_net(self):
        import builtins
        from cinemotion.ui import _get_bmd

        resolve = FakeResolve()
        fusion = FakeFusion()
        bmd = FakeBmd(resolve, fusion)
        missing = object()
        previous = {
            name: getattr(builtins, name, missing) for name in ("resolve", "fusion", "fu", "bmd", "app")
        }
        builtins.resolve = resolve
        builtins.fusion = fusion
        builtins.bmd = bmd
        try:
            self.assertIs(_get_resolve(), resolve)
            self.assertIs(_get_fusion(), fusion)
            self.assertIs(_get_bmd(), bmd)
        finally:
            for name, value in previous.items():
                if value is missing:
                    if hasattr(builtins, name):
                        delattr(builtins, name)
                else:
                    setattr(builtins, name, value)


class Resolve21MacosConnectionTests(unittest.TestCase):
    def _lan_host_entry(self, ip="192.168.1.161", username="highsierra", hosts=None):
        return {
            "UserName": username,
            "Platform": "macOS",
            "Version": "21.2",
            "Hosts": {1.0: "Resolve"} if hosts is None else hosts,
            "HostName": "DESKTOP-16B366C.localdomain",
            "IP": ip,
        }

    def test_get_resolve_uses_pinghosts_lan_ip_when_localhost_scriptapp_fails(self):
        resolve = FakeResolve()
        host_entry = self._lan_host_entry()

        class LanBmd:
            def __init__(self):
                self.calls = []

            def scriptapp(self, name, host=None):
                self.calls.append((name, host))
                if name == "Resolve" and host in (None, "localhost", "127.0.0.1"):
                    return None
                if name == "Resolve" and host == "192.168.1.161":
                    return resolve
                return None

            def pinghosts(self):
                return {1: host_entry}

        bmd = LanBmd()

        with mock.patch("cinemotion.ui._load_script_module", return_value=None):
            found = _get_resolve(bmd=bmd)

        self.assertIs(found, resolve)
        self.assertIn(("Resolve", None), bmd.calls)
        self.assertIn(("Resolve", "192.168.1.161"), bmd.calls)
        self.assertIs(_scriptapp_with_pinghosts(bmd, "Resolve"), resolve)

    def test_get_fusion_uses_resolve_fusion_when_scriptapp_fusion_returns_none(self):
        fusion = FakeFusion()

        class ResolveWithFusion(FakeResolve):
            def Fusion(self):
                return fusion

        resolve = ResolveWithFusion()

        class FusionlessBmd:
            def scriptapp(self, name, host=None):
                return None

            def pinghosts(self):
                return {1: {"IP": "192.168.1.161", "Hosts": {1.0: "Resolve"}, "UserName": "highsierra"}}

        with mock.patch("cinemotion.ui._load_script_module", return_value=None):
            found = _get_fusion(bmd=FusionlessBmd(), resolve=resolve)

        self.assertIs(found, fusion)

    def test_pinghosts_prefers_current_username_when_multiple_hosts_exist(self):
        local_resolve = FakeResolve()
        remote_resolve = FakeResolve()

        class MultiHostBmd:
            def __init__(self):
                self.hosts_tried = []

            def scriptapp(self, name, host=None):
                if host is not None:
                    self.hosts_tried.append(host)
                if name == "Resolve" and host == "192.168.1.161":
                    return local_resolve
                if name == "Resolve" and host == "10.0.0.8":
                    return remote_resolve
                return None

            def pinghosts(self):
                return {
                    1: {
                        "UserName": "other-user",
                        "Hosts": {1.0: "Resolve"},
                        "HostName": "other-mac.local",
                        "IP": "10.0.0.8",
                    },
                    2: {
                        "UserName": "highsierra",
                        "Hosts": {1.0: "Resolve"},
                        "HostName": "DESKTOP-16B366C.localdomain",
                        "IP": "192.168.1.161",
                    },
                }

        bmd = MultiHostBmd()
        with mock.patch("cinemotion.ui._load_script_module", return_value=None), mock.patch(
            "cinemotion.ui._current_username", return_value="highsierra"
        ):
            found = _get_resolve(bmd=bmd)

        self.assertIs(found, local_resolve)
        self.assertEqual(bmd.hosts_tried[0], "192.168.1.161")

    def test_run_ui_connects_resolve_then_fusion_via_resolve_fusion(self):
        fusion = FakeFusion()

        class ResolveWithFusion(FakeResolve):
            def Fusion(self):
                return fusion

        resolve = ResolveWithFusion()

        class LanBmd:
            def scriptapp(self, name, host=None):
                if name == "Resolve" and host == "192.168.1.161":
                    return resolve
                return None

            def pinghosts(self):
                return {
                    1: {
                        "UserName": "highsierra",
                        "Platform": "macOS",
                        "Version": "21.2",
                        "Hosts": {1.0: "Resolve"},
                        "HostName": "DESKTOP-16B366C.localdomain",
                        "IP": "192.168.1.161",
                    }
                }

            def UIDispatcher(self, ui):
                raise RuntimeError("opened-ui-via-pinghosts")

        with mock.patch("cinemotion.ui._load_script_module", return_value=None):
            with self.assertRaisesRegex(RuntimeError, "opened-ui-via-pinghosts"):
                run_ui(bmd=LanBmd())


if __name__ == "__main__":
    unittest.main()
