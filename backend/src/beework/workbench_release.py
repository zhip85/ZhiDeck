"""Workbench version gate: release lookup and the client-version decision (T-203/BC-01-E-MVP, PLAN 3.4).

The decision is the server-side basis for the forced-upgrade page. Only ``x.y.z`` numeric versions are
accepted and compared numerically per part, so 1.10.0 is newer than 1.9.0. Device identity is BC-01-A's job:
its handshake calls ``evaluate_client_version`` with the certificate's device reference.
"""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from beework.models import AUDIT_ACTION_DESCRIPTIONS
from beework.models.workbench_release import (
    WorkbenchHandshake,
    WorkbenchRelease,
    WorkbenchVersionPolicy,
)

AUDIT_ACTION_DESCRIPTIONS.update({
    "workbench_release.registered": "登记 Workbench 发布版本",
    "workbench_min_version.updated": "设置 Workbench 最低版本",
})

POLICY_SCOPE = "global"
ALLOW = "allow"
UPGRADE_REQUIRED = "upgrade_required"

_SEMVER = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")


def normalize_version(value: str) -> str:
    """Return the stripped version or raise ValueError when it is not ``major.minor.patch``."""
    value = value.strip()
    if not _SEMVER.match(value):
        raise ValueError("版本号须为 主.次.修订 的数字格式，例如 1.2.0")
    return value


def parse_version(value: str) -> tuple[int, int, int]:
    major, minor, patch = normalize_version(value).split(".")
    return int(major), int(minor), int(patch)


def latest_release(db: Session) -> WorkbenchRelease | None:
    releases = list(db.scalars(select(WorkbenchRelease)))
    return max(releases, key=lambda release: parse_version(release.version), default=None)


@dataclass(frozen=True)
class VersionDecision:
    decision: str
    client_version: str
    min_version: str | None
    latest_version: str | None
    upgrade_url: str | None


def evaluate_client_version(
    db: Session, *, tenant_id: UUID, user_id: UUID | None, device_ref: str, client_version: str
) -> VersionDecision:
    """Decide allow / upgrade_required and store the handshake record in the caller's transaction.

    A client equal to the minimum version is allowed; no configured minimum means no gate.
    """
    client = normalize_version(client_version)
    policy = db.get(WorkbenchVersionPolicy, POLICY_SCOPE)
    min_version = policy.min_version if policy is not None else None
    latest = latest_release(db)
    blocked = min_version is not None and parse_version(client) < parse_version(min_version)
    decision = UPGRADE_REQUIRED if blocked else ALLOW
    db.add(
        WorkbenchHandshake(
            tenant_id=tenant_id,
            user_id=user_id,
            device_ref=device_ref,
            client_version=client,
            min_version=min_version,
            decision=decision,
        )
    )
    return VersionDecision(
        decision=decision,
        client_version=client,
        min_version=min_version,
        latest_version=latest.version if latest is not None else None,
        upgrade_url=latest.download_url if blocked and latest is not None else None,
    )
