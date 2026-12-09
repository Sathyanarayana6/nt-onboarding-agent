import pytest

from onboarding.domain.validation.identifiers import (
    cusip_check_digit,
    cusip_to_us_isin,
    is_valid_cusip,
    is_valid_isin,
)


@pytest.mark.parametrize(
    "isin",
    ["US0378331005", "US5949181045", "GB0002634946", "DE0007164600", "AU0000XVGZA3"],
)
def test_known_valid_isins(isin: str) -> None:
    assert is_valid_isin(isin)


@pytest.mark.parametrize("isin", ["US0378331006", "US037833100", "XX!378331005", ""])
def test_invalid_isins(isin: str) -> None:
    assert not is_valid_isin(isin)


@pytest.mark.parametrize("cusip", ["037833100", "594918104", "38259P508"])
def test_known_valid_cusips(cusip: str) -> None:
    assert is_valid_cusip(cusip)
    assert cusip_check_digit(cusip[:8]) == cusip[8]


def test_cusip_to_isin_matches_published_value() -> None:
    assert cusip_to_us_isin("037833100") == "US0378331005"
    assert not is_valid_cusip("037833101")
