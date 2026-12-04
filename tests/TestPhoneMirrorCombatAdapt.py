"""手机投屏低清画面战斗适配的回归测试 (v1.8.38)。

覆盖这一批修复:
  - 协奏环颜色容差 + 满环按比例判定 (治高频横跳/不放大招)
  - 无 intro 时最小驻留时间 (止血高频切人)
  - 回路/技能图标白像素放宽 (治不按角色特性放重击/技能亮了不按)
  - f_break 投屏阈值与 OCR 正则 (治惩戒不按)
  - 任务栏 OCR 投屏可用 + 判脱战保护 (治紫色残响未完成停战)
  - BaseChar 大招送达判定 (治 clicked liberation but no effect)

注意: 这些测试通过 restore 后的 working 目录运行 (chdir + sys.path),
确保测到的是部署后的代码。
"""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src.task.BaseCombatTask import (  # noqa: E402
    PHONE_MIRROR_CON_TOLERANCE, PHONE_MIRROR_CON_FULL_RATIO,
    PHONE_MIRROR_MIN_SWITCH_DWELL, PHONE_MIRROR_LIB_ANIM_WAIT,
    BaseCombatTask, cloud_con_tolerance, _is_phone_mirror,
)
from src.task.BaseWWTask import (  # noqa: E402
    TASK_PROGRESS_BOX, PHONE_MIRROR_TASK_PROGRESS_BOX, BaseWWTask,
)


class ConToleranceTest(unittest.TestCase):

    def test_phone_mirror_returns_tolerance(self):
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=True),
                               is_browser=Mock(return_value=False),
                               executor=object())
        self.assertEqual(cloud_con_tolerance(task), PHONE_MIRROR_CON_TOLERANCE)

    def test_browser_still_uses_cloud_tolerance(self):
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=False),
                               is_browser=Mock(return_value=True),
                               executor=object())
        from src.task.BaseCombatTask import CLOUD_CON_COLOR_TOLERANCE
        self.assertEqual(cloud_con_tolerance(task), CLOUD_CON_COLOR_TOLERANCE)

    def test_pc_returns_zero(self):
        task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=False),
                               is_browser=Mock(return_value=False),
                               executor=object())
        self.assertEqual(cloud_con_tolerance(task), 0)

    def test_measure_con_arc_full_ratio(self):
        """投屏下 90% 覆盖即判满环, PC 仍需 100%。"""
        import numpy as np
        task = object.__new__(BaseCombatTask)
        # 造一张整圈元素色的假图 (HSV 落在第一个 con hue 附近)
        h, w = 60, 60
        yy, xx = np.mgrid[0:h, 0:w]
        cy, cx = (h - 1) / 2, (w - 1) / 2
        dist = np.hypot(yy - cy, xx - cx)
        band = (dist >= h * 0.35119) & (dist <= h * 0.42261 + 1)
        img = np.zeros((h, w, 3), dtype=np.uint8)
        # 用 con_colors[0] 的中心 BGR
        from src.task.BaseCombatTask import con_colors
        c = con_colors[0]
        bgr = np.array([sum(c['b']) // 2, sum(c['g']) // 2, sum(c['r']) // 2], dtype=np.uint8)
        img[band] = bgr
        # 挖掉连续 5/72 的缺口 (~7%), 高于 90% 阈值但确实不是整圈。
        # 连续 5 段不会被单 bin 桥接逻辑补上。
        angles = (np.degrees(np.arctan2(xx - cx, cy - yy)) + 360) % 360
        gap = angles > 345
        img[band & gap] = 0
        self.assertEqual(task.measure_con_arc(img, 0, tolerance=0, full_ratio=PHONE_MIRROR_CON_FULL_RATIO), 1)
        # PC 模式 (full_ratio=1.0) 不足整圈, 不能判满
        self.assertLess(task.measure_con_arc(img, 0, tolerance=0, full_ratio=1.0), 1)


class SwitchDwellTest(unittest.TestCase):

    def test_switch_next_char_respects_dwell_when_no_intro(self):
        task = object.__new__(BaseCombatTask)
        task.touch = SimpleNamespace(is_phone_mirror=True)
        task.update_lib_portrait_icon = Mock()
        import time as _time
        cur = SimpleNamespace(get_current_con=Mock(return_value=0),
                              last_switch_in_time=_time.time(),  # 刚上场
                              continues_normal_attack=Mock(),
                              __str__=lambda self: 'cur')
        task._choose_switch_target = Mock()
        task.switch_next_char(cur)
        cur.continues_normal_attack.assert_called_once()
        task._choose_switch_target.assert_not_called()

    def test_intro_bypasses_dwell(self):
        """有 intro 时不受驻留限制, 直接进入选人流程 (守卫不拦截)。"""
        task = object.__new__(BaseCombatTask)
        task.touch = SimpleNamespace(is_phone_mirror=True)
        task.update_lib_portrait_icon = Mock()
        import time as _time
        cur = SimpleNamespace(last_switch_in_time=_time.time(),
                              continues_normal_attack=Mock(),
                              __str__=lambda self: 'cur')

        class _Stop(Exception):
            pass

        # 用哨兵异常在"进入选人"处中断, 证明守卫没把这次切人挡掉。
        task._choose_switch_target = Mock(side_effect=_Stop)
        with self.assertRaises(_Stop):
            task.switch_next_char(cur, free_intro=True)
        cur.continues_normal_attack.assert_not_called()
        task._choose_switch_target.assert_called_once()


class ForteTest(unittest.TestCase):

    def test_forte_find_threshold_lowered_on_phone_mirror(self):
        task = object.__new__(BaseCombatTask)
        task.touch = SimpleNamespace(is_phone_mirror=True)
        task.find_one = Mock(return_value=None)
        task.find_mouse_forte()
        self.assertEqual(task.find_one.call_args.kwargs['threshold'], 0.48)

    def test_forte_find_threshold_unchanged_on_pc(self):
        task = object.__new__(BaseCombatTask)
        task.touch = SimpleNamespace(is_phone_mirror=False)
        task.find_one = Mock(return_value=None)
        task.find_mouse_forte()
        self.assertEqual(task.find_one.call_args.kwargs['threshold'], 0.6)


class FBreakTest(unittest.TestCase):
    """截图里那个"金环 + 白色箭头"提示就是谐振破坏提示。"""

    def test_ocr_regex_covers_common_wording(self):
        from src.combat.CombatCheck import ANDROID_BREAK_OCR_RE
        for text in ('谐振破坏', '破坏', '处决', '斩杀'):
            self.assertIsNotNone(ANDROID_BREAK_OCR_RE.search(text), text)

    def test_phone_mirror_uses_lower_template_threshold(self):
        from src.combat.CombatCheck import (PHONE_MIRROR_BREAK_FULL_THRESHOLD,
                                            ANDROID_BREAK_FULL_THRESHOLD, CombatCheck)
        self.assertLess(PHONE_MIRROR_BREAK_FULL_THRESHOLD, ANDROID_BREAK_FULL_THRESHOLD)
        task = object.__new__(CombatCheck)
        task.touch = SimpleNamespace(is_phone_mirror=True)
        task.can_break = False
        task._in_liberation = False
        task.last_break_check_time = 0
        task.find_one = Mock(return_value=None)
        task.box_of_screen = Mock(return_value='break_ocr_box')
        task.ocr = Mock(return_value=None)
        task._android_check_f_break()
        self.assertEqual(task.find_one.call_args.kwargs['threshold'],
                         PHONE_MIRROR_BREAK_FULL_THRESHOLD)


class TaskProgressPhoneMirrorTest(unittest.TestCase):

    def test_phone_mirror_reads_task_progress(self):
        task = object.__new__(BaseWWTask)
        task.touch = SimpleNamespace(is_phone_mirror=True)
        task.is_browser = Mock(return_value=False)
        task._task_progress_checked_at = 0
        task.box_of_screen = Mock(return_value='task_box')
        task.ocr = Mock(return_value=[SimpleNamespace(name='清理残象 2/3')])
        self.assertEqual(task.get_task_progress(force=True), (2, 3))
        self.assertEqual(task.box_of_screen.call_args[0][:4], PHONE_MIRROR_TASK_PROGRESS_BOX)

    def test_pc_does_not_read_task_progress(self):
        task = object.__new__(BaseWWTask)
        task.touch = SimpleNamespace(is_phone_mirror=False)
        task.is_browser = Mock(return_value=False)
        self.assertIsNone(task.get_task_progress(force=True))

    def test_phone_mirror_box_differs_from_cloud(self):
        self.assertNotEqual(TASK_PROGRESS_BOX, PHONE_MIRROR_TASK_PROGRESS_BOX)


class BaseCharAdaptTest(unittest.TestCase):
    """BaseChar 现在是定制覆盖文件, 直接测部署后的版本。"""

    def test_resonance_available_uses_color_on_phone_mirror(self):
        from src.char.BaseChar import BaseChar
        char = object.__new__(BaseChar)
        char.task = SimpleNamespace(touch=SimpleNamespace(is_phone_mirror=True))
        char.available = Mock(return_value=True)
        char.is_current_char = True
        self.assertTrue(char.resonance_available())
        self.assertEqual(char.available.call_args.kwargs,
                         {'check_color': True, 'check_cd': True})

    def test_send_liberation_key_returns_result(self):
        from src.char.BaseChar import BaseChar
        char = object.__new__(BaseChar)
        char.task = SimpleNamespace(send_key=Mock(return_value=False),
                                    get_liberation_key=Mock(return_value='r'))
        char._liberation_available = True
        result = char.send_liberation_key()
        self.assertFalse(result)
        self.assertFalse(char._liberation_available)

    def test_forte_threshold_lowered_on_phone_mirror(self):
        from src.char.BaseChar import BaseChar, PHONE_MIRROR_FORTE_THRESHOLD
        char = object.__new__(BaseChar)
        char.task = SimpleNamespace(
            touch=SimpleNamespace(is_phone_mirror=True),
            box_of_screen_scaled=Mock(return_value=SimpleNamespace(
                crop_frame=Mock(), confidence=0)),
            calculate_color_percentage=Mock(return_value=0.06),
            draw_boxes=Mock(),
        )
        self.assertTrue(char.is_forte_full())
        self.assertLess(PHONE_MIRROR_FORTE_THRESHOLD, 0.08)


if __name__ == '__main__':
    unittest.main()
