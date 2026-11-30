"""監査の設定・指摘・実行の型。"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from auto_developer.audit.family import verify_model_independence

VALID_SEVERITIES: frozenset[str] = frozenset({"P0", "P1", "P2", "INFO"})


VALID_STATUSES: frozenset[str] = frozenset(
    {
        "REPORTED",
        "VERIFIED_RED",
        "DISPATCHED",
        "RESOLVED",
        "REJECTED",
        "BACKLOGGED",
        "NOTED",
        "ESCALATED",
        "DUPLICATE",
    }
)


@dataclass
class AuditConfig:
    """独立監査の設定とモデル独立性検証を保持する設定モデル。"""

    maker_model: str
    auditor_model: str
    allow_same_model_override: bool = False
    baseline_commit: str | None = None
    maker_family: str | None = None
    auditor_family: str | None = None

    def validate(self) -> bool:
        ok, reason = verify_model_independence(
            self.maker_model,
            self.auditor_model,
            self.allow_same_model_override,
            maker_family=self.maker_family,
            auditor_family=self.auditor_family,
        )
        if not ok:
            raise ValueError(reason)
        return True


@dataclass
class AuditFinding:
    """独立監査役（外部または自動）によって報告された指摘モデル。"""

    finding_id: str
    severity: str
    spec_reference: str
    location: str
    description: str
    reproduction_test_code: str
    status: str = "REPORTED"
    red_verification_reason: str | None = None
    red_verification_output: str | None = None
    before_commit_sha: str | None = None
    code_hash: str | None = None
    auditor_model: str | None = None
    baseline_commit: str | None = None
    target_commit: str | None = None
    target_tree_sha: str | None = None
    spec_sha256: str | None = None
    diff_sha256: str | None = None
    raw_prompt_hash: str | None = None
    raw_response_hash: str | None = None
    fallback_occurred: bool = False
    fallback_from: str | None = None
    streak: int | None = None
    # NOTE: auditor_model は監査ランナー設定で渡されたモデル識別子の記録値であり、
    # 外部プロバイダーの実行時同一性を暗号学的に証明するものではない (HHH.2)。

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AuditFinding:
        return cls(
            finding_id=data["finding_id"],
            severity=data["severity"],
            spec_reference=data["spec_reference"],
            location=data["location"],
            description=data["description"],
            reproduction_test_code=data["reproduction_test_code"],
            status=data.get("status", "REPORTED"),
            red_verification_reason=data.get("red_verification_reason"),
            red_verification_output=data.get("red_verification_output"),
            before_commit_sha=data.get("before_commit_sha"),
            code_hash=data.get("code_hash"),
            auditor_model=data.get("auditor_model"),
            baseline_commit=data.get("baseline_commit"),
            target_commit=data.get("target_commit"),
            target_tree_sha=data.get("target_tree_sha"),
            spec_sha256=data.get("spec_sha256"),
            diff_sha256=data.get("diff_sha256"),
            raw_prompt_hash=data.get("raw_prompt_hash"),
            raw_response_hash=data.get("raw_response_hash"),
            fallback_occurred=data.get("fallback_occurred", False),
            fallback_from=data.get("fallback_from"),
            streak=data.get("streak"),
        )


class AuditRunner:
    """外部監査結果または静的・動的解析指摘を受け取り、構造化された AuditFinding を生成・検証する。"""

    def parse_findings(self, records: list[dict[str, Any]]) -> list[AuditFinding]:
        findings: list[AuditFinding] = []
        required_fields = {
            "finding_id",
            "severity",
            "spec_reference",
            "location",
            "description",
            "reproduction_test_code",
        }

        for record in records:
            missing = required_fields - record.keys()
            if missing:
                raise ValueError(f"Record is missing required fields: {sorted(missing)}")

            severity = record["severity"]
            if severity not in VALID_SEVERITIES:
                raise ValueError(
                    f"Invalid severity '{severity}'. Must be one of {sorted(VALID_SEVERITIES)}"
                )

            repro_code = record["reproduction_test_code"]
            if not repro_code or not repro_code.strip():
                raise ValueError("reproduction_test_code must not be empty or whitespace")

            status = record.get("status", "REPORTED")
            if status not in VALID_STATUSES:
                raise ValueError(
                    f"Invalid status '{status}'. Must be one of {sorted(VALID_STATUSES)}"
                )

            findings.append(
                AuditFinding(
                    finding_id=record["finding_id"],
                    severity=severity,
                    spec_reference=record["spec_reference"],
                    location=record["location"],
                    description=record["description"],
                    reproduction_test_code=repro_code,
                    status=status,
                )
            )

        return findings

    def run_audit(self, audit_input: Any) -> list[AuditFinding]:
        """監査入力を受け取り、構造化された指摘リストを返す。"""
        if isinstance(audit_input, list):
            return self.parse_findings(audit_input)
        raise TypeError(f"Unsupported audit input type: {type(audit_input).__name__}")
