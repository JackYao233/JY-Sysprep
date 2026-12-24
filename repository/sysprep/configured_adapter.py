from sysprep.adapter import SysprepAdapter
from sysprep.executor import run_sysprep
from sysprep.unattend.generator import generate
import sys


class ConfiguredWindowsAdapter(SysprepAdapter):
    def __init__(self, context, name):
        super().__init__(context)
        self.name = name
        self._unattend_path = None

    def check_support(self):
        return self.context.family == self.name

    def prepare(self):
        config = getattr(self.context, "sysprep_config", None)
        if not config:
            raise RuntimeError("未确认封装配置，已取消执行。")
        if not config.test_only and not self.context.is_admin:
            raise PermissionError("请以管理员身份运行 JY Sysprep。")
        if config.wallpaper_path:
            from sysprep.wallpaper import read_wallpaper
            read_wallpaper(config.wallpaper_path)
        if config.setup_background_path:
            from sysprep.wallpaper import read_wallpaper
            read_wallpaper(config.setup_background_path)
        if not config.test_only and config.copy_profile:
            from sysprep.profile_copy import validate_profile_source
            validate_profile_source()
        if not config.test_only:
            from core.logger import logger
            from sysprep.log_migration import migrate_desktop_logs
            migration = migrate_desktop_logs(logger=logger)
            if config.copy_profile and migration["failures"]:
                raise RuntimeError("旧桌面日志无法全部归档；为避免继承到新用户，已停止封装。请关闭占用日志的程序后重试。")
        print(f"正在为 {self.name} 准备封装配置。")

    def generate_unattend(self):
        if not self.context.sysprep_config.test_only:
            from core.logger import logger
            from sysprep.answer_file import remove_stale_job_answers
            remove_stale_job_answers(logger)
        self._unattend_path = generate(self.context, self.context.sysprep_config)
        print(f"已生成应答文件：{self._unattend_path}")

    def cleanup(self):
        if self.context.sysprep_config.test_only:
            print("测试模式已完成：未执行 Sysprep。")
            if self.context.sysprep_config.uses_local_account():
                print("测试文件中的账户密码已替换为占位文字，不能用于实际部署。")
            print("未复制壁纸或写入聚焦策略；测试 XML 中的壁纸路径为正式执行时的计划路径。")
            print("部署背景图片与辅助程序也未写入系统；测试 XML 仅展示计划启动命令。")
            return
        if self.context.sysprep_config.disable_spotlight:
            from sysprep.spotlight import apply_spotlight
            apply_spotlight(self.context)
        from sysprep.taskbar import prepare_taskbar_inheritance
        prepare_taskbar_inheritance(self.context, self.context.sysprep_config)
        run_sysprep(
            self.context.sysprep_config.mode,
            self.context.sysprep_config.completion_action,
            self._unattend_path,
            isolate=(self.context.family in ("Windows 11", "Windows Server 2025")
                     and getattr(sys, "_jy_worker_capable", False)),
        )
