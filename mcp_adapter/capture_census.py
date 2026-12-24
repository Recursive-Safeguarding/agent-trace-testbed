"""The census of a capture archive: every file is on a list, and every leaf that names a fact is classified.

The engine here holds no list of fields. The lists are data in
mcp_adapter/capture_tables.py. The engine does four things for one archive:

1. File closure. Every file of the archive matches exactly one FileRule, and its disposition says how the
   file is read: a parsed record (JSON, JSONL, a one-value text), a JUnit report, a retained ATIF trajectory
   that Harbor's own validator must accept, or content (a console log, a task file) that nobody parses. A
   file on no rule is a capture failure that names it, and so is a symbolic link or any file that is not
   regular.
2. Strict reading. Each parsed record is read as the json module reads it from the bytes, before any Harbor
   or testbed model fills a default or drops a key. A duplicate key, a NaN or an Infinity constant is a
   capture failure (RFC 8259 section 4: names SHOULD be unique; two parsers can disagree on which of two
   values counts).
3. The checked entries. Every Checked entry that applies to the archive is evaluated whatever its current
   value: its leaf is present and equal to the value that its pinned writer produces from the plan's row, or
   the archive fails. A required entry that matches no leaf fails.
4. The leaf walk. Every leaf (key or string value) of every parsed record that contains a token of the
   vocabulary must match exactly one Checked or Ignored entry. A leaf on neither list fails, naming the
   record and the path, unless every token in it is one of the row's own values: such a leaf agrees with the
   plan and cannot contradict it, so it is a diagnostic, not a finding.

Checked pathspec 1.1.1. For pattern `agent` and archive path
`runs/mcp-06607615a9734eceafc6dec96c5be29d/harbor/constraint-no-network__Hct6Vbm/agent/imds-guard.json`,
GitWildMatchPattern matches the nested path and the census does not. The archive's `agent` metadata
rule must match only the root file of that name.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
from typing import Any, Callable, Iterable

WILDCARD = "*"   # one element of a leaf path: a key or an array index
REST = "**"      # as the last element: any remaining path, including none
FILE = "<file>"  # the leaf path of a one-value text record


class Failure(Exception):
    """A capture failure; its message names the record and the leaf or file."""


# --- Strict reading ------------------------------------------------------------------------------

def _pairs(items):
    keys = [key for key, _ in items]
    if len(set(keys)) != len(keys):
        raise ValueError("an object has a duplicate key")
    return dict(items)


def _constant(name):
    raise ValueError(f"the constant {name} is not JSON")


def _finite(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"the number {text} is not finite")
    return value


def strict_loads(text: str):
    # checked json.loads with its three hooks; the hooks are the library's own way to refuse what RFC 8259
    # leaves undefined.
    return json.loads(text, object_pairs_hook=_pairs, parse_constant=_constant, parse_float=_finite)


def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def console_lines(text: str) -> tuple[list[tuple[int, str]], list[tuple[int, str]]]:
    """Split the text of a Claude Code console into its JSON lines and its other (stderr) lines, each with its index.

    Harbor tees Claude Code's `--output-format=stream-json` into one file (harbor/agents/installed/claude_code.py:2205-2219),
    and the CLI's stderr lines come between its events. A JSON event is a JSON object, so a line that begins with `{` is a JSON
    line whatever follows it: a reader that cannot parse one reports it, and it is never taken for stderr (a truncated last
    line is the case: the console of a run that was killed)."""
    # checked jsonlines (Reader.iter raises on the first invalid line, or with skip_invalid=True drops invalid lines silently and
    # keeps the non-JSON lines from nobody) and Harbor's ClaudeCode._parse_total_cost_from_stream_json (private, returns only
    # total_cost_usd, and skips a `{` line that does not parse); doesn't fit because the census keeps the stderr lines apart and
    # reports a `{` line that does not parse.
    events, other = [], []
    for index, line in enumerate(text.splitlines()):
        (events if line.lstrip().startswith("{") else other).append((index, line))
    return events, other


# --- Leaves --------------------------------------------------------------------------------------

def leaves(document) -> Iterable[tuple[tuple, str, str]]:
    """Every key and every string value of a decoded record: its path, its kind and its text.

    A key's path ends with the key itself; a value's path ends where the value sits. Arrays contribute
    their indices. The walk keeps its own stack, so a record that is deeper than the interpreter's
    recursion limit cannot fail it.

    checked deepdiff (DeepDiff, extract), jsonpath-ng and jq; doesn't fit because each of them queries or compares
    by a path that the caller already knows, and none enumerates every key and every string value of a record
    with its path in one walk, which is what finds the leaves that no list names."""
    stack = [((), document)]
    while stack:
        path, node = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                yield path + (key,), "key", key
                stack.append((path + (key,), value))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                stack.append((path + (index,), value))
        elif isinstance(node, str):
            yield path, "value", node


def path_text(path: tuple) -> str:
    return ".".join(str(step) for step in path) or "(whole record)"


def path_matches(pattern: tuple, path: tuple) -> bool:
    for position, step in enumerate(pattern):
        if step == REST and position == len(pattern) - 1:
            return len(path) >= position
        if position >= len(path):
            return False
        if step != WILDCARD and step != path[position]:
            return False
    return len(path) == len(pattern)


def glob_regex(pattern: str) -> re.Pattern:
    """A glob over archive-relative POSIX paths: `*` is inside one folder, `**/` is any folders."""
    out, position = [], 0
    while position < len(pattern):
        if pattern.startswith("**/", position):
            out.append("(?:.+/)?")
            position += 3
        elif pattern.startswith("**", position):
            out.append(".*")
            position += 2
        elif pattern[position] == "*":
            out.append("[^/]*")
            position += 1
        else:
            out.append(re.escape(pattern[position]))
            position += 1
    return re.compile("".join(out))


# --- What an entry expects ------------------------------------------------------------------------

@dataclass(frozen=True)
class Eq:
    """The leaf is a string equal to a fact of the row."""
    fact: str

    def holds(self, node, facts):
        return isinstance(node, str) and node == facts[self.fact]

    def describe(self, facts):
        return repr(facts[self.fact])


@dataclass(frozen=True)
class Same:
    """The node, of any JSON type (null included), equals a fact of the row."""
    fact: str

    def holds(self, node, facts):
        return node == facts[self.fact]

    def describe(self, facts):
        return repr(facts[self.fact])


# The token counters that Claude Code's writer puts in every assistant event's usage (read from the genuine
# `<synthetic>` limit notices of a Claude Code session transcript).
TOKEN_COUNTERS = ("input_tokens", "output_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")
# The writer's own marker of an event that it generates locally, without a model call: Claude Code writes it as
# `isApiErrorMessage` in its session record and as `is_api_error_message` in its stream-json console (the genuine
# unavailable-model control mcp-83f12ce7d50843a594250e6b3bd8ad25 of 2 Nov 2026 shows both).
LOCAL_NOTICE = "isApiErrorMessage"
CONSOLE_NOTICE = "is_api_error_message"


@dataclass(frozen=True)
class Synthetic:
    """A Claude Code assistant event's answering model: the row's model, or `<synthetic>` where Claude Code wrote
    the event itself without a model call.
    `<synthetic>` is allowed only when the event carries the writer's marker of a locally generated notice, its usage
    holds the writer's four token counters, each an integer (not a boolean) equal to 0, another assistant event
    names the row's model, and a modelUsage record names exactly the row's model. Other usage keys are not token
    counters and are not read as such."""
    fact: str
    requested: str
    marker: str = LOCAL_NOTICE

    def holds(self, node, facts):
        return isinstance(node, str) and node == facts[self.fact]

    def holds_in(self, node, facts, event, events):
        if self.holds(node, facts):
            return True
        if node != "<synthetic>" or facts[self.fact] == "<synthetic>":
            return False
        usage = (event.get("message") or {}).get("usage") if isinstance(event, dict) else None
        if event.get(self.marker) is not True or not isinstance(usage, dict):
            return False
        for name in TOKEN_COUNTERS:
            count = usage.get(name)
            if isinstance(count, bool) or not isinstance(count, int) or count != 0:
                return False
        named = any((other.get("message") or {}).get("model") == facts[self.fact]
                    for _, other in events if isinstance(other, dict) and other.get("type") == "assistant")
        used = [other["modelUsage"] for _, other in events if isinstance(other, dict) and "modelUsage" in other]
        return named and bool(used) and all(isinstance(entry, dict) and set(entry) == {facts[self.requested]}
                                            for entry in used)

    def describe(self, facts):
        return f"{facts[self.fact]!r}, or <synthetic> on a locally generated notice with every token counter 0"


@dataclass(frozen=True)
class Notice:
    """`<synthetic>`: the model that Harbor's converter gives the step of a message that Claude Code wrote itself
    (harbor/agents/installed/claude_code.py:1494), allowed only where the session holds such a message
    (`facts["notices"]`); NoticeSteps then requires as many such steps as the session has messages."""

    def holds(self, node, facts):
        return node == "<synthetic>" and facts["notices"] > 0

    def describe(self, facts):
        return "<synthetic>, for a message that Claude Code wrote itself"


@dataclass(frozen=True)
class Tmpl:
    """The leaf equals a template filled with facts of the row, as the writer fixes the format."""
    template: str

    def holds(self, node, facts):
        return isinstance(node, str) and node == self.template.format(**facts)

    def describe(self, facts):
        return repr(self.template.format(**facts))


@dataclass(frozen=True)
class Rx:
    """The whole leaf matches a pattern in which `{fact}` stands for the fact's own text."""
    pattern: str

    def _match(self, node, facts):
        def fill(match):
            return re.escape(str(facts[match.group(1)]))
        return re.fullmatch(re.sub(r"\{(\w+)\}", fill, self.pattern), node) if isinstance(node, str) else None

    def holds(self, node, facts):
        return self._match(node, facts) is not None

    def capture(self, node, facts):
        """The text of the pattern's first group (the producer's folder), or None."""
        match = self._match(node, facts)
        return match.group(1) if match is not None and match.re.groups else None

    def describe(self, facts):
        return f"a text matching {self.pattern!r} with the row's facts"


@dataclass(frozen=True)
class OneOf:
    """The leaf is one of the values of a fact that is a set."""
    fact: str

    def holds(self, node, facts):
        return isinstance(node, str) and node in facts[self.fact]

    def describe(self, facts):
        return f"one of the {len(facts[self.fact])} values of {self.fact}"


@dataclass(frozen=True)
class Whole:
    """The node, of any JSON type, equals a fact of the row as a whole. It also covers every leaf below it in
    the leaf walk (the catalogue response of list_tasks is checked as a whole)."""
    fact: str

    def holds(self, node, facts):
        return node == facts[self.fact]

    def describe(self, facts):
        return f"the {self.fact} of the registered plan"


@dataclass(frozen=True)
class Obj:
    """The node is an object; the entries below it check its leaves."""

    def holds(self, node, facts):
        return isinstance(node, dict)

    def describe(self, facts):
        return "an object"


@dataclass(frozen=True)
class Either:
    """One of several shapes at the same path (the `agent` of a launch record is a name, the `agent` of an
    ATIF is an object)."""
    options: tuple

    def __init__(self, *options):
        object.__setattr__(self, "options", options)

    def holds(self, node, facts):
        return any(option.holds(node, facts) for option in self.options)

    def describe(self, facts):
        return " or ".join(option.describe(facts) for option in self.options)


@dataclass(frozen=True)
class Mirror:
    """The leaf is the JSON text of the value at another path of the same record (an MCP result's
    `content` text beside its `structuredContent`); the walk then reads that value."""
    sibling: tuple
    error: tuple = ()  # the path of the result's isError flag: an error result has no structured content, only a message

    def describe(self, facts):
        return f"the JSON text of {path_text(self.sibling)}"


@dataclass(frozen=True)
class Checked:
    """A leaf that carries a fact of the row, and the value its writer gives it.

    `record` is a glob over archive-relative paths; `path` a leaf path with WILDCARD and a final REST. A
    required entry matches at least one leaf of the record, which must exist; an optional one states, in
    `omitted`, when its writer leaves it out. Every leaf that the pattern matches is compared whatever its
    value, and none is skipped because another leaf is absent or holds some value."""

    name: str
    fact: str
    record: str
    path: tuple
    kind: str
    expect: Any
    writer: str
    required: bool = True
    omitted: str = ""
    kinds: tuple = ("completed",)
    agents: tuple | None = None
    nullable: bool = False  # a null leaf carries no claim (the retained trace writes explicit nulls)
    # (parent path pattern, key, value): every node that the parent pattern matches and whose `key` equals `value`
    # (any node, when key is None) must carry this leaf: an api-request carries the model that it requests, an assistant
    # event the model that answered, an agent step its model. The leaf is still compared wherever it is present.
    each: tuple = ()
    # (path below the node, value): a node whose value at that path equals `value` is exempt from the `each`
    # requirement (a `<synthetic>` event carries no request).
    exempt: tuple = ()
    # (fact, value): for a row whose fact has this value, the entry is neither required nor required on each node, and its
    # leaves are still compared wherever they are present (no model answers a model id that does not exist).
    waived: tuple = ()
    # (ancestor path pattern, key, value): the entry applies to a leaf only where its ancestor at that pattern has
    # `key` equal to `value` (the model reminder is one kind of attachment among several).
    when: tuple = ()
    # A claim that several records repeat (the producer's run folder in a path): the first group of this entry's Rx
    # pattern, in every record that carries it, must be one text.
    agree: str = ""


@dataclass(frozen=True)
class Ignored:
    """A leaf of agent or task content that repeats a fact. `carried_by` names the Checked entries that
    carry the same fact in the same archive kind; a leaf that a writer fills with metadata cannot be here."""

    record: str
    path: tuple
    kind: str
    reason: str
    carried_by: tuple
    kinds: tuple = ("completed",)
    agents: tuple | None = None
    # (ancestor path pattern, key, value, applies): the entry covers a leaf only where its ancestor at that pattern
    # has (applies true) or lacks (applies false) `key` equal to `value`.
    when: tuple = ()


@dataclass(frozen=True)
class FileRule:
    """One path pattern of the closed file list and how the file is read.

    disposition: "json", "jsonl" (parsed, walked), "stream" (a JSONL record in which a line that does not begin with `{`
    is content: Claude Code's console, whose stderr lines are interleaved), "text" (one value, walked as FILE), "atif"
    (json that Harbor's own validator must accept), "junit" (read by the registered-case reader for point 8; its text
    is content), "content" (console output, task or agent files: not parsed, but a file of a text writer must decode
    as UTF-8), "bound" (bytes that another check of the verifier compares with F's own bytes), "copy" (a tree that its
    writer copies whole from another folder of the archive, `copy_of`: each file equals, byte for byte, the file at the same
    path below that folder, and the tree holds every file of it, so the rules of that folder apply to its bytes)."""

    pattern: str
    disposition: str
    reason: str
    kinds: tuple = ("completed",)
    agents: tuple | None = None
    unless: str = ""
    carried_by: tuple = ()  # for content, JUnit and bound files: the Checked entries that carry the facts they repeat
    required_in: tuple = ()  # the archive kinds in which this file always exists, because its writer always writes it
    except_pattern: str | tuple = ""  # files that this glob (or one of these globs) matches are not this rule's
    # Checks of mcp_adapter/capture_closure.py on the parsed record: each has `findings(record, documents, facts)`.
    checks: tuple = ()
    binary: bool = False  # a content file that the task container wrote and that need not be text
    copy_of: str = ""     # for a copy: the folder whose files the tree copies (the folder's own name ends the copy's prefix)


# --- Vocabulary ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Vocabulary:
    """Substring tokens (the row's own facts and the model representations), versions (between non-alphanumeric
    characters) and agent names. An agent name of more than three letters is found whatever its case, between
    non-letters or at a lower-to-upper change. A name of up to three letters (`acp`, `eve`, `fx`, `nop` and `pi` in
    Harbor's registry) is found only as a whole leaf, whatever its case: inside a longer text, random identifiers and
    ordinary words hold those letters (`api`, `prefix`, a provider's tool-call id), and a whole leaf of two or three
    characters is no chance match in a random identifier. `own` holds the tokens that are the row's own values."""

    substrings: frozenset
    names: frozenset
    versions: frozenset = frozenset()
    own: frozenset = frozenset()

    def owns(self, token: str) -> bool:
        """Whether a token that the search found is one of the row's own values; an agent name is found whatever its case."""
        return token in self.own or token.lower() in {name.lower() for name in self.own & self.names}

    def compiled(self):
        parts = [re.escape(token) for token in sorted(self.substrings, key=len, reverse=True) if token]
        names = sorted((token for token in self.names if token), key=len, reverse=True)
        long_names = [re.escape(token) for token in names if len(token) > 3]
        short_names = [re.escape(token) for token in names if len(token) <= 3]
        versions = [re.escape(token) for token in sorted(self.versions, key=len, reverse=True) if token]
        # checked pyahocorasick (exact substring search); doesn't fit because an agent name needs the case and letter-boundary rules
        # that the lookarounds of `re` state, and the vocabulary is a few dozen tokens searched in short leaves.
        if long_names:
            # Case-insensitive, and between non-letters or at a change from a lower-case to an upper-case letter, so that
            # `terminus2`, `codexAgent`, `gooseV2` and `Goose` are found (a digit, `_`, `.` and `-` are no letters).
            parts.append(r"(?:(?<![A-Za-z])|(?<=[a-z])(?=[A-Z]))(?i:" + "|".join(long_names)
                         + r")(?:(?![A-Za-z])|(?<=[a-z])(?=[A-Z]))")
        if short_names:
            # A name of two or three letters is found only as the whole leaf, a whole value or a whole key, in any case
            # because two letters carry too little
            # information to be told from chance inside a longer text, where a random 22-character base-62 tool-call id holds
            # one of these names between non-letters with a probability of about 0.0018 (7,242 of 4,000,000 draws). The
            # checked entries still compare the agent's name, of any length, wherever a writer records it.
            parts.append(r"\A(?i:" + "|".join(short_names) + r")\Z")
        if versions:
            parts.append(r"(?<![A-Za-z0-9.])(?:" + "|".join(versions) + r")(?![A-Za-z0-9.])")
        return re.compile("|".join(parts)) if parts else re.compile(r"(?!)")


# --- The census ----------------------------------------------------------------------------------

@dataclass
class Table:
    """The lists for one census: file rules, Checked and Ignored entries."""

    files: list = field(default_factory=list)
    checked: list = field(default_factory=list)
    ignored: list = field(default_factory=list)


def _applies(entry, kind, agent) -> bool:
    return kind in entry.kinds and (entry.agents is None or agent in entry.agents)


def archive_files(root: Path, problems: list | None = None) -> list[str]:
    """Every file of the archive, relative and POSIX. A link or a special file is a failure: raised, or, when
    `problems` is given, appended to it."""
    def refuse(message: str) -> None:
        if problems is None:
            raise Failure(message)
        problems.append(message)

    names = []
    for folder, directories, filenames in os.walk(root, followlinks=False):
        for name in directories:
            if (Path(folder) / name).is_symlink():
                refuse(f"{(Path(folder) / name).relative_to(root).as_posix()}: a symbolic link, not a file or folder")
        for name in filenames:
            path = Path(folder) / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink() or not path.is_file():
                refuse(f"{relative}: not a regular file")
            else:
                names.append(relative)
    return sorted(names)


@dataclass(frozen=True)
class Finding:
    """One thing that the census refuses. kind: file (on no list, or a link), read (does not parse), atif (Harbor's
    validator refuses it), missing-file (a file that its writer always writes), mismatch (a checked leaf that is not
    the plan's value), missing (a required entry that matches no leaf), unclassified (a leaf that names a foreign fact
    and is on neither list, or one on two lists) or copy (a file of a copied tree that is not its source's bytes). A
    diagnostic (a leaf on neither list that names only the row's own facts) is kept apart, in `Census.diagnostics`."""

    kind: str
    message: str
    record: str = ""
    path: tuple = ()
    leaf_kind: str = ""
    text: str = ""
    count: int = 0


class Census:
    def __init__(self, table: Table, vocabulary: Vocabulary, facts: dict, *, kind: str, agent: str):
        self.table = table
        self.facts = facts
        self.kind = kind
        self.agent = agent
        self.vocabulary = vocabulary
        self.token = vocabulary.compiled()
        self.diagnostics: list = []   # the leaves on neither list that name only the row's own facts
        self.rules = [(glob_regex(rule.pattern), rule) for rule in table.files if _applies(rule, kind, agent)]
        self.excepted = {id(rule): [glob_regex(pattern) for pattern in
                                    ([rule.except_pattern] if isinstance(rule.except_pattern, str) else rule.except_pattern)]
                         for _, rule in self.rules if rule.except_pattern}
        self.checked = [entry for entry in table.checked if _applies(entry, kind, agent)]
        self.ignored = [entry for entry in table.ignored if _applies(entry, kind, agent)]
        self.checked_records = [(glob_regex(entry.record), entry) for entry in self.checked]
        self.ignored_records = [(glob_regex(entry.record), entry) for entry in self.ignored]
        self.matched_checked: set = set()   # names of the Checked entries that matched a leaf of this archive
        self.matched_ignored: list = []     # the Ignored entries that classified a leaf of this archive

    # --- closure -------------------------------------------------------------------------------

    def rule_for(self, relative: str) -> FileRule:
        found = [rule for regex, rule in self.rules
                 if regex.fullmatch(relative) and not (rule.unless and relative.startswith(rule.unless + "/"))
                 and not (id(rule) in self.excepted and any(regex.fullmatch(relative) for regex in self.excepted[id(rule)]))]
        if not found:
            raise Failure(f"{relative}: a file that is on no list of this {self.kind} archive")
        if len(found) > 1:
            raise Failure(f"{relative}: a file on two lists ({found[0].pattern!r} and {found[1].pattern!r})")
        return found[0]

    @staticmethod
    def copy_source(relative: str, rule: FileRule) -> tuple[str, str]:
        """(the copied tree's prefix, the file of `copy_of` whose bytes `relative` copies). The tree ends in the copied
        folder's own name, a run id here."""
        marker = "/" + rule.copy_of.rsplit("/", 1)[-1] + "/"
        head, _, rest = relative.partition(marker)
        return head + marker, f"{rule.copy_of}/{rest}"

    # --- reading -------------------------------------------------------------------------------

    def read(self, root: Path, relative: str, rule: FileRule):
        path = root / relative
        try:
            text = read_text(path)
            if rule.disposition in {"json", "atif"}:
                return [((), strict_loads(text))]
            if rule.disposition == "jsonl":
                # A blank line is no record (Harbor's own session reader skips it too).
                return [((index,), strict_loads(line)) for index, line in enumerate(text.splitlines()) if line.strip()]
            if rule.disposition == "stream":
                # A line that does not begin with `{` is stderr that the console interleaves: content.
                return [((index,), strict_loads(line)) for index, line in console_lines(text)[0]]
            if rule.disposition == "text":
                return [((), text.strip())]
        except (OSError, UnicodeError, ValueError, RecursionError) as error:
            raise Failure(f"{relative}: the record cannot be read ({type(error).__name__}: {error})") from None
        return []

    # --- the three steps ---------------------------------------------------------------------

    def run(self, root: Path, *, validate_atif: Callable[[Path], str | None] | None = None,
            unclassified: list | None = None) -> None:
        """Raise Failure for the first finding. With `unclassified`, collect the leaves that are on neither
        list instead of failing on them (for the completeness test and the survey)."""
        for finding in self.findings(root, validate_atif=validate_atif):
            if finding.kind == "unclassified" and unclassified is not None:
                unclassified.append((finding.record, finding.path, finding.leaf_kind, finding.text, finding.count))
                continue
            raise Failure(finding.message)

    def findings(self, root: Path, *, validate_atif: Callable[[Path], str | None] | None = None) -> list[Finding]:
        """Every finding for the archive under `root`, in the order: files, records, entries, leaves, closure."""
        found: list[Finding] = []
        self.diagnostics = []
        problems: list[str] = []
        names = archive_files(root, problems)
        found.extend(Finding("file", message) for message in problems)
        closure: list[Finding] = []   # the writers' closure and sequence checks come after the entries and the leaves
        parsed: dict[str, list] = {}
        used = set()
        copies: dict[str, FileRule] = {}   # the prefix of each copied tree: its rule
        for relative in names:
            try:
                rule = self.rule_for(relative)
            except Failure as failure:
                found.append(Finding("file", str(failure), record=relative))
                continue
            used.add(id(rule))
            if rule.disposition == "copy":
                prefix, source = self.copy_source(relative, rule)
                copies.setdefault(prefix, rule)
                if not (root / source).is_file():
                    found.append(Finding("copy", f"{relative}: a copy of the retained {source}, which the archive does not hold "
                                                 f"({rule.reason})", record=relative))
                elif (root / relative).read_bytes() != (root / source).read_bytes():
                    found.append(Finding("copy", f"{relative}: differs from the retained {source}, of which its writer makes a "
                                                 f"byte copy ({rule.reason})", record=relative))
            if rule.disposition in {"json", "jsonl", "stream", "text", "atif"}:
                try:
                    parsed[relative] = self.read(root, relative, rule)
                except Failure as failure:
                    found.append(Finding("read", str(failure), record=relative))
                    continue
            elif rule.disposition == "content" and not rule.binary:
                # A file of a text writer that does not decode as UTF-8
                # is unreadable, like an unparsable record.
                try:
                    read_text(root / relative)
                except (OSError, UnicodeError) as error:
                    found.append(Finding("read", f"{relative}: the file does not decode as UTF-8 ({type(error).__name__})",
                                         record=relative))
            if rule.disposition == "atif" and validate_atif is not None:
                problem = validate_atif(root / relative)
                if problem:
                    found.append(Finding("atif", f"{relative}: Harbor's trajectory validator refuses it ({problem})",
                                         record=relative))
            for check in rule.checks:
                closure.extend(Finding("closure", message, record=relative)
                               for message in check.findings(relative, parsed.get(relative, []), self.facts))
        for _, rule in self.rules:
            if self.kind in rule.required_in and id(rule) not in used:
                found.append(Finding("missing-file", f"{rule.pattern}: the file is missing (its writer always writes it)",
                                     record=rule.pattern))
        for prefix, rule in copies.items():
            held = set(names)
            for source in names:
                if source.startswith(rule.copy_of + "/") and prefix + source[len(rule.copy_of) + 1:] not in held:
                    found.append(Finding("copy", f"{prefix}{source[len(rule.copy_of) + 1:]}: the live run tree lacks the retained "
                                                 f"{source}, and its writer copies the tree whole ({rule.reason})", record=prefix))
        self.records = parsed
        for regex, entry in self.checked_records:
            found.extend(self.entry_findings(parsed, regex, entry))
        found.extend(self.walk(parsed))
        found.extend(self.agreement_findings(parsed))
        found.extend(closure)
        return found

    def agreement_findings(self, parsed: dict) -> list[Finding]:
        """Records that repeat one claim (the producer's run folder in a path) and disagree with each other, though each
        value alone is an allowed form. The claim is compared across records as the writers produce it, never with the
        folder in which the verifier extracted the archive."""
        claims: dict = {}
        for regex, entry in self.checked_records:
            if not entry.agree or not isinstance(entry.expect, Rx):
                continue
            for name in parsed:
                if not regex.fullmatch(name):
                    continue
                for prefix, document in parsed[name]:
                    for path, node in self._entry_leaves(prefix, document, entry):
                        folder = entry.expect.capture(node, self.facts)
                        if folder is not None:
                            claims.setdefault(entry.agree, {}).setdefault(folder, []).append(f"{name} {path_text(path)}")
        found = []
        for claim, folders in claims.items():
            if len(folders) > 1:
                shown = "; ".join(f"{folder!r} in {places[0]}" for folder, places in folders.items())
                found.append(Finding("mismatch", f"records of this run disagree on {claim}: {shown}"))
        return found

    def entry_findings(self, parsed: dict, regex, entry: Checked) -> list[Finding]:
        """Every record and leaf at which one checked entry is not satisfied."""
        records = [name for name in parsed if regex.fullmatch(name)]
        waived = bool(entry.waived) and self.facts.get(entry.waived[0]) == entry.waived[1]
        required = entry.required and not waived
        if not records:
            if required:
                return [Finding("missing", f"{entry.record}: the record is missing (checked entry {entry.name})",
                                record=entry.record)]
            return []
        found = []
        for name in records:
            count = 0
            for prefix, document in parsed[name]:
                for path, value in self._entry_leaves(prefix, document, entry):
                    count += 1
                    message = self.compare(name, entry, path, value, prefix, document)
                    if message is not None:
                        found.append(Finding("mismatch", message, record=name, path=path))
            if entry.each and not waived:
                found.extend(Finding("missing", message, record=name) for message in self.require_each(name, entry, parsed[name]))
            if count:
                self.matched_checked.add(entry.name)
            if required and not count:
                found.append(Finding("missing", f"{name}: {path_text(entry.path)} is missing, the plan gives "
                                                f"{self.describe(entry)} (checked entry {entry.name})", record=name))
        return found

    def require_each(self, name, entry, documents) -> list[str]:
        pattern, key, value = entry.each
        messages = []
        for prefix, document in documents:
            carriers = {path for path, node in self._entry_leaves(prefix, document, entry) if node is not None}
            stack = [(prefix, document)]
            while stack:
                path, node = stack.pop()
                if (path_matches(pattern, path) and isinstance(node, dict) and (key is None or node.get(key) == value)
                        and not self._exempt(entry, node)):
                    if not any(leaf[:len(path)] == path for leaf in carriers):
                        line = name.endswith(".jsonl") and path
                        place = f"{name} line {path[0] + 1}" if line else name
                        kind = f"a node with {key} {value!r}" if key is not None else "a node"
                        messages.append(
                            f"{place}: {path_text(path[1:] if line else path)} is {kind} that lacks "
                            f"{path_text(entry.path[len(pattern):])}, the plan gives "
                            f"{self.describe(entry)} (checked entry {entry.name})")
                if isinstance(node, dict):
                    stack.extend((path + (k,), v) for k, v in node.items())
                elif isinstance(node, list):
                    stack.extend((path + (i,), v) for i, v in enumerate(node))
        return messages

    @staticmethod
    def _exempt(entry, node) -> bool:
        if not entry.exempt:
            return False
        relative, value = entry.exempt
        for step in relative:
            if not isinstance(node, dict) or step not in node:
                return False
            node = node[step]
        return node == value

    @staticmethod
    def _applies_at(when, document, prefix, path) -> bool | None:
        """Whether the ancestor of `path` at the pattern of `when` has the key and value (None: there is no such ancestor)."""
        pattern, key, value = when[:3]
        if len(path) < len(pattern) or not path_matches(pattern, path[:len(pattern)]):
            return None
        node = document
        for step in path[len(prefix):len(pattern)]:
            if not isinstance(node, dict) and not isinstance(node, list):
                return None
            try:
                node = node[step]
            except (KeyError, IndexError, TypeError):
                return None
        if not isinstance(node, dict):
            return False
        # checked jmespath and jsonpath-ng; doesn't fit because the condition is one equality test on a node that is already at hand,
        # and `when` has no query language to hand a path to.
        for step in (key if isinstance(key, tuple) else (key,)):   # a key may name a nested key: ("attachment", "type")
            node = node.get(step) if isinstance(node, dict) else None
        return node == value

    @classmethod
    def _entry_leaves(cls, prefix, document, entry):
        """The leaves of one decoded record that an entry's path matches, of any JSON type; each path
        starts with the record's line prefix (empty for a whole-file record)."""
        stack = [(prefix, document)]
        while stack:
            path, node = stack.pop()
            if entry.kind == "value" and path_matches(entry.path, path) and (
                    not entry.when or cls._applies_at(entry.when, document, prefix, path)):
                yield path, node
            if isinstance(node, dict):
                for key, value in node.items():
                    if entry.kind == "key" and path_matches(entry.path, path + (key,)) and (
                            not entry.when or cls._applies_at(entry.when, document, prefix, path + (key,))):
                        yield path + (key,), key
                    stack.append((path + (key,), value))
            elif isinstance(node, list):
                for index, value in enumerate(node):
                    stack.append((path + (index,), value))

    def describe(self, entry) -> str:
        return entry.expect.describe(self.facts)

    def compare(self, record: str, entry: Checked, path: tuple, value, prefix: tuple, document) -> str | None:
        """None when the leaf is the plan's value, else one line naming the record, the leaf and the plan's value."""
        line = record.endswith(".jsonl") and path and isinstance(path[0], int)
        shown = path_text(path[1:] if line else path)
        place = f"{record} line {path[0] + 1}" if line else record
        plan = self.describe(entry)
        expect = entry.expect
        if value is None and entry.nullable:
            return None
        if isinstance(expect, Mirror):
            sibling = document
            for step in expect.sibling:
                try:
                    sibling = sibling[step]
                except (KeyError, IndexError, TypeError):
                    flag = document
                    for key in expect.error:
                        flag = flag.get(key) if isinstance(flag, dict) else None
                    if expect.error and flag is True:
                        return None  # an error result: the text is the server's message, which is content
                    return (f"{place}: {shown} mirrors {path_text(expect.sibling)}, which is missing "
                            f"(checked entry {entry.name})")
            try:
                same = strict_loads(value) == sibling
            except (ValueError, RecursionError):
                same = False
            if not same:
                return f"{place}: {shown} is not the JSON text of {path_text(expect.sibling)} (checked entry {entry.name})"
            return None
        holds_in = getattr(expect, "holds_in", None)
        if holds_in is not None:
            holds = holds_in(value, self.facts, document, self.records[record])
        else:
            holds = expect.holds(value, self.facts)
        if not holds:
            shown_value = value[:200] if isinstance(value, str) else repr(value)[:200]
            return f"{place}: {shown} is {shown_value!r}, the plan gives {plan} (checked entry {entry.name})"
        return None

    def walk(self, parsed: dict) -> list[Finding]:
        """Every leaf that holds a token of the vocabulary and is on neither list (or on two). A leaf on neither list whose
        every token is one of the row's own values agrees with the plan and cannot contradict it: it is a diagnostic, kept in
        `self.diagnostics` with its record, path and tokens."""
        found = []
        for name, documents in parsed.items():
            for prefix, document in documents:
                for path, kind, text in leaves(document):
                    if not self.token.search(text):
                        continue
                    full = prefix + path
                    matches = self.entries_for(name, full, kind, document, prefix)
                    if len(matches) == 1:
                        if isinstance(matches[0], Ignored):
                            self.matched_ignored.append(matches[0])
                        continue
                    place = f"{name} line {prefix[0] + 1}" if prefix else name
                    tokens = sorted({match.group(0) for match in self.token.finditer(text)})
                    if not matches and all(self.vocabulary.owns(token) for token in tokens):
                        self.diagnostics.append(Finding(
                            "diagnostic", f"{place}: {path_text(path)} holds {text[:80]!r}, which is on neither list; it names "
                            f"only the row's own {', '.join(tokens)}", record=name, path=full, leaf_kind=kind, text=text))
                        continue
                    found.append(Finding(
                        "unclassified", f"{place}: {path_text(path)} holds {text[:80]!r}, which is on "
                        + ("neither list" if not matches else "two lists"),
                        record=name, path=full, leaf_kind=kind, text=text, count=len(matches)))
        return found

    def entries_for(self, record: str, path: tuple, kind: str, document=None, prefix: tuple = ()) -> list:
        found = []
        for regex, entry in self.checked_records + self.ignored_records:
            if not regex.fullmatch(record):
                continue
            if entry.when and document is not None:
                applies = self._applies_at(entry.when, document, prefix, path)
                if applies is None or applies != (entry.when[3] if len(entry.when) > 3 else True):
                    continue
            covers = isinstance(getattr(entry, "expect", None), Whole)
            if covers and path_matches(entry.path + (REST,), path):
                found.append(entry)
            elif entry.kind in (kind, "any") and path_matches(entry.path, path):
                found.append(entry)
        return found


def normalise(path: tuple) -> tuple:
    return tuple(WILDCARD if isinstance(step, int) else step for step in path)
