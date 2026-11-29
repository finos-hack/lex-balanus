"""publish-examples must not reintroduce raw originals or excluded third-party texts."""
import json

from workbench import datadir


def _acq(items):
    return json.dumps({"manifest_hash": "h", "items": items})


def test_publish_respects_redistribution_rules(tmp_path, monkeypatch):
    ex = tmp_path / "examples" / "prog" / "governed" / "corpus_texts"
    ex.mkdir(parents=True)
    ex.joinpath("acquisition.json").write_text(_acq({
        "FINRA-1": {"status": "pending", "source_url": "https://www.finra.org/x",
                    "redistribution": "excluded: third-party copyright"},
        "gov-1": {"status": "fetched", "raw_original": "not shipped"},
    }))
    work = tmp_path / "data" / "programs" / "prog" / "governed" / "corpus_texts"
    work.mkdir(parents=True)
    for name in ("FINRA-1.txt", "FINRA-1.html", "gov-1.txt", "gov-1.pdf"):
        work.joinpath(name).write_text("x")
    work.joinpath("acquisition.json").write_text(_acq({
        "FINRA-1": {"status": "fetched", "source_url": "https://www.finra.org/x"},
        "gov-1": {"status": "fetched"},
    }))
    monkeypatch.setattr(datadir, "examples_dir", lambda app_root: tmp_path / "examples")
    report = datadir.publish_examples(tmp_path, tmp_path / "data")
    shipped = {p.name for p in ex.iterdir()}
    assert "gov-1.txt" in shipped
    assert not {"gov-1.pdf", "FINRA-1.txt", "FINRA-1.html"} & shipped
    items = json.loads(ex.joinpath("acquisition.json").read_text())["items"]
    assert items["FINRA-1"]["status"] == "pending"
    assert items["FINRA-1"]["redistribution"].startswith("excluded")
    assert items["gov-1"]["raw_original"] == "not shipped"
    assert any("redistribution rule" in line for line in report["prog"])
