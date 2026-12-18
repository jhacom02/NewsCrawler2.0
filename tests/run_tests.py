from __future__ import annotations

import importlib.util
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main() -> int:
    files = list((ROOT / "admin" / "tests").glob("test_*.py"))
    files += list((ROOT / "tests").glob("test_*.py"))
    passed = 0
    failed = 0
    for path in files:
        if path.name == "run_tests.py":
            continue
        spec = importlib.util.spec_from_file_location(path.stem, path)
        if spec is None or spec.loader is None:
            continue
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        for name in sorted(dir(module)):
            if not name.startswith("test_"):
                continue
            fn = getattr(module, name)
            if not callable(fn):
                continue
            try:
                if fn.__code__.co_argcount:
                    with tempfile.TemporaryDirectory() as directory:
                        fn(Path(directory))
                else:
                    fn()
            except Exception:
                failed += 1
                print(f"FAIL {path.name} {name}")
                traceback.print_exc()
            else:
                passed += 1
                print(f"PASS {path.name} {name}")
    print(f"TOTAL {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
