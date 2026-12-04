"""手机投屏下 BaseChar 的颜色/可用性适配辅助。

单独成模块是为了避免循环导入: BaseChar 被 BaseCombatTask 引用, 而颜色阈值常量
定义在 BaseCombatTask 里。这里用最小依赖 (只认 task.touch.is_phone_mirror) 做判定,
不反向 import BaseChar / BaseCombatTask。

所有判定都只在投屏下生效, PC / MuMu / 云游戏走原样。
"""

# 与 src.task.BaseCombatTask.PHONE_MIRROR_WHITE_TOLERANCE 保持一致。
# 这里写死数值而不是 import, 就是为了避开循环依赖; 改动时两处同步。
WHITE_TOLERANCE = 20


def is_phone_mirror(task):
    return getattr(getattr(task, 'touch', None), 'is_phone_mirror', False) is True


def skill_color(task, color):
    """技能图标颜色范围: 投屏下放宽白色区间, 否则原样返回。"""
    if not is_phone_mirror(task):
        return color
    widened = {}
    for channel, (low, high) in color.items():
        widened[channel] = (max(0, low - WHITE_TOLERANCE), min(255, high + WHITE_TOLERANCE))
    return widened
