"""生成 nn 远程 Android 端全部图标资源（替换旧版第三方素材），并输出 docs/ASSETS.md。

用法: python build_icons.py            # 写 res/drawable/*.xml、删除被矢量替换的位图、生成 ASSETS.md
     python build_icons.py --dry-run  # 只打印计划

光标（assets/cursors/*.webp）与壁纸（drawable-xxhdpi/wallpaper_windows.webp）由 render_bitmaps.py 生成。
"""
import os
import shutil
import sys

import lucide2vd as L
import originals as O

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
RES = os.path.join(ROOT, 'android', 'app', 'src', 'main', 'res')
DRAWABLE = os.path.join(RES, 'drawable')
XXH = os.path.join(RES, 'drawable-xxhdpi')
DOC = os.path.join(ROOT, 'docs', 'ASSETS.md')

WHITE = '#FFFFFF'
DIS = '#8A8D91'      # 禁用态灰
BLACK85 = '#D9000000'
BLACK60 = '#99000000'
BRAND = '#3A7BFC'
SW = 1.75            # 24dp 白色工具栏图标的线宽（Lucide 默认 2，略细以贴近原界面）

SPEC = []  # (name, source, usage, generator)


def lu(name, icon, usage, color=WHITE, size=24, sw=SW, **kw):
    SPEC.append((name, f'Lucide `{icon}`', usage, lambda: L.lucide_vector(icon, color, size=size, sw=sw, **kw)))


def og(name, usage, fn, note='原创绘制'):
    SPEC.append((name, note, usage, fn))


# ------------------------------------------------------------------ 远控页：工具栏 / 控制中心（深色底白色线性图标）
lu('nn_ic_ri', 'settings-2', '远控工具栏「操作」')
lu('nn_ic_fb', 'keyboard', '远控工具栏「键盘」')
lu('nn_ic_su', 'monitor-dot', '远控工具栏「显示桌面」')
lu('nn_ic_hp', 'layout-dashboard', '远控工具栏「展示所有窗口」')
lu('nn_ic_db', 'pencil', '工具栏「批注」常态（nn_ic_os 选择器）')
lu('nn_ic_mi', 'pencil', '工具栏「批注」选中态（实心）', fill_closed=True)
lu('nn_ic_fk', 'volume-2', '「声音」开（nn_ic_bz 选中态）')
lu('nn_ic_ns', 'volume-x', '「声音」关（nn_ic_bz 常态）')
lu('nn_ic_iw', 'volume-2', '「声音」禁用态', color=DIS)
lu('nn_ic_es', 'log-out', '控制中心「退出远控」')
lu('nn_ic_az', 'rotate-cw-square', '控制中心「旋转屏幕」（nn_ic_ew 常态）')
lu('nn_ic_lc', 'rotate-cw-square', '「旋转屏幕」禁用态', color=DIS)
lu('nn_ic_nh', 'eye', '控制中心「仅观看」（nn_ic_g1 常态）')
lu('nn_ic_i6', 'eye', '「仅观看」禁用态', color=DIS)
lu('nn_ic_rn', 'picture-in-picture-2', '控制中心「小窗模式」（nn_ic_cq 常态）')
lu('nn_ic_j6', 'picture-in-picture-2', '「小窗模式」禁用态', color=DIS)
lu('nn_ic_j5', 'expand', '控制中心「全屏窗口」常态（nn_ic_eb）')
lu('nn_ic_mw', 'shrink', '「全屏窗口」选中态（已全屏）')
lu('nn_ic_sq', 'expand', '「全屏窗口」禁用态', color=DIS)
lu('nn_ic_lg', 'monitor', '控制中心入口「显示」')
lu('nn_ic_re', 'shield-check', '控制中心入口「安全」')
lu('nn_ic_gp', 'usb', '控制中心入口「外设与存储」')
lu('nn_ic_my', 'usb', '外设图标淡色版（未引用，保留同名）', stroke_alpha=0.3)
lu('nn_ic_du', 'layout-grid', '控制中心入口「更多」')
lu('ic_nn_microphone', 'mic', '控制中心「麦克风」')
SPEC.append(('nn_ic_r2', 'Lucide `chevron-left`', '控制中心子页返回箭头（12dp）',
             lambda: L.lucide_vector('chevron-left', WHITE, size=12, sw=2.2)))
SPEC.append(('nn_ic_ah', 'Lucide `chevron-right`（裁剪）', '控制中心列表行右箭头（4×8dp，nn_ic_a3 常态）',
             lambda: L.lucide_cropped('chevron-right', WHITE, 4, 8, (8, 4, 8, 16), sw=2, stroke_alpha=0.6)))
SPEC.append(('nn_ic_an', 'Lucide `chevron-right`（裁剪）', '列表行右箭头禁用态',
             lambda: L.lucide_cropped('chevron-right', WHITE, 4, 8, (8, 4, 8, 16), sw=2, stroke_alpha=0.1)))
og('nn_ic_af', '远控悬浮球（40dp）', O.float_ball, '原创绘制（圆底）+ Lucide `settings-2`')
og('ic_nn_float_ball', '悬浮球（备用，未引用）', O.float_ball, '原创绘制（圆底）+ Lucide `settings-2`')

# ------------------------------------------------------------------ 虚拟鼠标面板（NnThumbMouseView）
og('nn_ic_mr', '虚拟鼠标左键 常态（nn_ic_oi）', lambda: O.mouse_left_key(False))
og('nn_ic_ab', '虚拟鼠标左键 按下', lambda: O.mouse_left_key(True))
og('nn_ic_rl', '虚拟鼠标右键 常态（nn_ic_pj）', lambda: O.mouse_right_key(False))
og('nn_ic_bp', '虚拟鼠标右键 按下', lambda: O.mouse_right_key(True))
og('nn_ic_c4', '虚拟鼠标下半身 常态（nn_ic_f7）', lambda: O.mouse_bottom(False))
og('nn_ic_rk', '虚拟鼠标下半身 按下', lambda: O.mouse_bottom(True))
og('nn_ic_ih', '虚拟鼠标滚轮钮 常态（nn_ic_jb）', lambda: O.mouse_scroll_btn(False))
og('nn_ic_m7', '虚拟鼠标滚轮钮 按下', lambda: O.mouse_scroll_btn(True))
og('nn_ic_mu', '虚拟鼠标中键 常态（nn_ic_am）', lambda: O.mouse_middle_btn(False))
og('nn_ic_go', '虚拟鼠标中键 按下', lambda: O.mouse_middle_btn(True))
og('nn_ic_co', '虚拟鼠标左上角光标箭头（尖端 2.1,1.5）', lambda: O.cursor_indicator(None))
og('nn_ic_em', '光标箭头 + 左键按下徽标', lambda: O.cursor_indicator('left'))
og('nn_ic_d6', '光标箭头 + 右键按下徽标', lambda: O.cursor_indicator('right'))
og('nn_ic_ku', '光标箭头 + 中键按下徽标', lambda: O.cursor_indicator('middle'))
og('nn_ic_f4', '虚拟鼠标面板关闭钮', O.panel_close, '原创绘制（圆底）+ Lucide `x`')
og('nn_ic_ho', '虚拟鼠标收起小球', O.collapsed_ball, '原创绘制（圆底）+ Lucide `mouse`')
og('nn_ic_oo', '滚轮十字盘（110dp 显示）', O.roller_cross)
og('nn_ic_fq', '滚轮十字盘上的拖动小球', O.roller_ball)

# ------------------------------------------------------------------ 指针模式角落键 / 滚轮条
og('nn_ic_pp', '指针模式左键 常态（nn_ic_op）', lambda: O.round_mouse_button('left', False))
og('nn_ic_sb', '指针模式左键 按下', lambda: O.round_mouse_button('left', True))
og('nn_ic_k', '指针模式右键 常态（nn_ic_ig）', lambda: O.round_mouse_button('right', False))
og('nn_ic_ce', '指针模式右键 按下', lambda: O.round_mouse_button('right', True))
og('nn_ic_r0', '指针模式中键 常态（nn_ic_eq）', lambda: O.round_mouse_button('middle', False))
og('nn_ic_k2', '指针模式中键 按下', lambda: O.round_mouse_button('middle', True))
og('nn_ic_bx', '滚轮条拇指 常态（nn_ic_ga，NnRollerView）', lambda: O.roller_thumb(False))
og('nn_ic_rz', '滚轮条拇指 按下', lambda: O.roller_thumb(True))

# ------------------------------------------------------------------ 原 drawable-xxhdpi 位图 → 矢量
og('ic_pointer_left_mouse', '指针模式左键（备用，未引用）', lambda: O.round_mouse_button('left', False))
og('ic_pointer_left_selected', '指针模式左键选中（备用）', lambda: O.round_mouse_button('left', True))
og('ic_pointer_right_mouse', '指针模式右键（备用）', lambda: O.round_mouse_button('right', False))
og('ic_pointer_right_selected', '指针模式右键选中（备用）', lambda: O.round_mouse_button('right', True))
og('ic_pointer_middle_mouse', '指针模式中键（备用）', lambda: O.round_mouse_button('middle', False))
og('ic_pointer_middle_selected', '指针模式中键选中（备用）', lambda: O.round_mouse_button('middle', True))
og('ic_pointer_roller', '滚轮条拇指（备用）', lambda: O.roller_thumb(False))
og('ic_touchpad_key_left', '触控板左键（备用）', lambda: O.touchpad_key('left'))
og('ic_touchpad_key_right', '触控板右键（备用）', lambda: O.touchpad_key('right'))
og('ic_touchpad_key_middle', '触控板中键（备用）', lambda: O.touchpad_key('middle'))
lu('ic_touchpad_ball', 'touchpad', '触控板悬浮球（备用）', size=25)
lu('ic_touchpad_close', 'x', '远控键盘面板关闭钮（NnKeyboardView）', size=16, sw=2)
og('ic_yellow_folder', '文件夹图标（文件列表 / 首页）', O.yellow_folder)
og('icon_file_other', '普通文件图标（文件列表 / 首页）', O.file_other)
og('icon_computer', '电脑插画（备用）', O.computer)
og('ic_device_keyboard', '键盘外设插画（备用）', O.device_keyboard)
og('ic_device_mouse', '鼠标外设插画（备用）', O.device_mouse)
og('ic_network_good_18', '网络良好（备用）', lambda: O.signal_bars(54, 4, '#0EFFAF'))
og('ic_network_bad_18', '网络较差（备用）', lambda: O.signal_bars(54, 1, '#FA4B5A'))
og('ic_network_normal_21', '网络一般（备用，深色圆角底）', lambda: O.signal_bars(63, 3, '#FD8A00', bg='#3A3D42'))
og('ic_toolbar_windows_24', '设备卡片 OS 角标（Windows 主机，被 tint 白）', O.os_badge_windows,
   '原创绘制（通用 2×2 方块）')
og('ic_app_grid_add', '首页「添加应用」格', O.app_grid_add, '原创绘制（圆底）+ Lucide `plus`')

# 首页（浅色主题）
lu('ic_home_device_normal', 'monitor-smartphone', '首页底栏「我的设备」常态', color=BLACK60, size=22)
lu('ic_home_device_selected', 'monitor-smartphone', '首页底栏「我的设备」选中', color=BRAND, size=22, sw=2.1)
lu('ic_home_device', 'monitor-smartphone', '「我的设备」（备用）', color=BLACK60, size=22)
lu('ic_home_assist_normal', 'headset', '首页底栏「远程协助」常态', color=BLACK60, size=22)
lu('ic_home_assist_selected', 'headset', '首页底栏「远程协助」选中', color=BRAND, size=22, sw=2.1)
lu('ic_home_assist', 'headset', '「远程协助」（备用）', color=BLACK60, size=22)
lu('ic_home_mine_normal', 'user', '首页底栏「我的」常态', color=BLACK60, size=22)
lu('ic_home_mine_selected', 'user', '首页底栏「我的」选中 / 头像（tint 白）', color=BRAND, size=22, sw=2.1)
lu('ic_home_mine', 'user', '「我的」（备用）', color=BLACK60, size=22)
lu('ic_home_all_devices', 'monitor-smartphone', '首页「全部设备」小图标', color='#E5000000', size=16, sw=2)
lu('ic_home_profile_feedback', 'message-circle-question', '我的页「反馈」（备用）', color=BLACK85, size=20)
lu('ic_home_profile_file', 'folder-down', '我的页「已接收文件」', color=BLACK85, size=20)
lu('ic_home_profile_scan', 'scan-line', '我的页「扫一扫」', color=BLACK85, size=20)
lu('ic_home_profile_setting', 'settings', '我的页「设置」（备用）', color=BLACK85, size=20)
lu('ic_more_vertical_black_20', 'ellipsis-vertical', '设备卡片「更多」', color=BLACK85, size=28)
lu('ic_grid_more_black_20', 'layout-grid', '首页工具格「更多」', color=BLACK85, size=28)
lu('ic_arrow_right_16', 'chevron-right', '列表行右箭头（布局里 tint）', color='#59000000', size=16, sw=2)
lu('ic_tool_file_transfer', 'folder-sync', '首页工具「文件传输」', color=BLACK85, size=28)
lu('ic_tool_view_mode', 'monitor-play', '首页工具「观看模式」', color=BLACK85, size=28)
lu('ic_tool_terminal', 'square-terminal', '首页工具「终端」', color=BLACK85, size=28)
lu('ic_tool_reboot', 'rotate-ccw', '首页工具「重启」', color=BLACK85, size=28)
lu('ic_tool_shutdown', 'power', '首页工具「关机」', color=BLACK85, size=28)
lu('ic_page_reload2', 'refresh-cw', '页面重新加载（备用；原图为全透明占位）', color=BLACK60, size=80, sw=1.5)
lu('ic_file_transfer_white_24', 'folder-sync', '文件传输（白，备用）')
lu('ic_remote_sync_clipboard', 'clipboard-copy', '同步剪贴板（白，备用）')

# 工具栏系列白色图标（多数未引用；desktop/task_manager/privacy/lock 在首页里被 tint）
lu('ic_toolbar_annotation_24', 'pencil', '批注（备用）')
lu('ic_toolbar_attachment_24', 'usb', '外设（备用）')
lu('ic_toolbar_audio_off_24', 'volume-x', '静音（备用）')
lu('ic_toolbar_audio_on_24', 'volume-2', '声音（备用）')
lu('ic_toolbar_control_center_24', 'settings-2', '控制中心（备用）')
lu('ic_toolbar_desktop_24', 'monitor-dot', '首页「远程桌面」（tint 品牌蓝）')
lu('ic_toolbar_display_24', 'monitor', '显示（备用）')
lu('ic_toolbar_exit_remote_24', 'log-out', '退出远控（备用）')
lu('ic_toolbar_expand_windows_24', 'layout-dashboard', '展示所有窗口（备用）')
lu('ic_toolbar_gesture_guide', 'pointer', '手势指引（备用）')
lu('ic_toolbar_into_floatwindow_24', 'picture-in-picture-2', '小窗模式（备用）')
lu('ic_toolbar_keyboard_24', 'keyboard', '键盘（备用）')
lu('ic_toolbar_lock_desktop_24', 'lock', '首页「锁定桌面」（tint 主文字色）')
lu('ic_toolbar_more_24', 'layout-grid', '更多（备用）')
lu('ic_toolbar_network_24', 'globe', '网络（备用）')
lu('ic_toolbar_privacy_screen_24', 'eye-off', '首页「隐私屏」（tint 主文字色）')
lu('ic_toolbar_reboot_24', 'rotate-ccw', '重启（备用）')
lu('ic_toolbar_rotation', 'rotate-cw-square', '旋转屏幕（备用）')
lu('ic_toolbar_safety_24', 'shield-check', '安全（备用）')
lu('ic_toolbar_shutdown_24', 'power', '关机（备用）')
lu('ic_toolbar_task_manager_24', 'square-activity', '首页「任务管理器」（tint 主文字色）')
lu('ic_toolbar_view_only_24', 'eye', '仅观看（备用）')
lu('ic_toolbar_vk_mode_24', 'gamepad-2', '虚拟按键模式（备用）')

# 由 render_bitmaps.py 生成、保持位图格式的资源（只登记到文档）
BITMAPS = [
    ('wallpaper_windows（webp 1440×810）', '原创绘制（程序生成的抽象渐变）', '首页设备卡片封面（centerCrop）'),
] + [(f'assets/cursors/ic_cursor_{n}.webp', '原创绘制（60×60 透明 webp，热点在图片中心）', u) for n, u in (
    ('arrow', '远程光标：箭头'), ('app_starting', '远程光标：后台忙（箭头+转圈）'), ('wait', '远程光标：忙（转圈）'),
    ('cross', '远程光标：十字'), ('ibeam', '远程光标：文本 I 形'), ('hand', '远程光标：手形链接'),
    ('help', '远程光标：帮助（箭头+问号）'), ('no', '远程光标：禁止'), ('person', '远程光标：选择人员'),
    ('pin', '远程光标：选择位置'), ('size_all', '远程光标：四向移动'), ('size_ns', '远程光标：上下调整'),
    ('size_we', '远程光标：左右调整'), ('size_nesw', '远程光标：斜向调整 ↗↙'), ('size_nwse', '远程光标：斜向调整 ↖↘'),
    ('up_arrow', '远程光标：向上箭头'))]


def main(dry):
    names = [s[0] for s in SPEC]
    dup = {n for n in names if names.count(n) > 1}
    assert not dup, dup
    removed = []
    for name, src, usage, gen in SPEC:
        xml = gen()
        out = os.path.join(DRAWABLE, name + '.xml')
        for ext in ('png', 'webp', 'jpg'):
            bm = os.path.join(XXH, f'{name}.{ext}')
            if os.path.exists(bm):
                removed.append(os.path.basename(bm))
                if not dry:
                    os.remove(bm)
        if not dry:
            with open(out, 'w', encoding='utf-8', newline='\n') as f:
                f.write(xml)
    print(f'{len(SPEC)} vector drawables written, {len(removed)} bitmaps removed')
    if not dry:
        write_doc()


def write_doc():
    lic = open(os.path.join(L.LUCIDE_DIR, 'LICENSE'), encoding='utf-8').read().strip()
    rows = sorted(SPEC, key=lambda s: s[0])
    lines = [
        '# 图形素材来源（ASSETS）',
        '',
        'nn 远程 Android 端的全部图标/插画/光标均为下列两类来源之一，不含任何第三方 App 的素材：',
        '',
        '- **Lucide**（<https://lucide.dev>，v0.468.0，ISC 许可）：由 `scripts/icons/lucide2vd.py` 把 Lucide 的 SVG 节点转换成 Android VectorDrawable（线宽、颜色、尺寸按界面调整，几何未改）。',
        '- **原创绘制**：nn 远程项目自己用基本几何（圆角矩形、圆、弧、折线）绘制，随本项目以 GPL-3.0 发布。生成脚本见 `scripts/icons/originals.py`（矢量）与 `scripts/icons/render_bitmaps.py`（光标、壁纸位图）。',
        '',
        '重新生成：',
        '',
        '```bash',
        'python scripts/icons/build_icons.py       # res/drawable/*.xml + 本文档',
        'python scripts/icons/render_bitmaps.py    # assets/cursors/*.webp + wallpaper_windows.webp',
        '```',
        '',
        '`res/drawable/` 中的 `bg_*`、`nn_switch_*`、`ic_chevron_up_14`、`bg_os_badge`、`bg_virtual_mouse_body` 以及 `nn_ic_*` 里的 selector / layer-list / ripple / shape 只是纯色形状或对下表资源的引用，不含图形素材，未列出。`mipmap-*/ic_launcher` 为作者自绘应用图标。',
        '',
        '## 矢量资源（res/drawable）',
        '',
        '| 资源名 | 来源 | 用途 |',
        '| --- | --- | --- |',
    ]
    for name, src, usage, _ in rows:
        lines.append(f'| `{name}` | {src} | {usage} |')
    lines += ['', '## 位图资源', '', '| 资源 | 来源 | 用途 |', '| --- | --- | --- |']
    for name, src, usage in BITMAPS:
        lines.append(f'| `{name}` | {src} | {usage} |')
    lines += ['', '## Lucide 许可证（ISC）', '', '```text', lic, '```', '']
    os.makedirs(os.path.dirname(DOC), exist_ok=True)
    with open(DOC, 'w', encoding='utf-8', newline='\n') as f:
        f.write('\n'.join(lines))
    print('wrote', DOC)


if __name__ == '__main__':
    main('--dry-run' in sys.argv)
