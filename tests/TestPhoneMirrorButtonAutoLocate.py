"""手机投屏右下角按钮自动定位。

实机截图(NectarLink 1321x629)上普攻/技能/大招/声骸/跳跃都是白色图标 +
深色圆盘, 位置固定但图标因角色而变。这里用合成帧验证「按相对位置分类」
而不是写死像素; 同时验证不会覆盖用户手工校准, 以及普攻坐标走键位表。
"""

import os
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

WORK = os.environ.get('OKWW_WORK', r'C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working')
CUSTOM = os.environ.get('OKWW_CUSTOM', os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.chdir(WORK)
for path in (WORK, CUSTOM):
    if path not in sys.path:
        sys.path.insert(0, path)

from src import phone_mirror_button_detect as detect  # noqa: E402
from src import phone_mirror_keymap as keymap  # noqa: E402
from src import phone_mirror_keymap_ui as keymap_ui  # noqa: E402
from src.task.BaseWWTask import BaseWWTask  # noqa: E402


W, H = 1321, 629
BUTTONS = {
    'attack': (0.802, 0.774, 28),
    'q': (0.736, 0.722, 20),
    'r': (0.686, 0.798, 20),
    'e': (0.736, 0.870, 15),
    'space': (0.870, 0.707, 22),
    # 右侧靠下的是闪避/奔跑, 不能被误认成跳跃。
    'dodge': (0.875, 0.865, 20),
}


def make_frame():
    frame = np.full((H, W, 3), 42, dtype=np.uint8)
    for kind, (xr, yr, radius) in BUTTONS.items():
        x, y = int(xr * W), int(yr * H)
        cv2.circle(frame, (x, y), radius, (255, 255, 255), -1, cv2.LINE_AA)
        if kind == 'r':
            # 共鸣解放外圈的橙/红能量环。
            cv2.circle(frame, (x, y), int(radius * 1.6), (0, 90, 255), 6, cv2.LINE_AA)
    return frame


class AutoLocateTest(unittest.TestCase):

    def test_detects_white_control_icons(self):
        candidates = detect.detect_button_candidates(make_frame())
        self.assertGreaterEqual(len(candidates), 6)
        centers = [(round(c.x / W, 2), round(c.y / H, 2)) for c in candidates]
        for key in ('attack', 'q', 'r', 'e', 'space'):
            xr, yr, _ = BUTTONS[key]
            self.assertTrue(any(abs(cx - xr) < 0.02 and abs(cy - yr) < 0.02
                                for cx, cy in centers), f'{key} 没被识别: {centers}')

    def test_maps_all_combat_buttons_by_relative_position(self):
        result = detect.suggest_keymap(make_frame())
        self.assertEqual(set(result.mapping), {'attack', 'q', 'r', 'e', 'space'})
        for key, (xr, yr, _) in BUTTONS.items():
            if key not in result.mapping:
                continue
            x, y = result.mapping[key]
            self.assertAlmostEqual(x, xr, delta=0.02, msg=key)
            self.assertAlmostEqual(y, yr, delta=0.02, msg=key)
        # 跳跃必须取右上那个，不是右下的闪避/奔跑。
        self.assertLess(result.mapping['space'][1], BUTTONS['attack'][1])

    def test_never_overwrites_manual_calibration(self):
        existing = {'attack': (0.11, 0.22), 'r': (0.33, 0.44)}
        result = detect.suggest_keymap(make_frame(), existing=existing)
        self.assertNotIn('attack', result.mapping)
        self.assertNotIn('r', result.mapping)
        self.assertIn('e', result.mapping)

    def test_overwrite_is_explicit(self):
        existing = {'attack': (0.11, 0.22)}
        result = detect.suggest_keymap(make_frame(), existing=existing, overwrite=True)
        self.assertAlmostEqual(result.mapping['attack'][0], BUTTONS['attack'][0], delta=0.02)

    def test_no_frame_is_not_an_error(self):
        result = detect.suggest_keymap(None)
        self.assertEqual(result.mapping, {})
        self.assertTrue(result.reasons)

    def test_annotate_does_not_mutate_frame(self):
        frame = make_frame()
        before = frame.copy()
        result = detect.suggest_keymap(frame)
        drawn = detect.annotate(frame, result)
        self.assertTrue(np.array_equal(frame, before))
        self.assertFalse(np.array_equal(drawn, before))

    def test_calibration_ui_exposes_auto_locate(self):
        self.assertIn('attack', dict(keymap.CALIBRATION_KEYS))
        dialog_class = keymap_ui._build_dialog_class()
        self.assertTrue(hasattr(dialog_class, '_auto_locate'))

    def test_attack_click_uses_calibrated_point(self):
        class Dummy:
            TOUCH_ATTACK_BUTTON = (0.80, 0.775)

            def width_of_screen(self, ratio):
                return int(ratio * 1000)

            def height_of_screen(self, ratio):
                return int(ratio * 500)

        with patch('src.phone_mirror_keymap.lookup', return_value=(0.7, 0.8)):
            self.assertEqual(BaseWWTask._adb_attack_xy(Dummy()), (700, 400))
        with patch('src.phone_mirror_keymap.lookup', return_value=None):
            self.assertEqual(BaseWWTask._adb_attack_xy(Dummy()), (800, 387))


if __name__ == '__main__':
    unittest.main()
