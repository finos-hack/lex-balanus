"""Seeded examples must not look re-acquired after a fresh clone."""
import os
from pathlib import Path

from workbench import datadir


def test_seed_examples_gives_files_one_timestamp(tmp_path, monkeypatch):
    ex = tmp_path / "examples" / "demo-prog" / "governed"
    (ex / "blueprint").mkdir(parents=True)
    (ex / "corpus_texts").mkdir(parents=True)
    extraction = ex / "blueprint" / "item.json"
    source = ex / "corpus_texts" / "item.txt"
    extraction.write_text("{}")
    source.write_text("text")
    os.utime(extraction, (1_000_000, 1_000_000))
    os.utime(source, (1_000_100, 1_000_100))   # source looks newer, as after a clone
    monkeypatch.setattr(datadir, "examples_dir", lambda app_root: tmp_path / "examples")
    data = tmp_path / "data"
    assert datadir.seed_examples(tmp_path, data) == ["demo-prog"]
    seeded = data / "programs" / "demo-prog" / "governed"
    assert (seeded / "blueprint" / "item.json").stat().st_mtime == \
           (seeded / "corpus_texts" / "item.txt").stat().st_mtime
