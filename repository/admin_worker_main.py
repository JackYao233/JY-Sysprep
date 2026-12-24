"""Windowless helper: deployment worker or explicit setup-image display roles."""
import sys


def power_action(action):
    from sysprep.executor import complete_power_action
    complete_power_action(action)


def run():
    if sys.argv[1:] == ["--setup-progress-restore"]:
        from utils.setup_progress import restore_main
        return restore_main()
    if sys.argv[1:] == ["--setup-background-early-launch"]:
        from utils.setup_background_runtime import early_launch
        return early_launch()
    if sys.argv[1:] == ["--setup-background-launch"]:
        from utils.setup_background_runtime import launch
        return launch()
    if sys.argv[1:] == ["--setup-background-display"]:
        from utils.setup_background_runtime import display
        return display()
    if len(sys.argv) == 3 and sys.argv[1] == "--setup-background-preview":
        from utils.setup_background_runtime import preview
        return preview(sys.argv[2])
    if sys.argv[1:] != ["--admin-deployment-worker"]:
        return 2
    sys._jy_windowless_worker = True
    from sysprep.admin_job import worker_main
    return worker_main(power_action=power_action)


if __name__ == "__main__":
    sys.exit(run())
