#!/usr/bin/env python3
"""Fast, offline security checks used locally and by CI before network scanners."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def require(path: str, fragments: tuple[str, ...]) -> None:
    content = (ROOT / path).read_text(encoding="utf-8")
    missing = [fragment for fragment in fragments if fragment not in content]
    if missing:
        raise SystemExit(f"{path} is missing security baseline entries: {', '.join(missing)}")


def main() -> None:
    require(
        "frontend/nginx.prod.conf",
        ("Content-Security-Policy", "X-Content-Type-Options", "X-Frame-Options"),
    )
    require(
        "config/caddy/Caddyfile.prod",
        ("Strict-Transport-Security", "X-Content-Type-Options", "-Server"),
    )
    require(
        ".github/workflows/ci.yml",
        ("pip-audit", "check_npm_audit.py", "gitleaks", "image-ref", "sbom-action"),
    )
    env_example = (ROOT / ".env.prod.example").read_text(encoding="utf-8")
    if "CHANGE_ME" not in env_example:
        raise SystemExit(".env.prod.example must keep explicit placeholders for the startup guard")
    print("security baseline check passed")


if __name__ == "__main__":
    main()
