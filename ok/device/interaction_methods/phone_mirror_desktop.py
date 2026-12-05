"""NectarLink 桌面投屏窗口的输入: 把按键映射成窗口里的鼠标点击。

桌面端模式和内置引擎模式的区别
------------------------------
内置引擎把点击直接发成手机触点; 桌面端是把手机画面显示在一个 Windows 窗口里,
由 NectarLink 桌面端把窗口里的**鼠标点击**转成手机触点。键盘事件不会生效:
NectarLink 收到按键只会注入 Android 按键事件, 鸣潮手游不认按键, 只认触点。

所以桌面端也要走 ``src/phone_mirror_keymap`` 那张表: ``send_key('e')`` 命中
映射后, 在投屏画面的对应比例位置点一下鼠标, 由 NectarLink 转成手机触点。
没校准的键才退回原来的 Pynput 键盘事件, 不破坏其它远控窗口的行为。

坐标换算
--------
抓屏层 ``PhoneMirrorCaptureMethod`` 已经把 NectarLink 工具条/黑边裁掉, 并把画面
归一化到 1080 高。这里把键位表的屏幕比例 (0..1) 换成归一化帧里的像素坐标,
再交给 ``capture.get_abs_cords()`` 还原成屏幕绝对坐标。这样窗口拖动、缩放、
黑边都不会让点击偏掉。
"""

import time

from ok.device.interaction_methods.pynput import PynputInteraction
from ok.util.logger import Logger

from src import phone_mirror_keymap as keymap
from src.phone_mirror import NORMALIZED_HEIGHT, normalize_picture_size

logger = Logger.get_logger(__name__)


class DesktopPhoneMirrorInteraction(PynputInteraction):
    """桌面端投屏窗口: 按键查键位表后变成鼠标点击。

    继承 PynputInteraction 是为了保留点击/滑动/滚轮等原有行为; 只改写按键。
    ``is_phone_mirror_input`` 给 TouchMode 用, 让 back()/open_menu() 等进入
    手机触屏语义, 而不是 PC 的 esc 语义。
    """

    is_phone_mirror_input = True

    def _frame_size(self):
        """归一化后的帧尺寸 (宽, 高); 拿不到时返回 None。"""
        getter = getattr(self.capture, 'picture_size', None)
        picture = getter() if callable(getter) else None
        target = getattr(self.capture, 'target_height', NORMALIZED_HEIGHT) or NORMALIZED_HEIGHT
        if picture and picture[0] > 0 and picture[1] > 0:
            return normalize_picture_size((picture[0], picture[1]), target)
        # 画面区还没认出来时, 退回当前帧尺寸; get_frame 返回的是缓存帧,
        # 不会真的再抓一次屏。
        getter = getattr(self.capture, 'get_frame', None)
        frame = getter() if callable(getter) else None
        if frame is not None:
            height, width = frame.shape[:2]
            if width > 0 and height > 0:
                return (width, height)
        return None

    def __init__(self, capture, hwnd_window):
        super().__init__(capture, hwnd_window)
        self._held_key = None
        self._held = None

    def _ratio_offset(self):
        ox, oy = keymap.load_offset()
        return (float(ox), float(oy))

    def _ensure_foreground(self):
        """Pynput 只能操作前台窗口; 前后台点击必须走同一套坐标换算。

        以前只有 send_key 走键位表时会把 NectarLink 窗口提到前面, 识图后的
        click() 没有 —— 任务在后台时鼠标点到了别的窗口, 表现就是"点不准"。
        所有输入入口统一先提窗, 前台/后台拿到的是同一张画面和同一套坐标。
        """
        window = getattr(self, 'hwnd_window', None)
        bring = getattr(window, 'bring_to_front', None) if window is not None else None
        if callable(bring):
            bring()
        if not self.clickable():
            logger.info('桌面投屏: 窗口不在前台, 这次输入已跳过')
            return False
        return True

    def _abs_point(self, x_ratio, y_ratio):
        """校准画面比例 -> 屏幕绝对坐标(含整体偏移/裁剪/归一化还原)。"""
        ox, oy = self._ratio_offset()
        x_ratio = min(1.0, max(0.0, float(x_ratio) + ox))
        y_ratio = min(1.0, max(0.0, float(y_ratio) + oy))
        size = self._frame_size()
        if size is None:
            logger.warning('桌面投屏: 还没有画面尺寸, 忽略这次按键点击')
            return None, None, None, None
        frame_x = max(0, min(size[0] - 1, int(round(x_ratio * size[0]))))
        frame_y = max(0, min(size[1] - 1, int(round(y_ratio * size[1]))))
        abs_x, abs_y = self.capture.get_abs_cords(frame_x, frame_y)
        return x_ratio, y_ratio, (frame_x, frame_y), (abs_x, abs_y)

    def _joystick_abs_pair(self, key):
        """WASD -> 摇杆中心和方向触点在屏幕上的绝对坐标。"""
        layout = keymap.joystick_layout()
        name = str(key).strip().lower()
        if layout is None or name not in layout[3]:
            return None
        cx, cy, _radius, points = layout
        _x, _y, _frame, center = self._abs_point(cx, cy)
        _x, _y, _frame, direction = self._abs_point(*points[name])
        if center[0] is None or direction[0] is None:
            return None
        return center, direction

    def click_ratio(self, x_ratio, y_ratio, down_time=0.05):
        """按校准画面的比例在投屏窗口里点一下(含整体偏移)。"""
        if not self._ensure_foreground():
            return False
        x_ratio, y_ratio, frame, point = self._abs_point(x_ratio, y_ratio)
        if point is None:
            return False
        from pynput import mouse
        controller = mouse.Controller()
        controller.position = point
        time.sleep(0.02)
        controller.press(mouse.Button.left)
        time.sleep(down_time)
        controller.release(mouse.Button.left)
        logger.debug(f'桌面投屏: 键位点击 比例=({x_ratio:.3f},{y_ratio:.3f}) '
                     f'帧={frame} 屏幕={point}')
        return True

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01,
              move=False, key="left"):
        """普通点击也要吃整体偏移, 并且和键位点击一样先提窗。"""
        if not self._ensure_foreground():
            return False
        if x != -1 and y != -1:
            ox, oy = self._ratio_offset()
            size = self._frame_size()
            if size is not None:
                x += ox * size[0]
                y += oy * size[1]
        return super().click(x, y, move_back=move_back, name=name,
                             down_time=down_time, move=move, key=key)

    def mouse_down(self, x=-1, y=-1, name=None, key="left"):
        """按住手机画面上的触点(重击/长按技能), 直到 mouse_up 才松开。"""
        if not self._ensure_foreground():
            return False
        from pynput import mouse
        controller = mouse.Controller()
        if x == -1 or y == -1:
            size = self._frame_size()
            if size is None:
                return False
            x, y = size[0] / 2.0, size[1] / 2.0
        ox, oy = self._ratio_offset()
        size = self._frame_size()
        if size is not None:
            x += ox * size[0]
            y += oy * size[1]
        abs_x, abs_y = self.capture.get_abs_cords(x, y)
        controller.position = (abs_x, abs_y)
        time.sleep(0.02)
        button = self.get_mouse_button(key)
        controller.press(button)
        self._held = (button, (abs_x, abs_y))
        return True

    def mouse_up(self, name=None, key="left"):
        held = self._held
        self._held = None
        if held is None:
            return False
        from pynput import mouse
        mouse.Controller().release(held[0])
        return True

    def send_key(self, key, down_time=0.02):
        """命键位表就点屏幕, 没命中才发真实键盘事件。"""
        # 方向键是摇杆拖动, 不是点一下方向图标。
        if str(key).strip().lower() in keymap.DIRECTION_KEYS and self._joystick_abs_pair(key):
            self.send_key_down(key)
            time.sleep(max(down_time, 0.02))
            self.send_key_up(key)
            return True
        point = keymap.lookup(key)
        if point is not None:
            return self.click_ratio(point[0], point[1], down_time=max(down_time, 0.02))
        if not self._ensure_foreground():
            return False
        return super().send_key(key, down_time=down_time)

    def send_key_down(self, key):
        """工坊角色代码里的长按技能/方向轴: 按住已校准的触点。"""
        if not self._ensure_foreground():
            return False
        pair = self._joystick_abs_pair(key)
        if pair is not None:
            center, direction = pair
            from pynput import mouse
            controller = mouse.Controller()
            controller.position = center
            time.sleep(0.02)
            controller.press(mouse.Button.left)
            controller.position = direction
            self._held_key = (key, direction)
            return True
        point = keymap.lookup(key)
        if point is None:
            return super().send_key_down(key)
        ox, oy = self._ratio_offset()
        x_ratio = min(1.0, max(0.0, float(point[0]) + ox))
        y_ratio = min(1.0, max(0.0, float(point[1]) + oy))
        size = self._frame_size()
        if size is None:
            return False
        abs_x, abs_y = self.capture.get_abs_cords(
            int(round(x_ratio * size[0])), int(round(y_ratio * size[1])))
        from pynput import mouse
        controller = mouse.Controller()
        controller.position = (abs_x, abs_y)
        time.sleep(0.02)
        controller.press(mouse.Button.left)
        self._held_key = key
        return True

    def send_key_up(self, key):
        held = self._held_key
        if isinstance(held, tuple):
            if held[0] != key:
                if not self._ensure_foreground():
                    return False
                return super().send_key_up(key)
            self._held_key = None
            from pynput import mouse
            mouse.Controller().release(mouse.Button.left)
            return True
        if held != key:
            if not self._ensure_foreground():
                return False
            return super().send_key_up(key)
        self._held_key = None
        from pynput import mouse
        mouse.Controller().release(mouse.Button.left)
        return True

    def on_destroy(self):
        if self._held is not None:
            self.mouse_up()
        if self._held_key is not None:
            held, self._held_key = self._held_key, None
            self.send_key_up(held[0] if isinstance(held, tuple) else held)
