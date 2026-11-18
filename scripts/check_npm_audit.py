#!/usr/bin/env python3
"""Fail on every npm advisory except explicit, owned and unexpired exceptions."""

import json
import subprocess
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    completed = subprocess.run(
        ["npm", "audit", "--json"],
        cwd=ROOT / "frontend",
        capture_output=True,
        check=False,
        text=True,
    )
    try:
        report = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"npm audit did not return JSON: {completed.stderr.strip()}") from exc
    if report.get("error") or "vulnerabilities" not in report or "metadata" not in report:
        detail = report.get("message") or completed.stderr.strip() or "incomplete audit response"
        raise SystemExit(f"npm audit could not query the registry: {detail}")
    configured = json.loads((ROOT / ".security/npm-audit-exceptions.json").read_text())
    exceptions = {int(item["advisory"]): item for item in configured["exceptions"]}
    seen: set[int] = set()
    unapproved: list[str] = []
    for package, vulnerability in report.get("vulnerabilities", {}).items():
        for cause in vulnerability.get("via", []):
            if not isinstance(cause, dict):
                continue
            advisory = int(cause["source"])
            seen.add(advisory)
            exception = exceptions.get(advisory)
            if exception is None:
                unapproved.append(f"{package}: {cause['title']} ({advisory})")
            elif date.fromisoformat(exception["expires"]) < date.today():
                unapproved.append(f"{package}: exception {advisory} expired {exception['expires']}")
    stale = sorted(set(exceptions) - seen)
    if stale:
        unapproved.append(f"remove stale npm audit exceptions: {stale}")
    if unapproved:
        raise SystemExit("npm audit gate failed:\n- " + "\n- ".join(unapproved))
    print(f"npm audit gate passed with {len(seen)} explicit exception(s)")


if __name__ == "__main__":
    main()
