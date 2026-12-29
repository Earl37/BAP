import shutil
from datetime import date
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
RUN_DATE = date(2026, 11, 30)


@pytest.fixture(scope="session")
def home(tmp_path_factory):
    """A private copy of the project folder with synthetic sources, so tests never touch real data."""
    root = tmp_path_factory.mktemp("cat")
    shutil.copytree(REPO / "config", root / "config")
    (root / "src/data").mkdir(parents=True)
    shutil.copy(REPO / "src/data/views.sql", root / "src/data/views.sql")
    patch = pytest.MonkeyPatch()
    patch.setenv("CAT_ENV", "demo")
    from src.data import generate_sample, steps, store
    for module in (store, steps, generate_sample):
        patch.setattr(module, "ROOT", root)
    generate_sample.main()
    yield root
    patch.undo()


@pytest.fixture(scope="session")
def finished(home):
    """One full pipeline run shared by the tests that inspect its outputs."""
    from src.data.run_pipeline import run
    return run(RUN_DATE)
