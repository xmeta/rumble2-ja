"""Windows entry point for the separately packaged Haas Lite preview."""
from __future__ import annotations

from importlib.metadata import version
from pathlib import Path
import re
import sys
import traceback

from windows_haas_onnx_main import configure_haas_runtime, startup_report

HOOKS = frozenset({"--veloapp-install", "--veloapp-updated", "--veloapp-obsolete", "--veloapp-uninstall"})
STABLE_VERSION = re.compile(r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)")


def run_sdk(args: list[str]) -> None:
    if not getattr(sys, "frozen", False) or version("velopack") != "1.2.161":
        raise RuntimeError("Haas Lite requires the frozen Velopack 1.2.161 runtime")
    from velopack import App
    App().set_auto_apply_on_startup(False).set_args(args).run()


def main(argv: list[str] | None = None) -> int:
    configure_haas_runtime()
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "--verify-onnx-candidate":
        return startup_report(Path(args[1]))
    if args:
        if (len(args) != 2 or args[0] not in HOOKS or len(args[1]) > 64
                or not STABLE_VERSION.fullmatch(args[1])):
            return 2
        try:
            run_sdk(args)
        except Exception:
            return 1
        return 0  # Defensive: even if SDK returns, a fast hook never opens a GUI.
    try:
        run_sdk([])
    except Exception:
        from windows_main import show_error, windows_user_data_dir
        details = traceback.format_exc()
        log = windows_user_data_dir() / "last-error.log"
        try:
            log.parent.mkdir(parents=True, exist_ok=True)
            log.write_text(details, encoding="utf-8")
        except OSError:
            show_error("アプリの起動処理に失敗しました。\n\nログを保存できませんでした。\n" + details[-750:])
        else:
            show_error("アプリの起動処理に失敗しました。\n\nログ: " + str(log))
        return 1
    from windows_main import main as start_windows
    start_windows()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
