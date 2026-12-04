"""The engine, data generator, inference helpers and Spanish table exist three times: in server/, in
training/, and inside the notebooks' %%writefile cells. All copies must stay byte-identical
(CLAUDE.md, invariant 5), or the server would run different code from the one the model was
trained and evaluated with."""
import json
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]
SHARED = ["ayu_engine.py", "ayu_datagen.py", "ayu_infer.py", "ayu_protocol_es.json"]


@pytest.mark.parametrize("name", SHARED)
def test_server_and_training_copies_match(name):
    assert (ROOT / "server" / name).read_bytes() == (ROOT / "training" / name).read_bytes(), \
        f"server/{name} and training/{name} differ: copy the changed one over the other"


def writefile_cells():
    for nb in sorted((ROOT / "training").glob("*.ipynb")):
        for i, cell in enumerate(json.loads(nb.read_text(encoding="utf-8"))["cells"]):
            src = "".join(cell["source"]) if isinstance(cell["source"], list) else cell["source"]
            if src.startswith("%%writefile"):
                first, _, body = src.partition("\n")
                yield nb.name, i, pathlib.PurePosixPath(first.split()[-1]).name, body


def test_every_shared_module_is_embedded():
    found = {(nb, name) for nb, _, name, _ in writefile_cells()}
    for nb in ("01_protocols_and_synthetic_data.ipynb", "03_intake_demo.ipynb"):
        for name in SHARED:
            assert (nb, name) in found, f"{nb} has no %%writefile cell for {name}"


@pytest.mark.parametrize("nb,cell,name,body", list(writefile_cells()),
                         ids=lambda x: x if isinstance(x, str) else None)
def test_notebook_cells_match_the_shared_modules(nb, cell, name, body):
    if name not in SHARED:
        pytest.skip(f"{name} is not a shared module")
    assert body == (ROOT / "server" / name).read_text(encoding="utf-8"), \
        f"{nb} cell {cell} (%%writefile {name}) differs from server/{name}"
