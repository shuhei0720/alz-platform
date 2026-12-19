from __future__ import annotations

import datetime

import pytest

from alzkit import exemptions
from alzkit.__main__ import main
from alzkit.paths import RepoPaths

TODAY = datetime.date(2027, 3, 1)


def _item(name: str, expires: str | None = None) -> dict:
    return {"name": name, "expires": expires} if expires else {"name": name}


@pytest.mark.req("FR-GOV-04")
def test_exemption_works_through_its_last_day() -> None:
    definition = {
        "exemptions": [
            _item("yesterday", "2027-02-28"),
            _item("today", "2027-03-01"),
            _item("tomorrow", "2027-03-02"),
            _item("forever"),
        ]
    }

    assert [item["name"] for item in exemptions.active(definition, TODAY)] == [
        "today",
        "tomorrow",
        "forever",
    ]
    assert exemptions.active({}, TODAY) == []


@pytest.mark.req("FR-GOV-04", "FR-VND-08")
def test_decommissioned_landing_zone_keeps_no_exemption() -> None:
    definition = {
        "decommissioned": True,
        "exemptions": [_item("tomorrow", "2027-03-02"), _item("forever")],
    }

    assert exemptions.active(definition, TODAY) == []


@pytest.mark.req("FR-GOV-04")
def test_exemptions_near_or_past_their_expiry_are_reported() -> None:
    definitions = {
        "shop": {
            "exemptions": [
                _item("far", "2027-04-01"),
                _item("soon", "2027-03-31"),
                _item("gone", "2027-02-01"),
                # 期限のないものは、知らせない。
                _item("forever"),
            ]
        },
        "portal": {"exemptions": [_item("last-day", "2027-03-01")]},
        "plain": {},
    }

    found = exemptions.due(definitions, TODAY)

    # 30 日以内と、過ぎたもの。期限の早い順。
    assert [(item.landing_zone, item.name, item.days_left) for item in found] == [
        ("shop", "gone", -28),
        ("portal", "last-day", 0),
        ("shop", "soon", 30),
    ]
    assert "期限切れ" in str(found[0])
    assert "あと 30 日" in str(found[2])
    assert [item.name for item in exemptions.due(definitions, TODAY, within=31)][-1] == "far"


@pytest.mark.req("FR-GOV-04")
def test_command_fails_while_something_is_due(
    scratch_repo: RepoPaths, capsys: pytest.CaptureFixture[str]
) -> None:
    path = scratch_repo.config / "landing-zones" / "sales-portal.yaml"
    text = path.read_text(encoding="utf-8")
    far = exemptions.today() + datetime.timedelta(days=exemptions.WARN_DAYS + 1)
    soon = exemptions.today() + datetime.timedelta(days=exemptions.WARN_DAYS)
    arguments = ["--root", str(scratch_repo.root), "policy", "exemptions"]

    def request(expires: datetime.date) -> None:
        # 日付は、引用符なしで書く（利用者が書くとおり）。
        path.write_text(
            f"{text}\nexemptions:\n  - name: disks-without-customer-key\n    expires: {expires}\n",
            encoding="utf-8",
        )

    request(far)
    assert main(arguments) == 0
    assert not [line for line in capsys.readouterr().out.splitlines() if line.startswith("- ")]

    request(soon)
    assert main(arguments) == 1
    # Issue の本文になる。「- 」で始まる行が、知らせる項目。
    (line,) = [line for line in capsys.readouterr().out.splitlines() if line.startswith("- ")]
    assert line.startswith("- sales-portal の disks-without-customer-key: ")
    assert line.endswith(f"期限 {soon}（あと {exemptions.WARN_DAYS} 日）")
