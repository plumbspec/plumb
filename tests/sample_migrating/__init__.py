"""A project shaped like one whose fixtures cost ~0.8s each under the board (``dev07-1-3-nfr1``).

Fifty production roots, each a single file, and a fixture that applies a hundred migration files
before every test. Each file the fixture opens is checked against the production surface; when that
check started afresh in every window, it was the largest cost in the suite.
"""

from pathlib import Path

HERE = Path(__file__).parent
ROOTS = sorted((HERE / "roots").glob("*.py"))
MIGRATIONS = sorted((HERE / "migrations").glob("*.sql"))


def apply_migrations():
    """What the fixture does: read every migration, in order."""
    return [path.read_text() for path in MIGRATIONS]
