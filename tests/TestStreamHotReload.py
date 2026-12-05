"""远程串流配置热更新: 改完立即生效, 不用重启 ok-ww。

以前配置只在 Globals.__init__ 读一次, 且 set_stream_window 只有"开"没有
"关" —— 关掉远控串流开关必须重启才能恢复 PC 客户端。现在:
  * DeviceManager.set_stream_window 首次开启时存快照, disable_stream_window 恢复;
  * stream_window.sync_stream_window 按开关决定应用或恢复;
  * Globals.reapply_device_config 重新应用并刷新设备下拉;
  * 配置编辑器写回相关键时触发 reapply。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from ok.device.DeviceManager import DeviceManager  # noqa: E402
from src import globals as app_globals  # noqa: E402
from src import stream_window  # noqa: E402
from ok.ui.qt.tasks import config_editors  # noqa: E402


class StreamWindowBackupTest(unittest.TestCase):
    """DeviceManager 的快照保存/恢复。"""

    @staticmethod
    def fake_manager():
        mgr = DeviceManagerStub.__new__(DeviceManagerStub)
        mgr.windows_capture_config = {
            'exe': ['Wuthering Waves.exe'], 'title': 'Wuthering',
            'hwnd_class': 'UnrealWindow', 'top_hwnd_class': 'Login',
        }
        mgr.win_interaction_class = 'OriginalInteraction'
        mgr.config = {'interaction': 'PostMessage'}
        mgr.hwnd_window = SimpleNamespace(
            title='Wuthering', exe_names=['Wuthering Waves.exe'],
            frame_width=0, frame_height=0, player_id=-1,
            hwnd_class='UnrealWindow', top_hwnd_class='Login',
            try_resize_to='resize_original',
            update_window=Mock(),
        )
        mgr.stream_window_mode = False
        mgr.phone_mirror_mode = False
        mgr._stream_window_backup = None
        return mgr

    def test_backup_saved_on_first_enable_only(self):
        mgr = self.fake_manager()
        # 用真实方法(只走快照捕获部分, 其余依赖 stub 属性)
        backup = DeviceManager._capture_stream_window_backup(mgr)
        self.assertEqual(backup['capture']['exe'], ['Wuthering Waves.exe'])
        self.assertEqual(backup['capture']['title'], 'Wuthering')
        self.assertEqual(backup['win_interaction_class'], 'OriginalInteraction')
        self.assertEqual(backup['interaction'], 'PostMessage')
        self.assertEqual(backup['window_args'][0], 'Wuthering')
        self.assertEqual(backup['try_resize_to'], 'resize_original')

    def test_disable_restores_everything(self):
        mgr = self.fake_manager()
        mgr._stream_window_backup = DeviceManager._capture_stream_window_backup(mgr)
        # 模拟远控串流已改写配置
        mgr.windows_capture_config.update({'exe': None, 'title': None,
                                           'hwnd_class': None, 'top_hwnd_class': None})
        mgr.win_interaction_class = 'Pynput'
        mgr.config['interaction'] = 'Pynput'
        mgr.hwnd_window.try_resize_to = 'noop'
        mgr.stream_window_mode = True
        mgr.phone_mirror_mode = True

        changed = DeviceManager.disable_stream_window(mgr)

        self.assertTrue(changed)
        self.assertEqual(mgr.windows_capture_config['exe'], ['Wuthering Waves.exe'])
        self.assertEqual(mgr.windows_capture_config['title'], 'Wuthering')
        self.assertEqual(mgr.win_interaction_class, 'OriginalInteraction')
        self.assertEqual(mgr.config['interaction'], 'PostMessage')
        self.assertEqual(mgr.hwnd_window.try_resize_to, 'resize_original')
        mgr.hwnd_window.update_window.assert_called_once()
        self.assertFalse(mgr.stream_window_mode)
        self.assertFalse(mgr.phone_mirror_mode)
        self.assertIsNone(mgr._stream_window_backup)

    def test_disable_noop_when_never_enabled(self):
        mgr = self.fake_manager()
        self.assertFalse(DeviceManager.disable_stream_window(mgr))


class DeviceManagerStub:
    """承载 DeviceManager 方法的轻量对象, 绕开真实 __init__ 的窗口枚举。"""
    pass


class SyncStreamWindowTest(unittest.TestCase):
    """sync_stream_window 按开关决定应用或恢复。"""

    def test_disabled_calls_disable(self):
        mgr = SimpleNamespace(disable_stream_window=Mock(return_value=True))
        cfg = SimpleNamespace(get_config=lambda name: {'远控串流Enable': False})
        self.assertTrue(stream_window.sync_stream_window(cfg, mgr))
        mgr.disable_stream_window.assert_called_once()

    def test_disabled_noop_when_no_method(self):
        mgr = SimpleNamespace()  # 旧框架版本无 disable_stream_window
        cfg = SimpleNamespace(get_config=lambda name: {'远控串流Enable': False})
        self.assertFalse(stream_window.sync_stream_window(cfg, mgr))

    def test_enabled_calls_apply(self):
        mgr = SimpleNamespace(set_stream_window=Mock(return_value=True),
                              hwnd_window=None)
        cfg = SimpleNamespace(get_config=lambda name: {
            '远控串流Enable': True, 'Preset': 'Manual', 'Window Title': 'ToDesk'})
        with patch.object(stream_window, 'apply_stream_window', return_value=True) as apply:
            self.assertTrue(stream_window.sync_stream_window(cfg, mgr))
        apply.assert_called_once()

    def test_none_config_disables(self):
        mgr = SimpleNamespace(disable_stream_window=Mock(return_value=False))
        self.assertFalse(stream_window.sync_stream_window(None, mgr))
        mgr.disable_stream_window.assert_called_once()


class ReapplyDeviceConfigTest(unittest.TestCase):
    """Globals.reapply_device_config 编排。"""

    @staticmethod
    def fake_globals():
        return app_globals.Globals.__new__(app_globals.Globals)

    def test_reapply_syncs_and_refreshes(self):
        task = self.fake_globals()
        mgr = SimpleNamespace(refresh=Mock(), phone_mirror_mode=False)
        with patch.object(app_globals, 'og', SimpleNamespace(
                device_manager=mgr, global_config=SimpleNamespace())), \
                patch('src.stream_window.sync_stream_window', return_value=True), \
                patch.object(task, '_apply_phone_mirror', return_value=False):
            self.assertTrue(task.reapply_device_config())
        mgr.refresh.assert_called_once()

    def test_reapply_no_change_no_refresh(self):
        task = self.fake_globals()
        mgr = SimpleNamespace(refresh=Mock(), phone_mirror_mode=False)
        with patch.object(app_globals, 'og', SimpleNamespace(
                device_manager=mgr, global_config=SimpleNamespace())), \
                patch('src.stream_window.sync_stream_window', return_value=False), \
                patch.object(task, '_apply_phone_mirror', return_value=False):
            self.assertFalse(task.reapply_device_config())
        mgr.refresh.assert_not_called()

    def test_reapply_without_manager(self):
        task = self.fake_globals()
        with patch.object(app_globals, 'og', SimpleNamespace(device_manager=None)):
            self.assertFalse(task.reapply_device_config())


class ConfigEditorHookTest(unittest.TestCase):
    """配置编辑器只对该页相关键触发热更新。"""

    def test_device_keys_trigger(self):
        cfg = {'远控串流Enable': False, '模式': '内置引擎'}
        with patch.object(config_editors, 'og', SimpleNamespace(
                my_app=SimpleNamespace(reapply_device_config=Mock(return_value=True)))):
            self.assertTrue(config_editors.notify_device_config_changed(cfg, '远控串流Enable'))
            self.assertTrue(config_editors.notify_device_config_changed(cfg, 'Preset'))
            self.assertTrue(config_editors.notify_device_config_changed(cfg, '模式'))

    def test_team_keys_do_not_trigger(self):
        cfg = {'远控串流Enable': False, '模式': '内置引擎'}
        with patch.object(config_editors, 'og', SimpleNamespace(
                my_app=SimpleNamespace(reapply_device_config=Mock(
                    side_effect=AssertionError('编队键不该触发设备切换'))))):
            self.assertFalse(config_editors.notify_device_config_changed(cfg, 'MuMu 编队角色1'))

    def test_other_config_not_trigger(self):
        cfg = {'Enable': True}  # 别的配置页也有 Enable
        with patch.object(config_editors, 'og', SimpleNamespace(
                my_app=SimpleNamespace(reapply_device_config=Mock(
                    side_effect=AssertionError('别的配置不该触发'))))):
            self.assertFalse(config_editors.notify_device_config_changed(cfg, 'Enable'))


if __name__ == '__main__':
    unittest.main()
