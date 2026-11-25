# 无障碍替代方案调研

已连接的 Android 16 手机允许 ADB shell 访问 /dev/uhid，并提供 Android hid 命令。该命令通过 ADB shell 在手机本地注册虚拟 HID 设备，并不要求 Windows 提供 USB gadget 模式。断开 ADB 或退出 hid 进程时设备会注销。

这是早期替代方案的调研记录。当前控制层已使用 ADB/HID，系统指针外观由 Android 控制；v0.6.0 已移除旧无障碍服务和自定义悬浮指针实现，手机 App 仅负责区域截图、保存和分享。系统指针坐标、返回边缘、按键释放与断线清理仍由电脑端处理，不同机型的兼容性需要实机验证。
