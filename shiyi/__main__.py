"""时译入口：python -m shiyi

支持自动重启：当引导对话框完成后，会通过 QApplication.exit(RESTART_EXIT_CODE)
触发重启，主程序检测退出码后用子进程重新启动自身。
"""

import os
import sys
import subprocess


# 引导对话框完成后的重启退出码（需与 welcome_wizard.RESTART_EXIT_CODE 一致）
RESTART_EXIT_CODE = 1001


def main():
    from PySide6.QtWidgets import QApplication
    from shiyi.config import config
    from shiyi.logo import load_logo_icon
    from shiyi.ui.settings_window import SettingsWindow

    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setWindowIcon(load_logo_icon(256))
    app.setQuitOnLastWindowClosed(False)

    # 首次启动检测：未完成引导则先显示欢迎对话框
    if not config.get('first_run_completed', False):
        from shiyi.ui.welcome_wizard import WelcomeWizard
        wizard = WelcomeWizard()
        # wizard._finish() 会通过 QApplication.exit(RESTART_EXIT_CODE) 触发重启
        wizard.exec()

    start_in_tray = any(a in ('--tray', '--background', '-b') for a in sys.argv[1:])
    window = SettingsWindow()
    if start_in_tray:
        window.hide()
        window.notify_background_ready()
    else:
        window.show()
    exit_code = app.exec()
    # 保存窗口状态（如有需要）
    if exit_code == RESTART_EXIT_CODE:
        # 用子进程重启，传递相同参数
        # 注意：用 sys.executable 确保使用相同 Python 解释器
        subprocess.Popen([sys.executable, '-m', 'shiyi'] + sys.argv[1:])
        sys.exit(0)
    sys.exit(exit_code)


if __name__ == '__main__':
    main()
