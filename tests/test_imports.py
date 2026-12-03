"""Every module of the bot imports cleanly, the start-up file included.

Why this exists: nothing else in the tests loads flavrpromo/__main__.py, so a syntax error there (a
bad merge left one in on 2026-12-03) passed every test and the Docker build, and only showed when the
container started. Importing is cheap and catches that whole kind of mistake."""
import importlib
import pkgutil

import flavrpromo


def test_every_module_imports():
    names = [m.name for m in pkgutil.walk_packages(flavrpromo.__path__, "flavrpromo.")]
    assert "flavrpromo.__main__" in names
    for name in names:
        importlib.import_module(name)


def test_no_merge_markers_left_in_the_code():
    from pathlib import Path
    root = Path(flavrpromo.__file__).parent.parent
    for path in [*root.glob("flavrpromo/**/*.py"), *root.glob("docs/*.md"), *root.glob("*.yml"), *root.glob("*.md")]:
        text = path.read_text("utf-8", errors="replace")
        assert "\n<<<<<<< " not in text and "\n>>>>>>> " not in text, f"merge markers in {path}"
