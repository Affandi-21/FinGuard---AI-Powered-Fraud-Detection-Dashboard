# "An Application Control policy has blocked this file"

Windows (usually Smart App Control) blocks program files that are unsigned and that Microsoft's cloud service does not
recognise. Many Python libraries contain such files. The decision is made per file and can change, so a command can work
once and fail later. [Microsoft offers no exception for a single app](https://support.microsoft.com/windows/smart-app-control-faq-285ea03d-fa88-4d56-882e-6698afdb7003).
You do not need to turn Windows security off for FinGuard.

## What FinGuard does about it

- **Running the app** uses no ML library. The trained trees of all three models are stored as text in `models/*.json` and scored
  in plain Python (`app/ml/trees.py`). An automated test checks that the scores equal those of scikit-learn and XGBoost.
- **`python app/ml/train.py`** trains with scikit-learn and XGBoost if Windows lets them load. If one is blocked, the model delivered
  with the project takes its place and is tested on your data. It was trained with the same libraries.
- `python check_imports.py` lists what loads on your computer.

## If a library FinGuard needs is blocked

Only three compiled libraries are required: `psycopg2`, `pydantic_core` and `bcrypt`. FinGuard then stops and names the library.

1. Run the command again, or restart the computer and try again.
2. Install the file again: `python -m pip install --force-reinstall --no-cache-dir psycopg2-binary` (or `pydantic-core`, or `bcrypt`).
3. Last resort: run the Python part in Ubuntu under WSL (`wsl --install`), where this Windows check does not apply to Linux files.
   Create a new environment there. PostgreSQL and MongoDB can stay on Windows if WSL uses mirrored networking. This way was not tested.
