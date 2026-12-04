"""Screenshot every page for every role into screenshots/ (needs `make run` + seeded data).

    python tests/take_screenshots.py [http://localhost:5050]
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests.browser_tour import tour  # noqa: E402

if __name__ == "__main__":
    base = sys.argv[1] if len(sys.argv) > 1 else "http://localhost:5050"
    out = ROOT / "screenshots"
    out.mkdir(exist_ok=True)
    problems = tour(base, shots=out)
    print(f"{len(list(out.glob('*.png')))} screenshots in {out.relative_to(ROOT)}/")
    for p in problems:
        print("PROBLEM:", p)
    sys.exit(1 if problems else 0)
