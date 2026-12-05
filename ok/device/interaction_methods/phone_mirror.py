"""手机投屏(内置引擎)的输入: 点击/滑动/按键直接变成手机上的触点。

投屏模式不再走真实鼠标(Pynput), 而是把坐标换算成手机屏幕比例后直接发给
投屏内核, 由内核转成手机上的触点事件。好处:
  * 不需要投屏窗口在前台, 也不会有鼠标飘到别的窗口上;
  * 坐标按手机画面本身换算, 不受窗口位置/黑边/缩放影响;
  * 长按和滑动都能表达(触点的按下/移动/抬起)。
"""

import time

from ok.device.capture_methods.phone_mirror_socket import TOUCH_DOWN, TOUCH_MOVE, TOUCH_UP
from ok.device.interaction_methods.base import BaseInteraction
from ok.util.logger import Logger

from src import phone_mirror_keymap as keymap

logger = Logger.get_logger(__name__)

# 一次滑动分几步发出去(步数太多会拖慢, 太少手机会当成拖拽而不是滑动)。
SWIPE_STEPS = 12


class PhoneMirrorInteraction(BaseInteraction):
    """把 ok-ww 的点击/滑动/按键变成手机上的触点。

    Args:
        capture: PhoneMirrorSocketCaptureMethod, 负责收画面和发输入。
    """

    # TouchMode 靠这个标记判断"当前输入会变成手机触点"(内置引擎和桌面端都算),
    # 不再依赖具体类名 —— 桌面端是 Pynput 的子类, isinstance 判断会漏掉。
    is_phone_mirror_input = True

    def __init__(self, capture):
        super().__init__(capture)
        # 正在按住的触点。手游的重击/持续技能是把同一个触点按住一段时间,
        # 用一次 click(按下+立刻抬起)代替永远不会触发重击。
        self._held_point = None
        self._held_keys = {}

    # ------------------------------------------------------------------
    # 指针
    # ------------------------------------------------------------------

    def _frame_size(self):
        """当前归一化帧的 (宽, 高); 取不到就用 picture_rect 估。"""
        getter = getattr(self.capture, 'get_frame', None)
        frame = getter() if callable(getter) else None
        if frame is not None:
            height, width = frame.shape[:2]
            if width > 0 and height > 0:
                return width, height
        picture = getattr(self.capture, 'picture_size', None)
        size = picture() if callable(picture) else None
        return size if size and size[0] > 0 and size[1] > 0 else None

    def _point(self, x, y):
        """画面帧坐标 -> 手机屏幕比例, 并把用户调的整体偏移算进去。"""
        normalize = getattr(self.capture, 'normalize_point', None)
        if normalize is None:
            return None
        size = self._frame_size()
        ox, oy = keymap.load_offset()
        if size is not None:
            x += ox * size[0]
            y += oy * size[1]
        try:
            point = normalize(x, y)
        except Exception as e:
            logger.warning(f'手机投屏: 坐标换算失败({e})')
            return None
        if point is None:
            logger.warning('手机投屏: 还没有画面, 忽略这次点击')
        return point

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.05, move=True, key=None):
        super().click(x, y, name=name)
        point = self._point(x, y)
        if point is None:
            return False
        self.capture.send_touch(TOUCH_DOWN, *point)
        if down_time > 0:
            time.sleep(down_time)
        self.capture.send_touch(TOUCH_UP, *point)
        return True

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        """按住一个触点(手游重击/长按技能), 直到 mouse_up 才抬起。"""
        if x == -1 or y == -1:
            size = self._frame_size()
            if size is None:
                return False
            x, y = size[0] / 2.0, size[1] / 2.0
        point = self._point(x, y)
        if point is None:
            return False
        self._held_point = point
        return self.capture.send_touch(TOUCH_DOWN, *point)

    def mouse_up(self, name=None, key="left"):
        """松开 mouse_down 按住的触点。"""
        point = self._held_point
        self._held_point = None
        if point is None:
            return False
        return self.capture.send_touch(TOUCH_UP, *point)

    def move(self, x, y):
        point = self._point(x, y)
        if point is None:
            return False
        return self.capture.send_touch(TOUCH_MOVE, *point)

    def swipe(self, from_x, from_y, to_x, to_y, duration, settle_time=0):
        start = self._point(from_x, from_y)
        end = self._point(to_x, to_y)
        if start is None or end is None:
            return False
        self.capture.send_touch(TOUCH_DOWN, *start)
        steps = max(1, SWIPE_STEPS)
        # duration 是滑动总时长; 至少给手机留出识别成"滑动"的时间。
        interval = max(0.005, (duration or 0.3) / steps)
        for step in range(1, steps + 1):
            ratio = step / steps
            point = (start[0] + (end[0] - start[0]) * ratio,
                     start[1] + (end[1] - start[1]) * ratio)
            self.capture.send_touch(TOUCH_MOVE, *point)
            time.sleep(interval)
        if settle_time > 0:
            time.sleep(settle_time)
        self.capture.send_touch(TOUCH_UP, *end)
        return True

    # ------------------------------------------------------------------
    # 按键
    # ------------------------------------------------------------------

    def _key_point(self, key):
        """键位表里的键 -> 手机整屏比例; 没校准的键返回 None。"""
        point = keymap.lookup(key)
        if point is None:
            return None
        # 校准画面比例 -> 手机整屏比例。以前少了这一步, 键位触点整体偏移;
        # 裁剪框偏得越多, 水平方向偏得越明显(v1.8.32 修)。
        point = keymap.apply_offset(point)
        to_ratio = getattr(self.capture, 'normalize_ratio', None)
        if callable(to_ratio):
            normalized = to_ratio(point[0], point[1])
            if normalized is not None:
                point = normalized
        return point

    def _joystick_point_pair(self, key):
        """WASD -> (摇杆中心, 方向触点), 已换算成手机整屏比例。"""
        layout = keymap.joystick_layout()
        if layout is None or str(key).strip().lower() not in layout[3]:
            return None
        cx, cy, _radius, points = layout

        def normalize(point):
            point = keymap.apply_offset(point)
            to_ratio = getattr(self.capture, 'normalize_ratio', None)
            if callable(to_ratio):
                converted = to_ratio(point[0], point[1])
                if converted is not None:
                    point = converted
            return point

        return normalize((cx, cy)), normalize(points[str(key).strip().lower()])

    @staticmethod
    def _normalize_key(key):
        return str(key).strip().lower()

    def _release_other_joystick_keys(self, key):
        """同一时刻只保留一个摇杆触点, 避免多点相互抵消变成划屏。"""
        current = self._normalize_key(key)
        for held in list(self._held_keys):
            if held != current and isinstance(self._held_keys[held], dict):
                self.send_key_up(held)

    def send_key(self, key, down_time=0.02):
        """按键: 有键位映射就发触点, 没有才退回手机按键事件。

        手游只认触点, 按键事件它是收不到的(MuMu 上能生效是因为模拟器自带
        键位映射; 真机没有这一层)。所以 e / 1 / 2 / ` 这些必须查
        ``src/phone_mirror_keymap`` 那张表, 在对应位置按一下。

        命中映射时**不再**走父类的 ADB 按键: 伪设备没有 adb shell, 那一下既是
        白按, 也可能先把异常抛出来挡住后面的触点。语义键(f2 / f_break /
        battle_pass)在 ADB_KEY_MAP 里根本没有对应键码, 更不能交给它。
        """
        # 方向键要像摇杆一样「按住中心 -> 拖到方向 -> 松开」, 普通点一下
        # 只会让角色轻轻挪一下, 走位任务会一直原地打转。
        if (self._normalize_key(key) in keymap.DIRECTION_KEYS
                and self._joystick_point_pair(key)):
            self.send_key_down(key)
            # 按下和拖动之间留一点时间, 否则手机会把它读成一次甩动(划屏)。
            time.sleep(max(down_time, 0.05))
            self.send_key_up(key)
            return True
        point = self._key_point(key)
        if point is not None:
            # 用和点击一样的手法: 按下 -> 停一下 -> 抬起, 太短会被游戏吞掉。
            self.capture.send_touch(TOUCH_DOWN, *point)
            time.sleep(max(down_time, 0.02))
            self.capture.send_touch(TOUCH_UP, *point)
            return True
        if not self.capture.send_key(key):
            logger.debug(f'手机投屏: 键 {key} 既没映射也没对应的手机按键, 已忽略')
            return False
        return True

    def send_key_down(self, key):
        """按住已校准的键(工坊角色代码里的长按技能/方向轴), 直到 send_key_up。

        框架基类这两个方法是空的, 所以以前工坊代码里 ``key_down/key_up``
        在真机投屏下什么都不会发生 —— 表现就是"技能轴不生效"。
        """
        name = self._normalize_key(key)
        pair = self._joystick_point_pair(key)
        if pair is not None:
            self._release_other_joystick_keys(name)
            center, direction = pair
            self._held_keys[name] = {'center': center, 'direction': direction}
            self.capture.send_touch(TOUCH_DOWN, *center)
            # 先让游戏确认按下, 再拖到方向点; 瞬间跳过去会被当成划屏手势。
            time.sleep(0.03)
            self.capture.send_touch(TOUCH_MOVE, *direction)
            return True
        point = self._key_point(key)
        if point is None:
            return super().send_key_down(key)
        self._held_keys[name] = point
        return self.capture.send_touch(TOUCH_DOWN, *point)

    def send_key_up(self, key):
        held = self._held_keys.pop(self._normalize_key(key), None)
        if isinstance(held, dict):
            return self.capture.send_touch(TOUCH_UP, *held['direction'])
        if held is None:
            return super().send_key_up(key)
        return self.capture.send_touch(TOUCH_UP, *held)

    def on_destroy(self):
        # 任务异常中断时别把手指"留在屏幕上", 否则下一个任务全是乱点。
        point = self._held_point
        self._held_point = None
        if point is not None:
            self.capture.send_touch(TOUCH_UP, *point)
        for key in list(self._held_keys):
            self.send_key_up(key)

    def back(self):
        self.send_key('esc')

    def input_text(self, text):
        logger.warning('手机投屏: 暂不支持直接输入文字')

    def scroll(self, x, y, scroll_amount):
        logger.warning('手机投屏: 暂不支持滚轮')
