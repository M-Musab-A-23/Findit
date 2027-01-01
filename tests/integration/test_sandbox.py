from pathlib import Path
import os

import pytest

from findit.ingest.parsers import ParseError
from findit.ingest.sandbox import SandboxedParser


@pytest.mark.skipif(os.environ.get("FINDIT_TEST_WSL") != "1", reason="Enable only on an approved Ubuntu WSL sandbox")
def test_wsl_parser_isolation_and_binary_fixtures():
    sandbox = SandboxedParser()
    assert sandbox.probe() == {
        "network_denied": True, "fork_denied": True,
        "host_mount_hidden": True, "memory_bytes": 402653184,
    }
    fixture = Path(__file__).resolve().parents[1] / "fixtures" / "e1" / "inputs" / "dev"
    pdf, _ = sandbox.parse("pdf", "application/pdf", (fixture / "D01.pdf").read_bytes())
    assert pdf[0].location["page"] == 4
    assert "26°C" in pdf[0].display
    word, _ = sandbox.parse("docx", "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            (fixture / "D08.docx").read_bytes())
    assert word[0].location["paragraph"] == 1
    with pytest.raises(ParseError, match="cancelled"):
        sandbox.parse("txt", "text/plain", b"A known fixture.", cancelled=lambda: True)
