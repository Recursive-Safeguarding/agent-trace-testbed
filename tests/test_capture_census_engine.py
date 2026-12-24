"""The census engine's own rules, on small tables of its own.

The engine (mcp_adapter/capture_census.py) knows no field: the lists are data in mcp_adapter/capture_tables.py. These cases
give it two- and three-line lists and check the rules that every list relies on: a file that two rules claim is a finding, a leaf
that two entries claim is a finding, a pattern must match the whole leaf, and a null is no value unless the entry says that its
writer writes explicit nulls.
"""

from __future__ import annotations

import json

from mcp_adapter.capture_census import Census, Checked, Eq, FileRule, Ignored, Rx, Table, Vocabulary


def census_of(files, checked=(), ignored=(), facts=None):
    table = Table(files=list(files), checked=list(checked), ignored=list(ignored))
    return Census(table, Vocabulary(substrings=frozenset({"token"}), names=frozenset()), facts or {}, kind="completed",
                  agent="mini-swe-agent")


def record(tmp_path, document, name="rec.json"):
    (tmp_path / name).write_text(json.dumps(document))
    return tmp_path


def entry(name="e", path=("note",), expect=None, **options):
    return Checked(name=name, fact="note", record="rec.json", path=path, kind="value", expect=expect or Eq("note"),
                   writer="a test writer", **options)


def test_a_file_that_one_rule_lists_is_accepted(tmp_path):
    census = census_of([FileRule("rec.json", "json", "one rule")])
    assert census.findings(record(tmp_path, {"a": 1})) == []


def test_a_file_that_two_rules_list_is_a_finding_that_names_both(tmp_path):
    census = census_of([FileRule("rec.json", "json", "one rule"), FileRule("*.json", "json", "another rule")])
    found = census.findings(record(tmp_path, {"a": 1}))
    assert [item.kind for item in found] == ["file"], found
    assert "two lists" in found[0].message and "rec.json" in found[0].message, found[0].message


def test_a_leaf_that_holds_a_token_and_one_entry_lists_is_accepted(tmp_path):
    census = census_of([FileRule("rec.json", "json", "one rule")], checked=[entry()], facts={"note": "token here"})
    assert census.findings(record(tmp_path, {"note": "token here"})) == []


def test_a_leaf_that_holds_a_token_and_two_entries_list_is_a_finding(tmp_path):
    ignored = Ignored(record="rec.json", path=("note",), kind="any", reason="a test's content", carried_by=("e",))
    census = census_of([FileRule("rec.json", "json", "one rule")], checked=[entry()], ignored=[ignored],
                       facts={"note": "token here"})
    found = census.findings(record(tmp_path, {"note": "token here"}))
    assert [(item.kind, item.count) for item in found] == [("unclassified", 2)], found
    assert "two lists" in found[0].message, found[0].message


def test_a_pattern_matches_the_whole_leaf(tmp_path):
    """`Rx` is a full match: a leaf that only starts like the pattern is another text."""
    assert Rx(r"implementation/.+").holds("implementation/a.py", {})
    assert not Rx(r"abc").holds("abcdef", {})
    census = census_of([FileRule("rec.json", "json", "one rule")], checked=[entry(expect=Rx(r"abc"))])
    found = census.findings(record(tmp_path, {"note": "abcdef"}))
    assert [item.kind for item in found] == ["mismatch"], found
    assert census_of([FileRule("rec.json", "json", "one rule")], checked=[entry(expect=Rx(r"abc"))]).findings(
        record(tmp_path, {"note": "abc"}, name="rec.json")) == []


def test_a_null_is_a_mismatch_unless_the_entry_says_that_its_writer_writes_nulls(tmp_path):
    files = [FileRule("rec.json", "json", "one rule")]
    facts = {"note": "a value"}
    refused = census_of(files, checked=[entry()], facts=facts).findings(record(tmp_path, {"note": None}))
    assert [item.kind for item in refused] == ["mismatch"], refused
    assert census_of(files, checked=[entry(nullable=True)], facts=facts).findings(record(tmp_path, {"note": None})) == []
