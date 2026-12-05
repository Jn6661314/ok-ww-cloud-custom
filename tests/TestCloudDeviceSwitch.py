"""切换到云游戏后又被后台刷新/设备下拉拉回手机投屏的回归测试。

场景：手机投屏(桌面端/内置引擎)开启时 preferred 常驻在 pc_* 投屏设备；
用户从设备下拉选「云游戏」后，start() 触发的 do_refresh() 仍按投屏模式
把 preferred 改回 pc_*，或者下拉在弹出期间被后台重排，activated 带的旧
下标按新列表反查到 pc_*。两种路径都会让云游戏浏览器刚起来就被关掉。
"""

import os
import sys
import unittest
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from ok.device.DeviceManager import DeviceManager  # noqa: E402
from ok.ui.qt.shell.connection import ConnectionPopover  # noqa: E402


def bare_manager(preferred, devices):
    """不走 __init__，只备齐 _ensure_preferred_phone_mirror 需要的属性。"""
    manager = object.__new__(DeviceManager)
    manager.config = {'preferred': preferred}
    manager.device_dict = devices
    manager.phone_mirror_engine_mode = False
    manager.get_preferred_device = lambda: devices.get(manager.config.get('preferred'))
    return manager


def mirror_device(imei='pc_phone_mirror_desktop'):
    return {'imei': imei, 'device': 'windows', 'phone_mirror': True}


class RefreshKeepsCloudTest(unittest.TestCase):

    def test_browser_device_is_not_pulled_back_to_mirror(self):
        browser = {'imei': 'browser', 'device': 'browser'}
        manager = bare_manager('browser', {'browser': browser,
                                           'pc_phone_mirror_desktop': mirror_device()})
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'browser',
                         '用户切到云游戏后, 后台刷新不能改回投屏设备')

    def test_engine_mode_also_keeps_cloud_device(self):
        browser = {'imei': 'browser', 'device': 'browser'}
        manager = bare_manager('browser', {'browser': browser,
                                           'pc_phone_mirror': mirror_device('pc_phone_mirror')})
        manager.phone_mirror_engine_mode = True
        manager._cloud_device_selected = True
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'browser')

    def test_mirror_device_is_still_restored_when_preferred_is_gone(self):
        # 没切云游戏时, 投屏设备列表刷新后仍要自动修回 preferred,
        # 否则任务侧 is_adb() 会退回 PC 分支, 手填安卓编队失效。
        manager = bare_manager('pc_missing', {'pc_phone_mirror_desktop': mirror_device()})
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'pc_phone_mirror_desktop')

    def test_other_invalid_preferred_still_restores(self):
        manager = bare_manager('pc', {'pc': {'imei': 'pc', 'device': 'windows'},
                                      'pc_phone_mirror_desktop': mirror_device()})
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'pc_phone_mirror_desktop')

    def test_startup_stale_browser_is_repaired_when_mirror_mode_active(self):
        """启动时配置仍是投屏, 只剩上次会话留下的 preferred=browser。

        日志 2026-12-06 00:16:31: 投屏窗口在线, 但刷新被旧 browser 守卫挡住,
        必须手动切一次云再切回。这里必须直接纠正到投屏设备。
        """
        browser = {'imei': 'browser', 'device': 'browser'}
        manager = bare_manager('browser', {'browser': browser,
                                           'pc_phone_mirror_desktop': mirror_device()})
        manager.phone_mirror_mode = True
        manager.stream_window_mode = True
        manager._cloud_device_selected = False
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'pc_phone_mirror_desktop',
                         '旧会话残留的 browser 不该挡住本次投屏刷新')

    def test_explicit_cloud_selection_still_keeps_browser(self):
        """只有本次会话明确选过云游戏, 后台刷新才保留 browser。"""
        browser = {'imei': 'browser', 'device': 'browser'}
        manager = bare_manager('browser', {'browser': browser,
                                           'pc_phone_mirror_desktop': mirror_device()})
        manager.phone_mirror_mode = True
        manager.stream_window_mode = True
        manager._cloud_device_selected = True
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'browser')

    def test_set_preferred_device_marks_explicit_cloud_choice(self):
        """下拉/云启动显式选 browser 会立标记; 选回投屏会清掉。"""
        browser = {'imei': 'browser', 'device': 'browser'}
        manager = bare_manager('pc_phone_mirror_desktop',
                               {'browser': browser,
                                'pc_phone_mirror_desktop': mirror_device()})
        manager.phone_mirror_mode = True
        manager.stream_window_mode = True
        with patch.object(manager, 'start'):
            manager.set_preferred_device('browser')
        self.assertTrue(manager._cloud_device_selected)
        manager._ensure_preferred_phone_mirror()
        self.assertEqual(manager.config['preferred'], 'browser')

        with patch.object(manager, 'start'):
            manager.set_preferred_device('pc_phone_mirror_desktop')
        self.assertFalse(manager._cloud_device_selected)


class ComboSelectionTest(unittest.TestCase):

    def test_uses_imei_bound_to_the_clicked_row(self):
        # 下拉打开时后台刷新换了顺序: _devices[1] 已经是投屏设备,
        # 但用户点的是当时显示「云游戏」那一行, itemData 仍是 browser。
        popover = Mock()
        popover._devices = [{'imei': 'pc_phone_mirror_desktop'}, {'imei': 'browser'}]
        popover.window_combo = Mock()
        popover.window_combo.itemData.return_value = 'browser'
        popover._refresh_device_state = Mock()
        popover.changed = Mock()

        with patch('ok.og') as og:
            ConnectionPopover._on_window_picked(popover, 1)

        og.device_manager.set_preferred_device.assert_called_once_with('browser')
        popover.window_combo.itemData.assert_called_once()
        popover.changed.emit.assert_called_once()

    def test_falls_back_to_index_without_item_data(self):
        popover = Mock()
        popover._devices = [{'imei': 'pc'}, {'imei': 'browser'}]
        popover.window_combo = Mock()
        popover.window_combo.itemData.return_value = None
        popover._refresh_device_state = Mock()
        popover.changed = Mock()

        with patch('ok.og') as og:
            ConnectionPopover._on_window_picked(popover, 1)

        og.device_manager.set_preferred_device.assert_called_once_with(index=1)


if __name__ == '__main__':
    unittest.main()
