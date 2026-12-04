"""桌面端模式统一由「远程串流」接管, 手机投屏 Enable 不再当第二个开关。

以前桌面端模式要在「手机投屏」勾 Enable, 又在「远程串流」开 NectarLink
手机投屏 —— 两处开关互相打架, 旧配置里勾过 Enable 的用户还会绕过远程串流
的开关。现在桌面端只认远程串流, 手机投屏这边只负责清掉残留的内置引擎状态。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src import globals as app_globals  # noqa: E402


class DesktopModeStreamControlTest(unittest.TestCase):

    @staticmethod
    def _fake_globals():
        # 绕过 __init__, 否则会连带执行 _apply_stream_window / _apply_phone_mirror。
        return app_globals.Globals.__new__(app_globals.Globals)

    @staticmethod
    def _fake_og(option, manager):
        return SimpleNamespace(
            device_manager=manager,
            global_config=SimpleNamespace(get_config=lambda name: option),
        )

    def test_desktop_mode_ignores_phone_mirror_enable(self):
        """旧配置里桌面端勾过 Enable=True, 也不能从手机投屏这边启动。"""
        task = self._fake_globals()
        option = {'Enable': True, '模式': '桌面端'}
        manager = SimpleNamespace(set_phone_mirror_engine=Mock())
        with patch.object(app_globals, 'og', self._fake_og(option, manager)), \
                patch.object(task, '_apply_phone_mirror_engine',
                             side_effect=AssertionError('桌面端不该启动内置引擎')):
            self.assertFalse(task._apply_phone_mirror())
        manager.set_phone_mirror_engine.assert_called_once_with(None)

    def test_engine_mode_still_uses_enable(self):
        """内置引擎仍由手机投屏自己的 Enable 控制。"""
        task = self._fake_globals()
        option = {'Enable': True, '模式': '内置引擎'}
        manager = SimpleNamespace(set_phone_mirror_engine=Mock())
        with patch.object(app_globals, 'og', self._fake_og(option, manager)), \
                patch.object(task, '_apply_phone_mirror_engine', return_value=True) as apply:
            self.assertTrue(task._apply_phone_mirror())
        apply.assert_called_once()

    def test_engine_mode_disabled_does_not_start(self):
        task = self._fake_globals()
        option = {'Enable': False, '模式': '内置引擎'}
        manager = SimpleNamespace(set_phone_mirror_engine=Mock())
        with patch.object(app_globals, 'og', self._fake_og(option, manager)), \
                patch.object(task, '_apply_phone_mirror_engine',
                             side_effect=AssertionError('Enable=False 不该启动')):
            self.assertFalse(task._apply_phone_mirror())

    def test_no_second_desktop_entry_point(self):
        self.assertFalse(hasattr(app_globals.Globals, '_apply_phone_mirror_desktop'),
                         '桌面端已统一走远程串流, 不应再留第二个启用入口')


if __name__ == '__main__':
    unittest.main()
