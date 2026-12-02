# 图形素材来源（ASSETS）

nn 远程 Android 端的全部图标/插画/光标均为下列两类来源之一，不含任何第三方 App 的素材：

- **Lucide**（<https://lucide.dev>，v0.468.0，ISC 许可）：由 `scripts/icons/lucide2vd.py` 把 Lucide 的 SVG 节点转换成 Android VectorDrawable（线宽、颜色、尺寸按界面调整，几何未改）。
- **原创绘制**：nn 远程项目自己用基本几何（圆角矩形、圆、弧、折线）绘制，随本项目以 GPL-3.0 发布。生成脚本见 `scripts/icons/originals.py`（矢量）与 `scripts/icons/render_bitmaps.py`（光标、壁纸位图）。

重新生成：

```bash
python scripts/icons/build_icons.py       # res/drawable/*.xml + 本文档
python scripts/icons/render_bitmaps.py    # assets/cursors/*.webp + wallpaper_windows.webp
```

`res/drawable/` 中的 `bg_*`、`nn_switch_*`、`ic_chevron_up_14`、`bg_os_badge`、`bg_virtual_mouse_body` 以及 `nn_ic_*` 里的 selector / layer-list / ripple / shape 只是纯色形状或对下表资源的引用，不含图形素材，未列出。`mipmap-*/ic_launcher` 为作者自绘应用图标。

## 矢量资源（res/drawable）

| 资源名 | 来源 | 用途 |
| --- | --- | --- |
| `ic_app_grid_add` | 原创绘制（圆底）+ Lucide `plus` | 首页「添加应用」格 |
| `ic_arrow_right_16` | Lucide `chevron-right` | 列表行右箭头（布局里 tint） |
| `ic_device_keyboard` | 原创绘制 | 键盘外设插画（备用） |
| `ic_device_mouse` | 原创绘制 | 鼠标外设插画（备用） |
| `ic_file_transfer_white_24` | Lucide `folder-sync` | 文件传输（白，备用） |
| `ic_grid_more_black_20` | Lucide `layout-grid` | 首页工具格「更多」 |
| `ic_home_all_devices` | Lucide `monitor-smartphone` | 首页「全部设备」小图标 |
| `ic_home_assist` | Lucide `headset` | 「远程协助」（备用） |
| `ic_home_assist_normal` | Lucide `headset` | 首页底栏「远程协助」常态 |
| `ic_home_assist_selected` | Lucide `headset` | 首页底栏「远程协助」选中 |
| `ic_home_device` | Lucide `monitor-smartphone` | 「我的设备」（备用） |
| `ic_home_device_normal` | Lucide `monitor-smartphone` | 首页底栏「我的设备」常态 |
| `ic_home_device_selected` | Lucide `monitor-smartphone` | 首页底栏「我的设备」选中 |
| `ic_home_mine` | Lucide `user` | 「我的」（备用） |
| `ic_home_mine_normal` | Lucide `user` | 首页底栏「我的」常态 |
| `ic_home_mine_selected` | Lucide `user` | 首页底栏「我的」选中 / 头像（tint 白） |
| `ic_home_profile_feedback` | Lucide `message-circle-question` | 我的页「反馈」（备用） |
| `ic_home_profile_file` | Lucide `folder-down` | 我的页「已接收文件」 |
| `ic_home_profile_scan` | Lucide `scan-line` | 我的页「扫一扫」 |
| `ic_home_profile_setting` | Lucide `settings` | 我的页「设置」（备用） |
| `ic_more_vertical_black_20` | Lucide `ellipsis-vertical` | 设备卡片「更多」 |
| `ic_network_bad_18` | 原创绘制 | 网络较差（备用） |
| `ic_network_good_18` | 原创绘制 | 网络良好（备用） |
| `ic_network_normal_21` | 原创绘制 | 网络一般（备用，深色圆角底） |
| `ic_nn_float_ball` | 原创绘制（圆底）+ Lucide `settings-2` | 悬浮球（备用，未引用） |
| `ic_nn_microphone` | Lucide `mic` | 控制中心「麦克风」 |
| `ic_page_reload2` | Lucide `refresh-cw` | 页面重新加载（备用；原图为全透明占位） |
| `ic_pointer_left_mouse` | 原创绘制 | 指针模式左键（备用，未引用） |
| `ic_pointer_left_selected` | 原创绘制 | 指针模式左键选中（备用） |
| `ic_pointer_middle_mouse` | 原创绘制 | 指针模式中键（备用） |
| `ic_pointer_middle_selected` | 原创绘制 | 指针模式中键选中（备用） |
| `ic_pointer_right_mouse` | 原创绘制 | 指针模式右键（备用） |
| `ic_pointer_right_selected` | 原创绘制 | 指针模式右键选中（备用） |
| `ic_pointer_roller` | 原创绘制 | 滚轮条拇指（备用） |
| `ic_remote_sync_clipboard` | Lucide `clipboard-copy` | 同步剪贴板（白，备用） |
| `ic_tool_file_transfer` | Lucide `folder-sync` | 首页工具「文件传输」 |
| `ic_tool_reboot` | Lucide `rotate-ccw` | 首页工具「重启」 |
| `ic_tool_shutdown` | Lucide `power` | 首页工具「关机」 |
| `ic_tool_terminal` | Lucide `square-terminal` | 首页工具「终端」 |
| `ic_tool_view_mode` | Lucide `monitor-play` | 首页工具「观看模式」 |
| `ic_toolbar_annotation_24` | Lucide `pencil` | 批注（备用） |
| `ic_toolbar_attachment_24` | Lucide `usb` | 外设（备用） |
| `ic_toolbar_audio_off_24` | Lucide `volume-x` | 静音（备用） |
| `ic_toolbar_audio_on_24` | Lucide `volume-2` | 声音（备用） |
| `ic_toolbar_control_center_24` | Lucide `settings-2` | 控制中心（备用） |
| `ic_toolbar_desktop_24` | Lucide `monitor-dot` | 首页「远程桌面」（tint 品牌蓝） |
| `ic_toolbar_display_24` | Lucide `monitor` | 显示（备用） |
| `ic_toolbar_exit_remote_24` | Lucide `log-out` | 退出远控（备用） |
| `ic_toolbar_expand_windows_24` | Lucide `layout-dashboard` | 展示所有窗口（备用） |
| `ic_toolbar_gesture_guide` | Lucide `pointer` | 手势指引（备用） |
| `ic_toolbar_into_floatwindow_24` | Lucide `picture-in-picture-2` | 小窗模式（备用） |
| `ic_toolbar_keyboard_24` | Lucide `keyboard` | 键盘（备用） |
| `ic_toolbar_lock_desktop_24` | Lucide `lock` | 首页「锁定桌面」（tint 主文字色） |
| `ic_toolbar_more_24` | Lucide `layout-grid` | 更多（备用） |
| `ic_toolbar_network_24` | Lucide `globe` | 网络（备用） |
| `ic_toolbar_privacy_screen_24` | Lucide `eye-off` | 首页「隐私屏」（tint 主文字色） |
| `ic_toolbar_reboot_24` | Lucide `rotate-ccw` | 重启（备用） |
| `ic_toolbar_rotation` | Lucide `rotate-cw-square` | 旋转屏幕（备用） |
| `ic_toolbar_safety_24` | Lucide `shield-check` | 安全（备用） |
| `ic_toolbar_shutdown_24` | Lucide `power` | 关机（备用） |
| `ic_toolbar_task_manager_24` | Lucide `square-activity` | 首页「任务管理器」（tint 主文字色） |
| `ic_toolbar_view_only_24` | Lucide `eye` | 仅观看（备用） |
| `ic_toolbar_vk_mode_24` | Lucide `gamepad-2` | 虚拟按键模式（备用） |
| `ic_toolbar_windows_24` | 原创绘制（通用 2×2 方块） | 设备卡片 OS 角标（Windows 主机，被 tint 白） |
| `ic_touchpad_ball` | Lucide `touchpad` | 触控板悬浮球（备用） |
| `ic_touchpad_close` | Lucide `x` | 远控键盘面板关闭钮（NnKeyboardView） |
| `ic_touchpad_key_left` | 原创绘制 | 触控板左键（备用） |
| `ic_touchpad_key_middle` | 原创绘制 | 触控板中键（备用） |
| `ic_touchpad_key_right` | 原创绘制 | 触控板右键（备用） |
| `ic_yellow_folder` | 原创绘制 | 文件夹图标（文件列表 / 首页） |
| `icon_computer` | 原创绘制 | 电脑插画（备用） |
| `icon_file_other` | 原创绘制 | 普通文件图标（文件列表 / 首页） |
| `nn_ic_ab` | 原创绘制 | 虚拟鼠标左键 按下 |
| `nn_ic_af` | 原创绘制（圆底）+ Lucide `settings-2` | 远控悬浮球（40dp） |
| `nn_ic_ah` | Lucide `chevron-right`（裁剪） | 控制中心列表行右箭头（4×8dp，nn_ic_a3 常态） |
| `nn_ic_an` | Lucide `chevron-right`（裁剪） | 列表行右箭头禁用态 |
| `nn_ic_az` | Lucide `rotate-cw-square` | 控制中心「旋转屏幕」（nn_ic_ew 常态） |
| `nn_ic_bp` | 原创绘制 | 虚拟鼠标右键 按下 |
| `nn_ic_bx` | 原创绘制 | 滚轮条拇指 常态（nn_ic_ga，NnRollerView） |
| `nn_ic_c4` | 原创绘制 | 虚拟鼠标下半身 常态（nn_ic_f7） |
| `nn_ic_ce` | 原创绘制 | 指针模式右键 按下 |
| `nn_ic_co` | 原创绘制 | 虚拟鼠标左上角光标箭头（尖端 2.1,1.5） |
| `nn_ic_d6` | 原创绘制 | 光标箭头 + 右键按下徽标 |
| `nn_ic_db` | Lucide `pencil` | 工具栏「批注」常态（nn_ic_os 选择器） |
| `nn_ic_du` | Lucide `layout-grid` | 控制中心入口「更多」 |
| `nn_ic_em` | 原创绘制 | 光标箭头 + 左键按下徽标 |
| `nn_ic_es` | Lucide `log-out` | 控制中心「退出远控」 |
| `nn_ic_f4` | 原创绘制（圆底）+ Lucide `x` | 虚拟鼠标面板关闭钮 |
| `nn_ic_fb` | Lucide `keyboard` | 远控工具栏「键盘」 |
| `nn_ic_fk` | Lucide `volume-2` | 「声音」开（nn_ic_bz 选中态） |
| `nn_ic_fq` | 原创绘制 | 滚轮十字盘上的拖动小球 |
| `nn_ic_go` | 原创绘制 | 虚拟鼠标中键 按下 |
| `nn_ic_gp` | Lucide `usb` | 控制中心入口「外设与存储」 |
| `nn_ic_ho` | 原创绘制（圆底）+ Lucide `mouse` | 虚拟鼠标收起小球 |
| `nn_ic_hp` | Lucide `layout-dashboard` | 远控工具栏「展示所有窗口」 |
| `nn_ic_i6` | Lucide `eye` | 「仅观看」禁用态 |
| `nn_ic_ih` | 原创绘制 | 虚拟鼠标滚轮钮 常态（nn_ic_jb） |
| `nn_ic_iw` | Lucide `volume-2` | 「声音」禁用态 |
| `nn_ic_j5` | Lucide `expand` | 控制中心「全屏窗口」常态（nn_ic_eb） |
| `nn_ic_j6` | Lucide `picture-in-picture-2` | 「小窗模式」禁用态 |
| `nn_ic_k` | 原创绘制 | 指针模式右键 常态（nn_ic_ig） |
| `nn_ic_k2` | 原创绘制 | 指针模式中键 按下 |
| `nn_ic_ku` | 原创绘制 | 光标箭头 + 中键按下徽标 |
| `nn_ic_lc` | Lucide `rotate-cw-square` | 「旋转屏幕」禁用态 |
| `nn_ic_lg` | Lucide `monitor` | 控制中心入口「显示」 |
| `nn_ic_m7` | 原创绘制 | 虚拟鼠标滚轮钮 按下 |
| `nn_ic_mi` | Lucide `pencil` | 工具栏「批注」选中态（实心） |
| `nn_ic_mr` | 原创绘制 | 虚拟鼠标左键 常态（nn_ic_oi） |
| `nn_ic_mu` | 原创绘制 | 虚拟鼠标中键 常态（nn_ic_am） |
| `nn_ic_mw` | Lucide `shrink` | 「全屏窗口」选中态（已全屏） |
| `nn_ic_my` | Lucide `usb` | 外设图标淡色版（未引用，保留同名） |
| `nn_ic_nh` | Lucide `eye` | 控制中心「仅观看」（nn_ic_g1 常态） |
| `nn_ic_ns` | Lucide `volume-x` | 「声音」关（nn_ic_bz 常态） |
| `nn_ic_oo` | 原创绘制 | 滚轮十字盘（110dp 显示） |
| `nn_ic_pp` | 原创绘制 | 指针模式左键 常态（nn_ic_op） |
| `nn_ic_r0` | 原创绘制 | 指针模式中键 常态（nn_ic_eq） |
| `nn_ic_r2` | Lucide `chevron-left` | 控制中心子页返回箭头（12dp） |
| `nn_ic_re` | Lucide `shield-check` | 控制中心入口「安全」 |
| `nn_ic_ri` | Lucide `settings-2` | 远控工具栏「操作」 |
| `nn_ic_rk` | 原创绘制 | 虚拟鼠标下半身 按下 |
| `nn_ic_rl` | 原创绘制 | 虚拟鼠标右键 常态（nn_ic_pj） |
| `nn_ic_rn` | Lucide `picture-in-picture-2` | 控制中心「小窗模式」（nn_ic_cq 常态） |
| `nn_ic_rz` | 原创绘制 | 滚轮条拇指 按下 |
| `nn_ic_sb` | 原创绘制 | 指针模式左键 按下 |
| `nn_ic_sq` | Lucide `expand` | 「全屏窗口」禁用态 |
| `nn_ic_su` | Lucide `monitor-dot` | 远控工具栏「显示桌面」 |

## 位图资源

| 资源 | 来源 | 用途 |
| --- | --- | --- |
| `wallpaper_windows（webp 1440×810）` | 原创绘制（程序生成的抽象渐变） | 首页设备卡片封面（centerCrop） |
| `assets/cursors/ic_cursor_arrow.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：箭头 |
| `assets/cursors/ic_cursor_app_starting.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：后台忙（箭头+转圈） |
| `assets/cursors/ic_cursor_wait.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：忙（转圈） |
| `assets/cursors/ic_cursor_cross.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：十字 |
| `assets/cursors/ic_cursor_ibeam.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：文本 I 形 |
| `assets/cursors/ic_cursor_hand.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：手形链接 |
| `assets/cursors/ic_cursor_help.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：帮助（箭头+问号） |
| `assets/cursors/ic_cursor_no.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：禁止 |
| `assets/cursors/ic_cursor_person.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：选择人员 |
| `assets/cursors/ic_cursor_pin.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：选择位置 |
| `assets/cursors/ic_cursor_size_all.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：四向移动 |
| `assets/cursors/ic_cursor_size_ns.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：上下调整 |
| `assets/cursors/ic_cursor_size_we.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：左右调整 |
| `assets/cursors/ic_cursor_size_nesw.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：斜向调整 ↗↙ |
| `assets/cursors/ic_cursor_size_nwse.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：斜向调整 ↖↘ |
| `assets/cursors/ic_cursor_up_arrow.webp` | 原创绘制（60×60 透明 webp，热点在图片中心） | 远程光标：向上箭头 |

## Lucide 许可证（ISC）

```text
ISC License

Copyright (c) for portions of Lucide are held by Cole Bemis 2013-2022 as part of Feather (MIT). All other copyright (c) for Lucide are held by Lucide Contributors 2022.

Permission to use, copy, modify, and/or distribute this software for any
purpose with or without fee is hereby granted, provided that the above
copyright notice and this permission notice appear in all copies.

THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES
WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF
MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR
ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES
WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN
ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF
OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
```
