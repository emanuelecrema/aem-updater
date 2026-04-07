from context import build_app_context
from cli.commands import run_cli

def main() -> int:
    ctx = build_app_context()

    try:
        return run_cli(ctx)
    except KeyboardInterrupt:
        ctx.logger.warning("Esecuzione interrotta dall'utente.")
        return 130
    except Exception as exc:
        ctx.logger.exception("Errore non gestito: %s", exc)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())