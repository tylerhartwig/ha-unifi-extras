import json

import pytest

from scripts import probe


@pytest.fixture(autouse=True)
def dirs(tmp_path, monkeypatch):
    monkeypatch.setattr(probe, "CONTRACTS", tmp_path)


async def test_learn_then_check(client):
    assert await probe.check(client) == 0  # needed fields alone
    assert await probe.learn(client, ["clients"]) == 0
    assert await probe.check(client) == 0


async def test_contract_contains_no_values(client, tmp_path):
    await probe.learn(client, ["clients"])
    text = (tmp_path / "1.2.3" / "clients.json").read_text()
    assert "02:00" not in text and "laptop" not in text


async def test_check_fails_when_an_endpoint_disappears(client, console, capsys):
    await probe.learn(client, ["clients"])
    console.missing.add("sta")
    assert await probe.check(client) == 1
    assert "HTTP 404" in capsys.readouterr().out


async def test_check_is_inconclusive_without_data(client, console):
    await probe.learn(client, ["clients"])
    console.data["sta"] = {"data": []}
    assert await probe.check(client) == 2


async def test_learn_refuses_a_response_without_needed_fields(client, console, tmp_path):
    console.data["sta"] = {"data": []}
    assert await probe.learn(client, ["clients"]) == 1
    assert not list(tmp_path.rglob("*.json"))


def test_har_lists_only_unknown_paths_without_queries(tmp_path, capsys):
    base = "https://10.0.0.1/proxy/network"
    urls = [f"{base}/api/s/default/stat/sta", f"{base}/v2/api/site/default/new?token=secret"]
    file = tmp_path / "x.har"
    file.write_text(
        json.dumps({"log": {"entries": [{"request": {"method": "GET", "url": u}} for u in urls]}})
    )
    probe.har(str(file))
    assert capsys.readouterr().out.split() == ["GET", "/proxy/network/v2/api/site/default/new"]


@pytest.mark.parametrize(("version", "used"), [("2.5", "2.0"), ("2.10", "2.10"), ("1.0", "2.0")])
def test_closest_baseline(tmp_path, version, used):
    for name in ("2.0", "2.10"):
        (tmp_path / name).mkdir()
    assert probe.baseline_for(version).name == used
