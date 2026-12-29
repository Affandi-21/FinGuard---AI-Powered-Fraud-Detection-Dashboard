"""FinGuard. Every script and the API import this package first, so a compiled library that Windows blocks is
explained here once, in plain words, instead of ending in a long traceback."""
import importlib

# The only compiled libraries FinGuard cannot run without. The ML libraries are needed for training only.
REQUIRED = {"psycopg2": "PostgreSQL driver", "pydantic_core": "data validation", "bcrypt": "password hashing"}


def load_error(name):
    """None if the library loads, otherwise the reason."""
    try:
        importlib.import_module(name)
    except Exception as e:                        # noqa: BLE001  (a blocked DLL can raise ImportError, OSError or the library's own error)
        return " ".join(str(e).split()) or type(e).__name__
    return None


def is_policy_block(reason):
    return "Application Control" in reason or "4551" in reason


for _name, _use in REQUIRED.items():
    _reason = load_error(_name)
    if _reason:
        raise SystemExit(f"\nFinGuard cannot start: the library '{_name}' ({_use}) could not be loaded.\n  Reason: {_reason[-200:]}\n" + (
            "  Windows Application Control blocked this file. Run the command again: Windows often allows the file later.\n"
            "  If it stays blocked, see docs/WINDOWS_BLOCKED_LIBRARIES.md\n" if is_policy_block(_reason)
            else "  Try:  python -m pip install -r requirements.txt\n"))
