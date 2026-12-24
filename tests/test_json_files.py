"""Durability checks for complete JSON records."""

from __future__ import annotations

import json

from mcp_adapter import json_files


def test_atomic_json_write_fsyncs_the_file_then_the_parent_directory(tmp_path, monkeypatch):
    events = []
    real_fsync = json_files.os.fsync
    real_replace = json_files.os.replace

    def record_fsync(descriptor):
        events.append("file-fsync" if len(events) == 0 else "directory-fsync")
        return real_fsync(descriptor)

    def record_replace(source, destination):
        events.append("replace")
        return real_replace(source, destination)

    monkeypatch.setattr(json_files.os, "fsync", record_fsync)
    monkeypatch.setattr(json_files.os, "replace", record_replace)
    destination = tmp_path / "record.json"

    json_files.write_json_atomically(destination, {"complete": True})

    assert events == ["file-fsync", "replace", "directory-fsync"]
    assert json.loads(destination.read_text()) == {"complete": True}
