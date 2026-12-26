# JY Sysprep

Windows Sysprep automation with a graphical wizard and a text interface.

Windows 系统封装工具，提供图形向导及文本模式。

[Website / 官网](https://jackyao233.github.io/JY-Sysprep/) · [Releases / 下载](https://github.com/JackYao233/JY-Sysprep/releases) · [Source / 源码](repository/) · [Issues](https://github.com/JackYao233/JY-Sysprep/issues)

## Alpha 0.6 (pre-release / 预发布版)

Alpha 0.6 checks the system before sealing, saves and loads your settings, and no longer leaves account passwords or its own temporary files in the deployed system. It is one **x64 EXE**, approximately **16.3 MB**; Python and VMware Tools are not needed on the target system.

Alpha 0.6 新增封装前体检、配置方案的保存和导入，并且不再把账户密码和自己的临时文件留在部署好的系统里。程序是约 **16.3 MB 的单个 x64 EXE**，目标系统无需安装 Python 或 VMware Tools。

> **Test mode is now off by default.** Alpha 0.5 started in test mode. Alpha 0.6 runs Sysprep after you confirm. Select test mode yourself if you only want to generate and review the answer file.
>
> **默认不再是测试模式。** 0.5 默认只生成应答文件，0.6 在你确认后会直接正式封装。只想先检查应答文件时，请手动勾选测试模式。

**Upgrading from Alpha 0.5?** Read the [release notes](repository/docs/RELEASE-NOTES-Alpha-0.6.en.md) first, especially if you created accounts with it.

**从 Alpha 0.5 升级？** 请先看[发布说明](repository/docs/RELEASE-NOTES-Alpha-0.6.zh-CN.md)，用 0.5 创建过账户的尤其要看。

> **Known problem: leave the default wallpaper empty.** On **Windows Vista and Server 2008**, a system sealed with a default wallpaper **does not start** after deployment. On Windows 8 and later the wallpaper is not shown with the default settings. Without a default wallpaper nothing is affected. [Details](repository/docs/RELEASE-NOTES-Alpha-0.6.en.md#known-problems)
>
> **已知问题：请不要设置默认壁纸。** 在 **Vista 和 Server 2008** 上，选了默认壁纸再封装，部署后的系统**无法启动**。Windows 8 以后的系统在默认设置下不显示这张壁纸。不选默认壁纸就不受影响。[详细说明](repository/docs/RELEASE-NOTES-Alpha-0.6.zh-CN.md#已知问题)

- Read-only readiness checks before sealing: BitLocker, pending updates, apps installed for one user only, upgraded installations and more. / 封装前体检：BitLocker、更新、应用包、升级安装等，只检查，不修改系统。
- Save the wizard's settings to a file and load them later; passwords are never saved. / 保存和导入配置方案，不保存密码。
- The answer file is readable by administrators only. When an account is created, it is deleted after a successful seal. / 应答文件只有管理员可读；创建账户时，封装成功后会删除。
- Optional pictures: deployment background and default wallpaper (see the known problem above). / 可选图片：部署背景、默认壁纸（见上面的已知问题）。
- Turn off Windows Spotlight, remove default taskbar pins (Windows 11), copy the Administrator profile to new users. / 关闭聚焦、清理任务栏默认固定项（Windows 11）、复制配置文件。
- Language, region, input method and time zone are listed from the target system. / 语言、区域、输入法和时区从目标系统读取。
- Six-step GUI; press **F8** to switch to the text interface. / 六步图形向导，F8 切换文本模式。
- Sealing is refused when Windows is not on drive C:. / Windows 不在 C: 盘时禁止封装。

## Quick start / 使用方法

1. Download `JY.Sysprep.Alpha.0.6.x64.exe` from Releases and compare its SHA256 with the accompanying checksum file.
2. Take a snapshot or backup, then run it as administrator in the target Windows **Audit Mode** environment.
3. Read the readiness checks on the first page and fix the items marked as required.
4. To review the answer file first, **select test mode** on the basic settings page and run once. Nothing is sealed in test mode.
5. Clear test mode, check every setting on the last page and confirm. **Sysprep starts after you confirm.**

从 Releases 下载 EXE 和校验文件，先做好快照或备份，再在目标系统的审核模式中以管理员身份运行。
第一页会显示体检结果，标为“必须处理”的要先处理。
想先检查应答文件，请在“基本设置”里**手动勾选测试模式**运行一次；取消勾选后，**在最后一页确认就会正式封装**。
`--gui` / `--tui` 可直接指定界面。首次启动需要自动释放内置资源，无需手动解压。

SHA256:

```text
7A62C69C227E3190610F5903C7F80C0046CB778980E4CC2A1F2C1558A3063272
```

## VM validation / 虚拟机验收

On 2026-12-24 this build was sealed and deployed once on each of 16 virtual machines, with settings loaded from a file and one account created:

2026-12-24，这个程序在 16 台虚拟机上各完整封装并部署了一次，设置从方案文件导入，并创建了一个账户：

| Client / 客户端 | Server / 服务器 |
| --- | --- |
| Vista SP2; Windows 7, 8, 8.1, 10 22H2, 11 23H2 / 24H2 / 25H2 | Server 2008 SP2, 2008 R2, 2012, 2012 R2, 2016, 2019, 2022, 2025 |

These were clean, single-system x64 virtual machines. Multiboot and customized systems, Server Core, domain environments, configured server roles, x86 and ARM64 were not tested in this round. Vista deployment is single-system only. Results do not cover every build or option combination.

以上都是原版、单系统的 x64 虚拟机。多系统启动、定制过的系统、Server Core、域环境、已配置的服务器角色、x86 和 ARM64 这一轮没有测。Vista 只支持单系统封装。结果不代表所有 Build 和选项组合均已验证。

[Results / 测试结果](repository/docs/ALPHA-0.6-VM-RESULTS-2026-12-22.md) · [Release notes](repository/docs/RELEASE-NOTES-Alpha-0.6.en.md) · [发布说明](repository/docs/RELEASE-NOTES-Alpha-0.6.zh-CN.md)

## Development / 开发

Open **`repository/`** in PyCharm. The single-file build uses an isolated **Python 3.6.8 x64** environment with pinned PyInstaller 3.6 dependencies and verified app-local runtime files. Normal usage of the release does not require this build environment.

在 PyCharm 中打开 `repository/`。单文件构建使用独立 Python 3.6.8 x64 环境；使用发行 EXE 无需配置开发环境。

[Build instructions / 构建说明](repository/docs/ALPHA-0.6-BUILD.md) · [Test execution boundaries / 测试执行边界](repository/TESTING.md)

Do not run deployment flows or the full test suite on an everyday host. Use an isolated, disposable VM with a recoverable snapshot. Answer files can contain account passwords; keep generated files and diagnostic logs out of Git.

正式封装及完整测试套件仅在可恢复快照的隔离虚拟机中执行。应答文件可能包含密码，请勿上传生成的应答文件或真实诊断日志。
