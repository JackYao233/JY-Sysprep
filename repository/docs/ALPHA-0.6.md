# JY Sysprep Alpha 0.6

在目标 Windows 的审核模式里，以管理员身份运行。先做好快照或备份。
Run as administrator in Windows Audit Mode. Take a snapshot or backup first.

**默认会正式封装。** 0.5 默认是测试模式，0.6 不再是。只想生成应答文件检查时，请在“基本设置”里勾选测试模式。
**Test mode is off by default.** Alpha 0.5 started in test mode; Alpha 0.6 runs Sysprep after you confirm. Select test mode on the basic settings page to generate the answer file only.

## 新功能 / What is new

- 封装前体检：BitLocker、更新、应用包、升级安装等，只检查，不修改系统。 / Read-only readiness checks before sealing.
- 配置方案：保存和导入向导里的设置，不保存密码。 / Save and load the wizard's settings; passwords are never saved.
- 部署背景：部署时显示自选图片。 / Show your own picture while Windows is being set up.
- 默认壁纸、关闭聚焦、清理任务栏默认固定项（Windows 11）、复制配置文件。 / Default wallpaper, Spotlight off, default taskbar pins removed (Windows 11), profile copy.
- 语言、区域、输入法和时区从目标系统读取。 / Regional settings are listed from the target system.

## 安全 / Security

- 应答文件只有管理员可读。创建账户时，封装成功并确认 Windows 已缓存后会删除它；没有删除时，日志会写明原因。 / The answer file is readable by administrators only. When an account is created, it is deleted after a successful seal once Windows has cached its own copy; otherwise the log says why it was kept.
- JY 的临时文件由 Windows 在下次启动时删除，不会带给新用户。 / JY's temporary files are deleted at the next startup.

## 限制 / Limits

- Windows 不在 C: 盘时禁止封装。 / Sealing is refused when Windows is not on drive C:.
- 只提供 x64。Vista 只支持单系统封装。 / x64 only. Windows Vista can only be sealed on a single-system computer.
- 验证范围见 GitHub 上的发布说明。 / See the GitHub release notes for the tested scope.
