"""手机投屏：从游戏画面自动定位右下角技能/普攻按钮。

为什么能做
----------
鸣潮手游的战斗按钮是半透明深色圆盘 + 白色图标, 固定在画面右下角一组:
共鸣解放(带彩色圆环)、声骸技能、共鸣技能、普攻、跳跃、闪避。图标本身
因角色/声骸而变, 没法用一张模板通吃; 但「低饱和白色图标 + 圆盘位置关系」
足够稳定, 不需要用户每次换手机都手点一遍。

这里只做**建议**: ``suggest_keymap`` 返回的坐标会先填进校准表里的空位,
用户手工点过的键一律保留。识别不到/布局改过时也不会猜, 校准窗口照旧可以
手动点。攻击按钮不是 send_key, 它直接读 ``keymap.lookup('attack')``。
"""

from dataclasses import dataclass, field

import cv2
import numpy as np

# 右下角控制区。放宽到 55% 是因为用户可能自定义按键布局, 但仍排除左上角的
# 任务图标/队友头像(那些误匹配曾把普攻定位到队伍栏)。
CONTROL_X_MIN = 0.55
CONTROL_Y_MIN = 0.55

# 白色图标: 图标本身纯白/浅灰, 背景再花也进不来。
WHITE_VALUE_MIN = 165
WHITE_SATURATION_MAX = 100

# 最低/最高图标面积(按整帧面积缩放)。太小的是噪点, 太大的是整片高光。
ICON_AREA_MIN_RATIO = 0.00006
ICON_AREA_MAX_RATIO = 0.0035

# 图标边长占帧高的比例。小窗口 1321x629 下约 11~113px, 能覆盖本作图标。
ICON_SIZE_MIN_RATIO = 0.018
ICON_SIZE_MAX_RATIO = 0.18

# 彩色圆环(共鸣解放)的 HSV 区间。红色/橙色都算, 避开棕色地面。
RING_HUE_MAX = 30
RING_SATURATION_MIN = 80
RING_VALUE_MIN = 110
RING_SCORE_MIN = 0.08

# 横向偏差: 超过这个距离就不认为属于同一组按钮。
GROUP_X_RATIO = 0.20
GROUP_Y_RATIO = 0.18

# 左下角移动摇杆。静止时它是半透明圆盘, 很多机型/画面下几乎看不见;
# 校准窗口会先按一下左下角把它「唤出来」, 再用按下前后的差分定位。
JOYSTICK_X_MAX = 0.45
JOYSTICK_Y_MIN = 0.55
JOYSTICK_RADIUS_MIN_RATIO = 0.04
JOYSTICK_RADIUS_MAX_RATIO = 0.16
JOYSTICK_DRAG_RATIO = 0.65
JOYSTICK_DIFF_THRESHOLD = 16


@dataclass
class ButtonCandidate:
    """一个白色图标候选。坐标是原帧像素, 比例由调用方换算。"""

    x: float
    y: float
    radius: float
    area: int
    box: tuple
    ring_score: float = 0.0
    kind: str = ''

    @property
    def ratio(self):
        return self.x, self.y


@dataclass
class DetectionResult:
    """自动定位结果; ``mapping`` 可直接交给 ``phone_mirror_keymap.save``。"""

    mapping: dict = field(default_factory=dict)
    candidates: list = field(default_factory=list)
    reasons: list = field(default_factory=list)
    # 摇杆定位成功时为 (中心x, 中心y, 半径) 像素坐标; 失败为 None。
    joystick: tuple = None


def _white_mask(frame, h, w):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = ((hsv[..., 1] <= WHITE_SATURATION_MAX)
            & (hsv[..., 2] >= WHITE_VALUE_MIN)).astype(np.uint8)
    mask[:int(h * CONTROL_Y_MIN), :] = 0
    mask[:, :int(w * CONTROL_X_MIN)] = 0
    # 图标笔画是断开的(比如交叉双剑), 先闭运算把它们连成一块, 后面按块聚类。
    ksize = max(3, int(h * 0.010) | 1)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (ksize, ksize))
    return cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)


def _ring_score(frame, cand):
    """候选图标外圈是否有彩色能量环(共鸣解放)。"""
    h, w = frame.shape[:2]
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    r = max(8.0, float(cand.radius))
    inner, outer = int(r * 1.15), int(r * 2.0)
    y1, y2 = max(0, int(cand.y - outer)), min(h, int(cand.y + outer + 1))
    x1, x2 = max(0, int(cand.x - outer)), min(w, int(cand.x + outer + 1))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    yy, xx = np.ogrid[y1:y2, x1:x2]
    dist = np.sqrt((xx - cand.x) ** 2 + (yy - cand.y) ** 2)
    annulus = (dist >= inner) & (dist <= outer)
    if not annulus.any():
        return 0.0
    patch = hsv[y1:y2, x1:x2]
    orange = ((patch[..., 0] <= RING_HUE_MAX)
              & (patch[..., 1] >= RING_SATURATION_MIN)
              & (patch[..., 2] >= RING_VALUE_MIN))
    return float((orange & annulus).sum()) / float(annulus.sum())


def detect_button_candidates(frame):
    """找出右下角控制区的白色图标候选, 按面积从大到小返回。"""
    if frame is None:
        return []
    frame = np.asarray(frame)
    if frame.ndim != 3 or frame.shape[0] < 64 or frame.shape[1] < 64:
        return []
    h, w = frame.shape[:2]
    mask = _white_mask(frame, h, w)
    count, _, stats, centers = cv2.connectedComponentsWithStats(mask, 8)
    area_min = ICON_AREA_MIN_RATIO * h * w
    area_max = ICON_AREA_MAX_RATIO * h * w
    size_min = ICON_SIZE_MIN_RATIO * h
    size_max = ICON_SIZE_MAX_RATIO * h
    candidates = []
    for i in range(1, count):
        x, y, bw, bh, area = stats[i]
        if area < area_min or area > area_max:
            continue
        if bw < size_min or bh < size_min or bw > size_max or bh > size_max:
            continue
        cand = ButtonCandidate(
            x=float(centers[i][0]),
            y=float(centers[i][1]),
            radius=max(bw, bh) / 2.0,
            area=int(area),
            box=(int(x), int(y), int(bw), int(bh)),
        )
        cand.ring_score = _ring_score(frame, cand)
        candidates.append(cand)
    candidates.sort(key=lambda c: c.area, reverse=True)
    return candidates


def _near(a, b, frame_w, frame_h):
    return (abs(a.x - b.x) <= GROUP_X_RATIO * frame_w
            and abs(a.y - b.y) <= GROUP_Y_RATIO * frame_h)


def assign_button_kinds(candidates, frame_w, frame_h):
    """按右下角固定布局给候选分类。

    判据来自实机截图 (NectarLink 1321x629): 普攻是右下最大的白色图标;
    共鸣解放外面有一圈橙/红能量环; 声骸在普攻左上; 共鸣技能在普攻左下;
    跳跃在普攻右侧。只认相对位置, 不写死像素坐标。
    """
    if not candidates:
        return []
    usable = [c for c in candidates
              if c.x >= frame_w * CONTROL_X_MIN and c.y >= frame_h * CONTROL_Y_MIN]
    if not usable:
        return []
    # 普攻: 右下区域里最大的方形图标。放大周边背景时其它按钮也可能更大,
    # 所以还要求它在控制区右半边。
    right = [c for c in usable if c.x >= frame_w * (CONTROL_X_MIN + (1 - CONTROL_X_MIN) * 0.45)]
    pool = right or usable
    attack = max(pool, key=lambda c: c.area)
    attack.kind = 'attack'

    remaining = [c for c in usable if c is not attack and _near(c, attack, frame_w, frame_h)]

    # 共鸣解放: 彩色环最明显、且就在普攻左边。
    ringed = [c for c in remaining
              if c.ring_score >= RING_SCORE_MIN and c.x < attack.x - 0.01 * frame_w]
    if ringed:
        liberation = max(ringed, key=lambda c: c.ring_score)
        liberation.kind = 'r'
        remaining.remove(liberation)

    # 声骸技能: 普攻左上。共鸣技能: 普攻左下(环色按钮已经单独拿走)。
    def pick(predicate):
        hits = [c for c in remaining if predicate(c)]
        if not hits:
            return None
        best = max(hits, key=lambda c: c.area)
        remaining.remove(best)
        return best

    echo = pick(lambda c: c.x < attack.x - 0.02 * frame_w
                and c.y < attack.y - 0.015 * frame_h)
    if echo is not None:
        echo.kind = 'q'
    skill = pick(lambda c: c.x < attack.x - 0.02 * frame_w
                 and c.y > attack.y + 0.005 * frame_h)
    if skill is not None:
        skill.kind = 'e'
    # 跳跃: 普攻右侧, 取离普攻最近的那个。实机右下同侧有两个奔跑图标:
    # 更靠下、面积更大的是「闪避/奔跑」, 略靠上的是「跳跃/攀爬」(图标带
    # 指向斜上方的箭头)。以前按面积取会把 space 绑到闪避上, 跳不起来。
    right_jump = [c for c in remaining if c.x > attack.x + 0.01 * frame_w]
    if right_jump:
        jump = min(right_jump, key=lambda c: abs(c.y - attack.y))
        remaining.remove(jump)
        jump.kind = 'space'
    return [attack] + [c for c in candidates
                       if c.kind in ('r', 'q', 'e', 'space')]


def detect_joystick(frame, baseline=None):
    """定位左下角移动摇杆 (中心x, 中心y, 半径)。

    静止时摇杆在很多机型上几乎不可见, 所以 ``baseline`` 必须传「按下去之前」
    的一帧, 与正在按住摇杆的 ``frame`` 做差分。没有 baseline 时明确返回 None,
    不做静态圆环猜测(实机上会把草地/地形误判成摇杆)。
    """
    if frame is None:
        return None
    frame = np.asarray(frame)
    if frame.ndim != 3:
        return None
    h, w = frame.shape[:2]
    x_max, y_min = int(w * JOYSTICK_X_MAX), int(h * JOYSTICK_Y_MIN)
    r_min = max(12, int(h * JOYSTICK_RADIUS_MIN_RATIO))
    r_max = int(h * JOYSTICK_RADIUS_MAX_RATIO)

    if baseline is not None:
        base = np.asarray(baseline)
        if base.ndim == 3 and base.shape[:2] == (h, w):
            gray_a = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            gray_b = cv2.cvtColor(base, cv2.COLOR_BGR2GRAY)
            diff = cv2.absdiff(gray_a, gray_b)
            mask = np.zeros_like(diff)
            mask[y_min:, :x_max] = 255
            _, binary = cv2.threshold(diff, JOYSTICK_DIFF_THRESHOLD, 255,
                                      cv2.THRESH_BINARY)
            binary = cv2.bitwise_and(binary, mask)
            kernel = cv2.getStructuringElement(
                cv2.MORPH_ELLIPSE, (max(5, int(h * 0.008)) | 1,) * 2)
            binary = cv2.morphologyEx(binary, cv2.MORPH_CLOSE, kernel)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL,
                                           cv2.CHAIN_APPROX_SIMPLE)
            hits = []
            for contour in contours:
                area = cv2.contourArea(contour)
                if area < r_min * r_min * 0.5:
                    continue
                (cx, cy), radius = cv2.minEnclosingCircle(contour)
                if not (r_min <= radius <= r_max):
                    continue
                if not (0.02 * w <= cx <= x_max and y_min <= cy <= 0.98 * h):
                    continue
                circularity = 4 * np.pi * area / max(1.0, cv2.arcLength(contour, True) ** 2)
                hits.append((circularity * area, cx, cy, radius))
            if hits:
                _, cx, cy, radius = max(hits, key=lambda item: item[0])
                return (float(cx), float(cy), float(radius))

    # 不做静态 Hough 猜测: 实机验证过, 草地/地形里的小圆会被当成摇杆,
    # 然后 WASD 被写到完全错误的位置。必须靠按下前后的差分确认。
    return None


def suggest_joystick_keymap(frame, existing=None, overwrite=False, baseline=None):
    """从摇杆中心/半径推出 W/A/S/D 四个方向触点(比例坐标)。"""
    joystick = detect_joystick(frame, baseline)
    if joystick is None:
        return {}, None
    cx, cy, radius = joystick
    h, w = np.asarray(frame).shape[:2]
    offset = radius * JOYSTICK_DRAG_RATIO
    points = {
        'w': (cx, cy - offset),
        's': (cx, cy + offset),
        'a': (cx - offset, cy),
        'd': (cx + offset, cy),
    }
    mapping = {}
    for key, (x, y) in points.items():
        if not overwrite and existing and key in existing:
            continue
        mapping[key] = (round(x / w, 4), round(y / h, 4))
    return mapping, joystick


def suggest_keymap(frame, existing=None, overwrite=False, baseline=None):
    """从一帧画面给出可直接落盘的键位建议。

    ``existing`` 里已有的键默认保留(用户手工点过的永远优先), ``overwrite=True``
    才允许覆盖。返回 ``DetectionResult``; 识别不到时 ``mapping`` 为空而不抛错。
    ``baseline`` 是按下摇杆之前的帧, 用于把半透明摇杆从差分里找出来。
    """
    result = DetectionResult()
    if frame is None:
        result.reasons.append('画面未就绪')
        return result
    frame = np.asarray(frame)
    if frame.ndim != 3:
        result.reasons.append('画面格式不支持')
        return result
    h, w = frame.shape[:2]

    candidates = detect_button_candidates(frame)
    result.candidates = candidates
    kinds = assign_button_kinds(candidates, w, h) if candidates else []
    labels = {'attack': '普攻', 'r': '共鸣解放', 'q': '声骸技能',
              'e': '共鸣技能', 'space': '跳跃'}
    for cand in kinds:
        key = cand.kind
        if not key:
            continue
        if not overwrite and existing and key in existing:
            continue
        result.mapping[key] = (round(cand.x / w, 4), round(cand.y / h, 4))
        result.reasons.append(f'{labels[key]} -> {cand.x / w:.3f}, {cand.y / h:.3f}')
    if not candidates:
        result.reasons.append('右下角没找到足够的白色图标')

    joy_mapping, joystick = suggest_joystick_keymap(
        frame, existing=existing, overwrite=overwrite, baseline=baseline)
    result.joystick = joystick
    if joystick is not None:
        if joy_mapping:
            result.mapping.update(joy_mapping)
            result.reasons.append(
                f'移动摇杆 -> W/A/S/D ({joystick[0] / w:.3f}, {joystick[1] / h:.3f})')
        else:
            result.reasons.append('移动摇杆已校准过, 没有新增')
    else:
        result.reasons.append('移动摇杆没找到(按住左下角时再试一次)')

    if not result.mapping:
        result.reasons.append('没有新增键位, 手工点过的坐标都保留')
    return result


def annotate(frame, result):
    """在副本上圈出识别到的按钮, 给校准窗口做可视化确认。"""
    if frame is None:
        return None
    image = np.asarray(frame).copy()
    colors = {'attack': (0, 0, 255), 'r': (0, 165, 255), 'q': (255, 255, 0),
              'e': (0, 255, 0), 'space': (255, 0, 255)}
    for cand in getattr(result, 'candidates', []):
        if not cand.kind:
            continue
        color = colors.get(cand.kind, (255, 255, 255))
        radius = max(8, int(cand.radius * 1.6))
        cv2.circle(image, (int(cand.x), int(cand.y)), radius, color, 2)
        cv2.putText(image, cand.kind,
                    (int(cand.x - cand.radius), int(cand.y - radius - 4)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, color, 2, cv2.LINE_AA)
    joystick = getattr(result, 'joystick', None)
    if joystick is not None:
        cx, cy, radius = joystick
        cv2.circle(image, (int(cx), int(cy)), int(radius), (255, 200, 0), 2)
        cv2.drawMarker(image, (int(cx), int(cy)), (255, 200, 0),
                       cv2.MARKER_CROSS, max(10, int(radius)), 2)
        cv2.putText(image, 'WASD', (int(cx - radius), int(cy - radius - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 200, 0), 2, cv2.LINE_AA)
    return image
