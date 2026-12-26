import os
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
ENTRYPOINT = os.path.join(ROOT, "CineMotion.py")
sys.path.insert(0, ROOT)

from cinemotion.bootstrap import (
    launch_plugin,
    load_user_env,
    parse_env_file,
    resolve_plugin_dir,
    should_launch,
)


def _exec_entrypoint(namespace, filename="<cinemotion-exec>"):
    with open(ENTRYPOINT, encoding="utf-8") as handle:
        source = handle.read()
    exec(compile(source, filename, "exec"), namespace)
    return namespace


class PluginDirTests(unittest.TestCase):
    def test_resolve_plugin_dir_uses_file_when_present(self):
        directory = resolve_plugin_dir({"__file__": ENTRYPOINT})
        self.assertEqual(directory, ROOT)

    def test_cinemotion_resolves_script_dir_without_file(self):
        namespace = {"__name__": "CineMotion"}
        previous = os.environ.get("CINEMOTION_PLUGIN_DIR")
        os.environ["CINEMOTION_PLUGIN_DIR"] = ROOT
        try:
            _exec_entrypoint(namespace)
        finally:
            if previous is None:
                os.environ.pop("CINEMOTION_PLUGIN_DIR", None)
            else:
                os.environ["CINEMOTION_PLUGIN_DIR"] = previous

        self.assertNotIn("__file__", namespace)
        self.assertEqual(namespace["SCRIPT_DIR"], ROOT)

    def test_cinemotion_resolves_script_dir_from_inspect_filename(self):
        namespace = {"__name__": "CineMotion"}
        previous = os.environ.pop("CINEMOTION_PLUGIN_DIR", None)
        try:
            _exec_entrypoint(namespace, filename=ENTRYPOINT)
        finally:
            if previous is not None:
                os.environ["CINEMOTION_PLUGIN_DIR"] = previous

        self.assertNotIn("__file__", namespace)
        self.assertEqual(namespace["SCRIPT_DIR"], ROOT)

    def test_missing_file_does_not_raise(self):
        directory = resolve_plugin_dir({})
        self.assertTrue(directory)


class EnvFileTests(unittest.TestCase):
    def test_parse_env_file_handles_comments_export_and_quotes(self):
        parsed = parse_env_file(
            """
            # CineMotion
            CINEMOTION_API_URL=http://localhost:3001

            export KLING_API_KEY="quoted-key"
            KLING_MODEL='kling-4.0'
            EMPTY=
            IGNORED LINE
            """
        )
        self.assertEqual(parsed["CINEMOTION_API_URL"], "http://localhost:3001")
        self.assertEqual(parsed["KLING_API_KEY"], "quoted-key")
        self.assertEqual(parsed["KLING_MODEL"], "kling-4.0")
        self.assertEqual(parsed["EMPTY"], "")
        self.assertNotIn("IGNORED LINE", parsed)

    def test_load_user_env_does_not_overwrite_existing_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, ".cinemotion.env")
            with open(path, "w", encoding="utf-8") as handle:
                handle.write("CINEMOTION_API_URL=http://from-file:3001\n")
                handle.write("KLING_API_KEY=file-key\n")
                handle.write("KLING_MODEL=kling-4.0-flash\n")

            environ = {
                "CINEMOTION_API_URL": "http://already-set:3001",
                "KLING_API_KEY": "already-set-key",
            }
            loaded = load_user_env(path=path, environ=environ)

            self.assertEqual(environ["CINEMOTION_API_URL"], "http://already-set:3001")
            self.assertEqual(environ["KLING_API_KEY"], "already-set-key")
            self.assertEqual(environ["KLING_MODEL"], "kling-4.0-flash")
            self.assertEqual(loaded, {"KLING_MODEL": "kling-4.0-flash"})

    def test_load_user_env_missing_file_is_noop(self):
        environ = {"KLING_API_KEY": "keep-me"}
        loaded = load_user_env(path="/tmp/cinemotion-missing-env-file", environ=environ)
        self.assertEqual(loaded, {})
        self.assertEqual(environ["KLING_API_KEY"], "keep-me")


class LaunchTests(unittest.TestCase):
    def test_should_launch_when_resolve_injects_globals(self):
        self.assertTrue(should_launch({"__name__": "CineMotion", "resolve": object()}))
        self.assertTrue(should_launch({"__name__": "CineMotion", "fu": object()}))
        self.assertFalse(should_launch({"__name__": "CineMotion"}))
        self.assertTrue(should_launch({"__name__": "__main__"}))
        self.assertTrue(should_launch({}))

    def test_entrypoint_forwards_injected_resolve_globals(self):
        resolve = object()
        fusion = object()
        fu = object()
        bmd = object()
        app = object()
        captured = {}

        def fake_launch_plugin(**kwargs):
            captured.update(kwargs)

        namespace = {
            "__name__": "FusionScript",
            "resolve": resolve,
            "fusion": fusion,
            "fu": fu,
            "bmd": bmd,
            "app": app,
        }
        with mock.patch("cinemotion.bootstrap.launch_plugin", side_effect=fake_launch_plugin), mock.patch(
            "cinemotion.bootstrap.load_user_env", return_value={}
        ):
            _exec_entrypoint(namespace, filename=ENTRYPOINT)

        self.assertIs(captured.get("resolve"), resolve)
        self.assertIs(captured.get("fusion"), fusion)
        self.assertIs(captured.get("fu"), fu)
        self.assertIs(captured.get("bmd"), bmd)
        self.assertIs(captured.get("app"), app)

    def test_entrypoint_forwards_utility_script_fu_and_app(self):
        fu = object()
        bmd = object()
        app = object()
        captured = {}

        def fake_launch_plugin(**kwargs):
            captured.update(kwargs)

        namespace = {
            "__name__": "FusionScript",
            "fu": fu,
            "bmd": bmd,
            "app": app,
        }
        with mock.patch("cinemotion.bootstrap.launch_plugin", side_effect=fake_launch_plugin), mock.patch(
            "cinemotion.bootstrap.load_user_env", return_value={}
        ):
            _exec_entrypoint(namespace, filename=ENTRYPOINT)

        self.assertIsNone(captured.get("resolve"))
        self.assertIsNone(captured.get("fusion"))
        self.assertIs(captured.get("fu"), fu)
        self.assertIs(captured.get("bmd"), bmd)
        self.assertIs(captured.get("app"), app)

    def test_launch_plugin_passes_injected_globals_into_run_ui(self):
        resolve = object()
        fusion = object()
        fu = object()
        bmd = object()
        app = object()

        with mock.patch("cinemotion.bootstrap.load_user_env", return_value={}), mock.patch(
            "cinemotion.ui.run_ui"
        ) as run_ui:
            launch_plugin(resolve=resolve, fusion=fusion, fu=fu, bmd=bmd, app=app, plugin_dir=ROOT)

        run_ui.assert_called_once_with(
            resolve=resolve, fusion=fusion, bmd=bmd, app=app, fu=fu, diagnostics=None
        )

    def test_run_ui_uses_injected_bmd_dispatcher(self):
        from cinemotion.ui import run_ui

        fusion = mock.Mock()
        fusion.UIManager = object()
        bmd = mock.Mock()
        bmd.UIDispatcher.side_effect = RuntimeError("used-injected-bmd")

        with self.assertRaisesRegex(RuntimeError, "used-injected-bmd"):
            run_ui(resolve=mock.Mock(), fusion=fusion, bmd=bmd)

        bmd.UIDispatcher.assert_called_once_with(fusion.UIManager)

    def test_launch_plugin_reports_startup_errors(self):
        with mock.patch("cinemotion.bootstrap.load_user_env", return_value={}), mock.patch(
            "cinemotion.ui.run_ui", side_effect=RuntimeError("boom")
        ), mock.patch("cinemotion.bootstrap.report_startup_error") as report:
            launch_plugin(resolve=object(), fusion=object(), bmd=object())

        report.assert_called_once()
        self.assertIn("boom", str(report.call_args[0][0]))

    def test_entrypoint_captures_separate_exec_locals_and_launches_run_ui(self):
        fake_resolve = object()
        fake_fusion = object()
        fake_bmd = object()
        captured = {}

        def fake_run_ui(**kwargs):
            captured.update(kwargs)

        with open(ENTRYPOINT, encoding="utf-8") as handle:
            source = handle.read()
        global_ns = {}
        local_ns = {
            "resolve": fake_resolve,
            "fusion": fake_fusion,
            "bmd": fake_bmd,
        }
        with mock.patch("cinemotion.ui.run_ui", side_effect=fake_run_ui), mock.patch(
            "cinemotion.bootstrap.load_user_env", return_value={}
        ):
            exec(compile(source, ENTRYPOINT, "exec"), global_ns, local_ns)

        self.assertIs(local_ns.get("_INJECTED_RESOLVE"), fake_resolve)
        self.assertIs(local_ns.get("_INJECTED_FUSION"), fake_fusion)
        self.assertIs(local_ns.get("_INJECTED_BMD"), fake_bmd)
        self.assertIs(captured.get("resolve"), fake_resolve)
        self.assertIs(captured.get("fusion"), fake_fusion)
        self.assertIs(captured.get("bmd"), fake_bmd)
        self.assertIn("resolve", local_ns.get("_HOST_LOCAL_KEYS", ()))
        self.assertIn("fusion", local_ns.get("_HOST_LOCAL_KEYS", ()))
        self.assertIn("bmd", local_ns.get("_HOST_LOCAL_KEYS", ()))

    def test_entrypoint_captures_builtins_injection_and_launches_run_ui(self):
        import builtins

        fake_resolve = object()
        fake_fusion = object()
        fake_bmd = object()
        captured = {}
        missing = object()
        previous = {
            name: getattr(builtins, name, missing) for name in ("resolve", "fusion", "bmd")
        }

        def fake_run_ui(**kwargs):
            captured.update(kwargs)

        builtins.resolve = fake_resolve
        builtins.fusion = fake_fusion
        builtins.bmd = fake_bmd
        try:
            namespace = {}
            with mock.patch("cinemotion.ui.run_ui", side_effect=fake_run_ui), mock.patch(
                "cinemotion.bootstrap.load_user_env", return_value={}
            ):
                with open(ENTRYPOINT, encoding="utf-8") as handle:
                    source = handle.read()
                exec(compile(source, ENTRYPOINT, "exec"), namespace)
        finally:
            for name, value in previous.items():
                if value is missing:
                    if hasattr(builtins, name):
                        delattr(builtins, name)
                else:
                    setattr(builtins, name, value)

        self.assertIs(namespace.get("_INJECTED_RESOLVE"), fake_resolve)
        self.assertIs(namespace.get("_INJECTED_FUSION"), fake_fusion)
        self.assertIs(namespace.get("_INJECTED_BMD"), fake_bmd)
        self.assertIs(captured.get("resolve"), fake_resolve)
        self.assertIs(captured.get("fusion"), fake_fusion)
        self.assertIs(captured.get("bmd"), fake_bmd)

    def test_missing_bridge_error_includes_host_injection_report(self):
        from cinemotion.resolve_bridge import ResolveBridgeError

        with open(ENTRYPOINT, encoding="utf-8") as handle:
            source = handle.read()
        local_ns = {"fusion": object()}
        with mock.patch("cinemotion.ui._load_script_module", return_value=None), mock.patch(
            "cinemotion.bootstrap.load_user_env", return_value={}
        ), mock.patch("cinemotion.bootstrap.report_startup_error") as report:
            exec(compile(source, ENTRYPOINT, "exec"), {}, local_ns)

        report.assert_called_once()
        error = report.call_args[0][0]
        self.assertIsInstance(error, ResolveBridgeError)
        message = str(error)
        self.assertIn("resolve=False", message)
        self.assertIn("injected locals=", message)
        self.assertIn("fusion", message)


if __name__ == "__main__":
    unittest.main()
