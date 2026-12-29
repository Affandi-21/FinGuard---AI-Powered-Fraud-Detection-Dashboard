"""Results of the ML models, for analysts and admins."""
from fastapi import APIRouter, Depends

from app.deps import require_roles
from app.ml.store import DATASETS, latest_run

router = APIRouter(tags=["ML models"])


@router.get("/models")
def model_results(user=Depends(require_roles("analyst", "admin"))):
    """Newest test results on the synthetic data and on the Kaggle benchmark (null = not run yet)."""
    return {d: latest_run(d) for d in DATASETS}
