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

    def _ratio_offset(self):
        ox, oy = keymap.load_offset()
        return (float(ox), float(oy))

    def click_ratio(self, x_ratio, y_ratio, down_time=0.05):
        """按校准画面的比例在投屏窗口里点一下(含整体偏移)。"""
        ox, oy = self._ratio_offset()
        x_ratio = min(1.0, max(0.0, float(x_ratio) + ox))
        y_ratio = min(1.0, max(0.0, float(y_ratio) + oy))
        size = self._frame_size()
        if size is None:
            logger.warning('桌面投屏: 还没有画面尺寸, 忽略这次按键点击')
            return False
        window = getattr(self, 'hwnd_window', None)
        bring = getattr(window, 'bring_to_front', None) if window is not None else None
        if callable(bring):
            bring()
        if not self.clickable():
            logger.info('桌面投屏: 窗口不在前台, 这次按键点击已跳过')
            return False
        frame_x = max(0, min(size[0] - 1, int(round(float(x_ratio) * size[0]))))
        frame_y = max(0, min(size[1] - 1, int(round(float(y_ratio) * size[1]))))
        abs_x, abs_y = self.capture.get_abs_cords(frame_x, frame_y)
        from pynput import mouse
        controller = mouse.Controller()
        controller.position = (abs_x, abs_y)
        time.sleep(0.02)
        controller.press(mouse.Button.left)
        time.sleep(down_time)
        controller.release(mouse.Button.left)
        logger.debug(f'桌面投屏: 键位点击 比例=({x_ratio:.3f},{y_ratio:.3f}) '
                     f'帧=({frame_x},{frame_y}) 屏幕=({abs_x},{abs_y})')
        return True

    def click(self, x=-1, y=-1, move_back=False, name=None, down_time=0.01,
              move=False, key="left"):
        """普通点击也要吃整体偏移(键位表以外的识图点击同样会偏)。"""
        if x != -1 and y != -1:
            ox, oy = self._ratio_offset()
            size = self._frame_size()
            if size is not None:
                x += ox * size[0]
                y += oy * size[1]
        return super().click(x, y, move_back=move_back, name=name,
                             down_time=down_time, move=move, key=key)

    def send_key(self, key, down_time=0.02):
        """命键位表就点屏幕, 没命中才发真实键盘事件。"""
        point = keymap.lookup(key)
        if point is not None:
            return self.click_ratio(point[0], point[1], down_time=max(down_time, 0.02))
        return super().send_key(key, down_time=down_time)
