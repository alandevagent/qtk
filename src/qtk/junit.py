"""JUnit XML, the format CI systems show test results in: read what test frameworks wrote on the
target, write one merged report on the host.

XML from the target is untrusted. It is size-capped, documents with a DOCTYPE or ENTITY are
refused (entity expansion bombs), and nothing from it is passed through: every report we write
is built from scratch, with control characters stripped and long texts cut.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

from qtk.errors import QtkError

Status = Literal["passed", "failed", "error", "skipped"]

MAX_XML_BYTES = 16 * 1024 * 1024
MAX_TEXT = 64 * 1024
# Characters XML 1.0 cannot hold, plus ANSI colour/cursor escapes from test output.
_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]")
_ILLEGAL_RE = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]")


@dataclass(frozen=True)
class Case:
    suite: str
    name: str
    status: Status
    time: float = 0.0
    message: str = ""
    detail: str = ""  # failure text: assertion output, backtrace, sanitizer report
    output: str = ""  # stdout/stderr worth keeping

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def xml_safe(text: str, limit: int = MAX_TEXT) -> str:
    """Text that is valid inside XML and not absurdly long."""
    text = _ILLEGAL_RE.sub("", _ANSI_RE.sub("", text))
    if len(text) > limit:
        text = text[: limit // 2] + "\n[... cut by qtk ...]\n" + text[-limit // 2 :]
    return text


def parse(text: str, *, default_suite: str) -> list[Case]:
    """Test cases from a JUnit-style report (GoogleTest, Catch2 and CppUTest all write one)."""
    if len(text) > MAX_XML_BYTES:
        raise QtkError("test report is too large")
    if "<!DOCTYPE" in text or "<!ENTITY" in text:
        raise QtkError("test report contains a DOCTYPE or ENTITY declaration; refused")
    try:
        root = ET.fromstring(text)  # noqa: S314 - DOCTYPE/ENTITY rejected above
    except ET.ParseError as exc:
        raise QtkError(f"test report is not valid XML: {exc}") from None
    cases: list[Case] = []
    # <testsuites><testsuite>... (GoogleTest, Catch2) or a bare <testsuite> (CppUTest).
    for suite in list(root.iter("testsuite")) or [root]:
        for case in suite.findall("testcase"):
            cases.append(_case(case, suite.get("name") or default_suite))
    return cases


def _case(element: ET.Element, suite_name: str) -> Case:
    status: Status = "passed"
    message = detail = ""
    for tag, kind in (("failure", "failed"), ("error", "error"), ("skipped", "skipped")):
        child = element.find(tag)
        if child is not None:
            status = kind  # type: ignore[assignment]  # kind is one of the Status literals
            # CppUTest writes line breaks in a message as the text "{newline}".
            message = child.get("message", "").replace("{newline}", "\n")
            detail = (child.text or "").strip()
            break
    # GoogleTest marks skipped tests with result="skipped" (and status="notrun" for disabled).
    if status == "passed" and element.get("result") == "skipped":
        status = "skipped"
    if status == "passed" and element.get("status") == "notrun":
        status = "skipped"
    output = "".join((element.findtext(tag) or "") for tag in ("system-out", "system-err"))
    try:
        seconds = float(element.get("time") or 0.0)
    except ValueError:
        seconds = 0.0
    return Case(
        suite=xml_safe(element.get("classname") or suite_name, 512),
        name=xml_safe(element.get("name") or "unnamed", 512),
        status=status,
        time=seconds,
        message=xml_safe(message, 4096),
        detail=xml_safe(detail),
        output=xml_safe(output),
    )


def summary(cases: Sequence[Case]) -> dict[str, int]:
    counts = {"tests": len(cases), "failures": 0, "errors": 0, "skipped": 0}
    for case in cases:
        if case.status == "failed":
            counts["failures"] += 1
        elif case.status == "error":
            counts["errors"] += 1
        elif case.status == "skipped":
            counts["skipped"] += 1
    return counts


def write(path: Path, cases: Iterable[Case], *, name: str = "qtk") -> None:
    """One <testsuites> report with a <testsuite> per suite, in first-seen order."""
    cases = list(cases)
    suites: dict[str, list[Case]] = {}
    for case in cases:
        suites.setdefault(case.suite, []).append(case)
    root = ET.Element("testsuites", _counts(name, cases))
    for suite_name, members in suites.items():
        suite = ET.SubElement(root, "testsuite", _counts(suite_name, members))
        for case in members:
            element = ET.SubElement(
                suite,
                "testcase",
                {"classname": case.suite, "name": case.name, "time": f"{case.time:.3f}"},
            )
            if case.status in ("failed", "error"):
                tag = "failure" if case.status == "failed" else "error"
                child = ET.SubElement(element, tag, {"message": xml_safe(case.message, 4096)})
                child.text = xml_safe(case.detail)
            elif case.status == "skipped":
                ET.SubElement(element, "skipped")
            if case.output:
                ET.SubElement(element, "system-out").text = xml_safe(case.output)
    ET.indent(root)
    path.parent.mkdir(parents=True, exist_ok=True)
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)


def _counts(name: str, cases: Sequence[Case]) -> dict[str, str]:
    counts = summary(cases)
    attrs = {"name": xml_safe(name, 512)}
    attrs |= {key: str(value) for key, value in counts.items()}
    attrs["time"] = f"{sum(c.time for c in cases):.3f}"
    return attrs
