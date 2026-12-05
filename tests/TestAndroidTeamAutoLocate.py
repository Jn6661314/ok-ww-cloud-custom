"""自动定位队伍栏头像槽位: 不依赖硬编码坐标, 换手机也能用。

思路: 在队伍栏区域对每个角色模板做匹配, 命中 Box(带 x/y) 按 y 聚类成槽位。
"""
import unittest
from types import MethodType
import numpy as np

import src.task.BaseWWTask as bwt


class _Box:
    def __init__(self, x, y, w, h, confidence, name):
        self.x, self.y, self.width, self.height = x, y, w, h
        self.confidence, self.name = confidence, name

    @property
    def center_x(self):
        return self.x + self.width / 2

    @property
    def center_y(self):
        return self.y + self.height / 2


class AutoLocateTest(unittest.TestCase):
    """用 mock 的 find_one 模拟不同手机上的头像位置, 验证自动定位。"""

    def _task(self, hits):
        task = type('T', (), {})()
        task.frame = np.zeros((1080, 2268, 3), dtype=np.uint8)
        task._android_detect_last_error = ''
        task.log_debug = lambda m: None
        # hits: name -> (cx, cy, conf)
        def fake_find_one(name, box=None, threshold=0, frame=None, **kw):
            if name not in hits:
                return None
            cx, cy, conf = hits[name]
            return _Box(cx - 20, cy - 20, 40, 40, conf, name)
        task.find_one = fake_find_one
        # auto_locate 内部要取帧 + 构造搜索 canvas
        task._android_detect_frame = lambda: task.frame
        task.android_team_bar_snapshot = lambda scale=None, slot_y=None, center_x_ratio=None: (task.frame, [])
        task.android_team_bar_auto_locate = MethodType(
            bwt.BaseWWTask.android_team_bar_auto_locate, task)
        return task

    def test_cluster_two_avatars_different_phone(self):
        # 换了一台手机, 头像在 x=1500, y=300/430 (跟标定完全不同)
        task = self._task({
            'char_chixia': (2000, 300, 0.80),
            'char_baizhi': (2000, 430, 0.78),
            'char_rover': (2000, 305, 0.60),  # 同一槽位的低分重复, 应被聚类合并
        })
        slots = task.android_team_bar_auto_locate()
        self.assertIsNotNone(slots)
        self.assertEqual(len(slots), 2)
        # 每槽位取最高分角色
        self.assertEqual(slots[0][2], 'char_chixia')
        self.assertEqual(slots[1][2], 'char_baizhi')
        # 槽位中心 y 应接近真实头像
        self.assertAlmostEqual(slots[0][1], 302, delta=8)
        self.assertAlmostEqual(slots[1][1], 430, delta=8)

    def test_three_avatars_after_switch(self):
        # 切人后第三个头像出现
        task = self._task({
            'char_chixia': (2050, 210, 0.82),
            'char_baizhi': (2050, 320, 0.79),
            'char_yuanwu': (2050, 440, 0.77),
        })
        slots = task.android_team_bar_auto_locate()
        self.assertEqual(len(slots), 3)
        self.assertEqual([s[2] for s in slots], ['char_chixia', 'char_baizhi', 'char_yuanwu'])

    def test_ignores_left_side_false_positive(self):
        # 左侧任务图标被误匹配, 应过滤掉(只认右侧队伍栏)
        task = self._task({
            'char_chixia': (2050, 210, 0.80),
            'char_baizhi': (2050, 320, 0.78),
            'char_rover': (300, 250, 0.90),  # 左侧高分误匹配
        })
        slots = task.android_team_bar_auto_locate()
        self.assertEqual(len(slots), 2)
        self.assertTrue(all(s[0] > 1800 for s in slots))

    def test_too_few_returns_none(self):
        task = self._task({'char_chixia': (1600, 200, 0.80)})
        self.assertIsNone(task.android_team_bar_auto_locate())

    def test_min_confidence_threshold(self):
        # 低置信误匹配不应算头像
        task = self._task({
            'char_chixia': (2050, 210, 0.40),
            'char_baizhi': (2050, 320, 0.38),
        })
        self.assertIsNone(task.android_team_bar_auto_locate())


if __name__ == '__main__':
    unittest.main()
