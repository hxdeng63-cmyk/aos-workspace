#!/usr/bin/env python3
"""Local Windows setup hook. No session control, setup installation or tree writes."""
from pathlib import Path
import sys

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import aos_context
import resolve_project as identity


def main():
    try:
        identity.require(len(sys.argv) == 1, "不允许指定其他工作区")
        result = aos_context.context(setup=True)
    except identity.ERRORS as exc:
        print("AOS STOP", identity.failure(exc)["error"], file=sys.stderr)
        return 2
    for warning in result["warnings"]:
        print("AOS WARN", warning, file=sys.stderr)
    if result["optional_missing"]:
        # Keep the READY line on stdout compatible with existing setup consumers.
        print("AOS OPTIONAL", *result["optional_missing"], file=sys.stderr)
    print("AOS READY" if result["ready"] else "AOS DEGRADED",
          result["repository"], "->", result["project"], "skills", len(result["skills"]))
    return 0 if result["ready"] else 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
