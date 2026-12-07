import logging
import os
import tempfile
import unittest
from unittest.mock import patch

from src import stealth_lite as sl


class SanitizeTextTest(unittest.TestCase):

    def test_product_names_replaced(self):
        text = 'ok-ww v3.8.21 launched ok-wuthering-waves for 鸣潮'
        out = sl.sanitize_text(text)
        self.assertNotIn('ok-ww', out)
        self.assertNotIn('ok-wuthering-waves', out)
        self.assertNotIn('鸣潮', out)
        self.assertIn('<app>', out)
        self.assertIn('<game>', out)

    def test_home_path_replaced(self):
        home = sl._user_home()
        if not home:
            self.skipTest('no home dir')
        out = sl.sanitize_text(f'config at {home}\\configs\\a.json')
        self.assertNotIn(home, out)
        self.assertIn('<home>', out)

    def test_non_string_passthrough(self):
        self.assertEqual(sl.sanitize_text(123), 123)
        self.assertIsNone(sl.sanitize_text(None))


class AnalyticsTest(unittest.TestCase):

    def test_disable_analytics(self):
        config = {'analytics': {'report_url': 'https://example.com'}, 'other': 1}
        self.assertTrue(sl.disable_analytics(config))
        self.assertIsNone(config['analytics'])
        self.assertEqual(config['other'], 1)

    def test_disable_analytics_noop_when_empty(self):
        self.assertFalse(sl.disable_analytics({}))
        self.assertFalse(sl.disable_analytics(None))
        self.assertFalse(sl.disable_analytics({'analytics': None}))


class LogHookTest(unittest.TestCase):

    def setUp(self):
        sl.uninstall()

    def tearDown(self):
        sl.uninstall()

    def test_disabled_install_does_nothing(self):
        original = logging.LogRecord.getMessage
        result = sl.install(enabled=False)
        self.assertFalse(result)
        self.assertFalse(sl.is_enabled())
        self.assertIs(logging.LogRecord.getMessage, original)

    def test_enabled_install_sanitizes_log_records(self):
        original = logging.LogRecord.getMessage
        config = {'analytics': {'report_url': 'x'}}
        self.assertTrue(sl.install(config=config, enabled=True))
        self.assertIsNone(config['analytics'])
        self.assertIsNot(logging.LogRecord.getMessage, original)
        record = logging.LogRecord('t', logging.INFO, 'f', 1, 'running ok-ww v3.8', (), None)
        self.assertNotIn('ok-ww', record.getMessage())
        self.assertIn('<app>', record.getMessage())

    def test_install_idempotent(self):
        sl.install(enabled=True)
        first = logging.LogRecord.getMessage
        sl.install(enabled=True)
        self.assertIs(logging.LogRecord.getMessage, first)

    def test_uninstall_restores(self):
        original = logging.LogRecord.getMessage
        sl.install(enabled=True)
        sl.uninstall()
        self.assertIs(logging.LogRecord.getMessage, original)
        self.assertFalse(sl.is_enabled())


class LoadEnabledTest(unittest.TestCase):

    def test_missing_file_is_false(self):
        with tempfile.TemporaryDirectory() as d:
            with patch.dict(os.environ, {'APPDATA': d}):
                self.assertFalse(sl.load_enabled())
                self.assertEqual(sl.load_config(), {'enable': False, 'only_pc_exe': True})

    def test_enable_true(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('{"enable": true}')
            with patch.dict(os.environ, {'APPDATA': d}):
                self.assertTrue(sl.load_enabled())
                self.assertTrue(sl.load_config()['only_pc_exe'])

    def test_only_pc_exe_false(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('{"enable": true, "only_pc_exe": false}')
            with patch.dict(os.environ, {'APPDATA': d}):
                cfg = sl.load_config()
                self.assertTrue(cfg['enable'])
                self.assertFalse(cfg['only_pc_exe'])

    def test_bad_json_is_false(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('not json {')
            with patch.dict(os.environ, {'APPDATA': d}):
                self.assertFalse(sl.load_enabled())

    def test_enable_false(self):
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('{"enable": false}')
            with patch.dict(os.environ, {'APPDATA': d}):
                self.assertFalse(sl.load_enabled())


class LocalPcExeTest(unittest.TestCase):
    """只有本地 PC 客户端才启用减特征层。"""

    @staticmethod
    def make_dm(preferred='pc', **flags):
        from types import SimpleNamespace
        dm = SimpleNamespace(
            get_preferred_device=lambda: preferred,
            stream_window_mode=False,
            phone_mirror_mode=False,
            phone_mirror_engine_mode=False,
            in_child_session=False,
        )
        for k, v in flags.items():
            setattr(dm, k, v)
        return dm

    def test_no_manager_is_false(self):
        self.assertFalse(sl.is_local_pc_exe(None))

    def test_local_pc_windows_is_true(self):
        dm = self.make_dm({'device': 'windows', 'imei': ''})
        self.assertTrue(sl.is_local_pc_exe(dm))

    def test_cloud_browser_is_false(self):
        dm = self.make_dm({'device': 'browser', 'imei': 'browser'})
        self.assertFalse(sl.is_local_pc_exe(dm))

    def test_phone_mirror_device_is_false(self):
        dm = self.make_dm({'device': 'windows', 'phone_mirror': True})
        self.assertFalse(sl.is_local_pc_exe(dm))

    def test_stream_window_mode_is_false(self):
        dm = self.make_dm({'device': 'windows'}, stream_window_mode=True)
        self.assertFalse(sl.is_local_pc_exe(dm))

    def test_phone_mirror_engine_mode_is_false(self):
        dm = self.make_dm({'device': 'windows'}, phone_mirror_engine_mode=True)
        self.assertFalse(sl.is_local_pc_exe(dm))

    def test_child_session_is_false(self):
        dm = self.make_dm({'device': 'windows'}, in_child_session=True)
        self.assertFalse(sl.is_local_pc_exe(dm))

    def test_no_device_ready_is_false(self):
        self.assertFalse(sl.is_local_pc_exe(self.make_dm(None)))

    def test_should_enable_respects_only_pc_exe(self):
        # enable=true, only_pc_exe=true, 但当前是云游戏 -> 不启用
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('{"enable": true}')
            with patch.dict(os.environ, {'APPDATA': d}):
                cloud = self.make_dm({'device': 'browser'})
                self.assertFalse(sl.should_enable(cloud))
                pc = self.make_dm({'device': 'windows'})
                self.assertTrue(sl.should_enable(pc))

    def test_should_enable_forced_all_devices(self):
        # only_pc_exe=false 时云游戏也允许(用户显式要求)
        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, 'ok-ww-custom'))
            with open(os.path.join(d, 'ok-ww-custom', 'stealth_lite.json'), 'w', encoding='utf-8') as f:
                f.write('{"enable": true, "only_pc_exe": false}')
            with patch.dict(os.environ, {'APPDATA': d}):
                cloud = self.make_dm({'device': 'browser'})
                self.assertTrue(sl.should_enable(cloud))


class QueryProcessNameTest(unittest.TestCase):

    def test_no_pid_returns_empty(self):
        self.assertEqual(sl.query_process_name(0), '')


if __name__ == '__main__':
    unittest.main()
