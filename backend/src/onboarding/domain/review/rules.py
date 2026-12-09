"""Review rules: maker-checker and readiness for go-live. Pure functions, no I/O.

Two people are always involved:
- A mapping is approved by someone other than whoever proposed or last edited it.
- A case is approved for go-live by a lead who did none of the review work on it
  (no mapping approval, no row correction or acceptance, did not submit it).
"""

from __future__ import annotations

from dataclasses import dataclass


class MakerChecker(PermissionError):
    """The same person cannot both do and approve a piece of work."""


class NotReady(ValueError):
    """The case still has work left before it can be submitted or approved."""


def check_mapping_approver(approver: str, proposed_by: str) -> None:
    if approver == proposed_by:
        raise MakerChecker("you proposed or edited this mapping; another person must approve it")


def check_go_live_approver(approver: str, reviewers: set[str]) -> None:
    if approver in reviewers:
        raise MakerChecker(
            "you worked on this case (mapping, rows or submission); "
            "a lead who did not review it must approve go-live"
        )


@dataclass(frozen=True)
class FileProgress:
    file_id: str
    status: str
    open_errors: int  # ERROR rows not yet corrected to OK/WARN
    open_warnings: int  # WARN rows neither accepted nor corrected


def check_ready(files: list[FileProgress]) -> None:
    """Every file transformed, every ERROR fixed and every WARN looked at."""
    if not files:
        raise NotReady("the case has no files")
    problems = []
    for f in files:
        if f.status != "IN_REVIEW":
            problems.append(f"file {f.file_id} is {f.status}, not IN_REVIEW")
        if f.open_errors:
            problems.append(f"file {f.file_id} has {f.open_errors} ERROR rows to correct")
        if f.open_warnings:
            problems.append(f"file {f.file_id} has {f.open_warnings} WARN rows to review")
    if problems:
        raise NotReady("; ".join(problems))
