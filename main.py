from context import build_app_context
from gui.app import launch_gui

def main() -> int:
    ctx = build_app_context()
    ctx.logger.info("Starting AEM Updater GUI application")

    try:
        exit_code = launch_gui(ctx)
        ctx.logger.info("Application terminated with exit code %s", exit_code)
        return exit_code
    except KeyboardInterrupt:
        ctx.logger.warning("Manual interruption received.")
        return 130
    except Exception as exc:
        ctx.logger.exception("Fatal error: %s", exc)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())