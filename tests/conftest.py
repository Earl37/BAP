import pytest

from src.data.generate_synthetic import generate
from src.governance.store import Store, load_config
from src.pipeline import ORDER, run_stage


@pytest.fixture(scope="session")
def run(tmp_path_factory):
    """Run the whole pipeline once on synthetic data and share the result."""
    mp = pytest.MonkeyPatch()
    root = tmp_path_factory.mktemp("cat")
    mp.setenv("CAT_HASH_KEY", "test-key-0123456789")
    mp.setenv("CAT_DATA_DIR", str(root / "data"))
    mp.setenv("CAT_GX_DIR", str(root))
    store = Store()
    truth = generate(load_config("pipeline"), store.root / "raw")
    results = {s: run_stage(store, s) for s in ORDER}
    yield store, truth, results
    mp.undo()
