#!/usr/bin/env python3
import py_compile, sys
from pathlib import Path

root = Path(__file__).resolve().parent.parent
errors = []
count = 0
for py_file in sorted(root.rglob("*.py")):
    if ".git" in py_file.parts:
        continue
    try:
        py_compile.compile(str(py_file), doraise=True)
        count += 1
    except Exception as e:
        errors.append(f"{py_file}: {e}")

if errors:
    print("❌ Syntax errors found:", *errors, sep="\n")
    sys.exit(1)
print(f"✅ All {count} Python modules compiled cleanly.")
