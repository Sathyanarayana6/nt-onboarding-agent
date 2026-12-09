import pytest

from onboarding.domain.review.rules import (
    FileProgress,
    MakerChecker,
    NotReady,
    check_go_live_approver,
    check_mapping_approver,
    check_ready,
)


def test_mapping_approver_must_differ_from_proposer() -> None:
    check_mapping_approver("ben", "system:mapping-agent")
    with pytest.raises(MakerChecker):
        check_mapping_approver("ana", "ana")


def test_go_live_approver_must_not_have_reviewed() -> None:
    check_go_live_approver("lou", {"ana", "ben"})
    with pytest.raises(MakerChecker):
        check_go_live_approver("ben", {"ana", "ben"})


def test_ready_lists_every_open_item() -> None:
    check_ready([FileProgress("f1", "IN_REVIEW", 0, 0)])
    with pytest.raises(NotReady, match="no files"):
        check_ready([])
    with pytest.raises(NotReady) as e:
        check_ready(
            [FileProgress("f1", "IN_REVIEW", 2, 0), FileProgress("f2", "MAPPING_PROPOSED", 0, 3)]
        )
    msg = str(e.value)
    assert "2 ERROR rows" in msg and "f2 is MAPPING_PROPOSED" in msg and "3 WARN rows" in msg
