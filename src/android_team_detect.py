"""配置页「识别当前编队」按钮: 手动发起一次手机版编队图像确认。

背景
----
手游队伍栏一次只画两个头像。``BaseWWTask.android_detect_team_identity_reveal()``
会按一次切人键, 用"消失/留下/新出现"的头像差确认完整三人编队并锁定。但它有
几个一次性守卫(``_android_reveal_done`` / 已手填编队 / 已锁定), 自动流程只跑
一次, 用户没法在配置页主动重认。

本模块提供脚本级入口: 借 ``og.executor`` 上现成的 task 实例(正在跑的
``current_task``, 或启动时预创建的 onetime task)在 executor 线程上跑一次识别,
把结果写回「MuMu 编队角色1/2/3」下拉。复用实例而不是重写画面/触点逻辑,
行为与自动识别完全一致; 走 executor.submit 是为了不和任务线程抢抓屏后端。
"""

import time


def pick_task(executor):
    """挑一个挂了识别能力的 task 实例: 正在跑的优先, 否则预创建的。"""
    task = getattr(executor, 'current_task', None)
    if hasattr(task, 'android_detect_team_identity_reveal'):
        return task
    for pool in ('onetime_tasks', 'trigger_tasks'):
        for candidate in getattr(executor, pool, None) or []:
            if hasattr(candidate, 'android_detect_team_identity_reveal'):
                return candidate
    return None


def detect_once(task, keymap_save=None, wait_seconds=0.3):
    """在 task 上强制跑一次 reveal 识别, 返回 identity(可含 None)或 None。

    强制的几件事:
      * 复位 ``_android_reveal_done`` —— 否则第二次点按钮直接被守卫挡掉;
      * 清掉 ``_android_team_lock`` 与手填编队 —— reveal 开头会跳过已锁定/
        已手填的情况, 手动识别就是要覆盖它们;
      * 用 ``keymap_save`` 注入临时切人键映射(测试用), 生产走真实模块。
    """
    if task is None:
        return None
    if keymap_save is not None:
        keymap_save({'1': (0.89, 0.27), '2': (0.90, 0.37)})
    task._android_reveal_done = False
    task._android_team_lock = None
    # 临时清空手填编队, 让 reveal 不被 android_configured_team() 短路。
    cfg = getattr(task, 'android_config', None)
    saved = None
    if isinstance(cfg, dict):
        saved = {k: cfg.get(k) for k in ('MuMu 编队角色1', 'MuMu 编队角色2', 'MuMu 编队角色3', 'MuMu 编队')}
        for k in saved:
            cfg[k] = ''
    try:
        identity = task.android_detect_team_identity_reveal()
    finally:
        if isinstance(cfg, dict) and saved is not None:
            for k, v in saved.items():
                cfg[k] = v
    return identity


def write_back(identity, config, display_name):
    """把 canonical 编队名转成官方显示名写回三个下拉。

    canonical 名(如 Labels.char_yuanwu)下拉显示不出, 必须用
    ``canonical_display_name`` 转成官方名(如 Yuanwu)。返回值是写回的下拉值。
    """
    if not identity or config is None:
        return []
    canonical_display_name = display_name or (lambda name: str(name))
    written = []
    for index in range(3):
        canonical = identity[index] if index < len(identity) else None
        value = str(canonical_display_name(canonical)) if canonical else ''
        config[f'MuMu 编队角色{index + 1}'] = value
        written.append(value)
    return written


def submit_manual_detect(name='manual detect android team'):
    """脚本级入口: 提交识别 job 到 executor 线程, 返回 (ok, message)。

    按钮回调在 Qt 线程, 不能直接调 next_frame()/sleep() —— 会和任务线程抢
    抓屏后端(CaptureBusyException)。这里只提交, 识别与写回都在 job 里做。
    """
    try:
        from ok import og
    except Exception as e:
        return False, f'拿不到全局对象: {e}'
    executor = getattr(og, 'executor', None)
    if executor is None:
        return False, '任务执行器还没就绪, 请先启动一次任务'

    def job():
        task = pick_task(executor)
        if task is None:
            return False, '没有可复用的任务实例, 请先启动一次自动战斗'
        if not getattr(getattr(task, 'touch', None), 'is_phone_mirror', False):
            return False, '当前不是手机投屏模式, 手动识别只用于手机投屏'
        identity = detect_once(task)
        if not identity or not any(identity):
            return False, '这帧没认出队伍头像, 请在主界面/队伍栏清晰时再点一次'
        try:
            from src.char.CharFactory import canonical_display_name
            config = task.android_config
            if not isinstance(config, dict):
                config = task.get_global_config('MuMu 安卓 Config')
            written = write_back(identity, config, canonical_display_name)
        except Exception as e:
            return False, f'写回编队配置失败: {e}'
        return True, '已识别编队: ' + ', '.join(v for v in written if v)

    try:
        executor.submit(job, name=name)
    except Exception as e:
        return False, f'提交识别任务失败: {e}'
    return True, '识别已在后台开始, 请看日志「安卓编队锁定」'
