from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from windows_main import blocked_gui_assembly
import pytest


@pytest.mark.parametrize("zone,blocked", [(None, False), ("2", False), ("3", True), ("4", True)])
def test_blocked_gui_assembly(tmp_path, zone, blocked):
    dll = tmp_path / "_internal/pythonnet/runtime/Python.Runtime.dll"
    dll.parent.mkdir(parents=True)
    dll.write_bytes(b"test")
    if zone is not None:
        Path(str(dll) + ":Zone.Identifier").write_text("[ZoneTransfer]\nZoneId=" + zone)
    assert blocked_gui_assembly(tmp_path) == (dll if blocked else None)
