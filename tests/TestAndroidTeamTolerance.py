"""手机投屏低清画面下编队识别容差的回归测试。"""

import os
import sys
import unittest
from types import SimpleNamespace

WORK = os.environ.get('OKWW_WORK', r"C:/Users/Jn/AppData/Local/ok-ww/data/apps/ok-ww/working")
os.chdir(WORK)
sys.path.insert(0, WORK)

from src.task.BaseWWTask import BaseWWTask  # noqa: E402


def matched(name, confidence):
    return SimpleNamespace(name=name, confidence=confidence)


class FakeLowResTask(BaseWWTask):
    """模拟低清投屏: 0.72 阈值只认出一个头像, 放宽后才认出两个。"""

    def __init__(self, recognize_two=True):
        self.recognize_two = recognize_two
        self._android_detect_last_error = ''

    def log_debug(self, message):
        pass

    def android_team_bar_snapshot(self, scale=None, slot_y=None, center_x_ratio=None):
        return object(), [0, 1, 2]

    def find_best_match_in_box_with_frame(self, box, to_find, threshold, frame,
                                          use_gray_scale=False, canny_lower=0,
                                          canny_higher=0, limit=1):
        if box == 0:
            return [matched('Cartethyia', 0.74 if threshold >= 0.72 else 0.68)]
        if self.recognize_two and box == 1:
            return [matched('Mornye', 0.66)] if threshold < 0.72 else []
        return []


class AndroidTeamToleranceTest(unittest.TestCase):

    def test_falls_back_to_lower_threshold_and_keeps_two_portraits(self):
        task = FakeLowResTask()
        found = task._android_visible_team_portraits()
        self.assertEqual(found, ('Cartethyia', 'Mornye', None))
        self.assertEqual(task._android_detect_last_error, '')

    def test_reports_failure_instead_of_guessing(self):
        task = FakeLowResTask(recognize_two=False)
        self.assertIsNone(task._android_visible_team_portraits())
        self.assertIn('置信度太低', task._android_detect_last_error)


if __name__ == '__main__':
    unittest.main()
