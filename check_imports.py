"""Tells you which project libraries your computer allows Python to load.
Run:  python check_imports.py"""
import importlib

GROUPS = {
    "Needed to run FinGuard": ["psycopg2", "pydantic_core", "bcrypt", "sqlalchemy", "dotenv", "jose", "fastapi", "uvicorn", "pymongo", "faker"],
    "Only needed to train the models yourself": ["numpy", "pandas", "sklearn.ensemble", "xgboost"],
}
for i, (title, names) in enumerate(GROUPS.items()):
    print(f"\n{title}")
    blocked = 0
    for name in names:
        try:
            importlib.import_module(name)
            print(f"  OK           {name}")
        except Exception as e:                    # noqa: BLE001
            blocked += 1
            print(f"  NOT LOADED   {name}: {' '.join(str(e).split())[-120:]}")
    if blocked:
        print("  -> See docs/WINDOWS_BLOCKED_LIBRARIES.md" if i == 0 else
              "  -> No problem: FinGuard uses the models delivered with the project.")
