"""Parse Python traceback text and select frames belonging to a repository."""

import ntpath
import os
import re
from typing import Optional

from pydantic import BaseModel


class Frame(BaseModel):
    """A single Python traceback frame."""

    file: str
    line: int
    function: str
    code: str | None = None


class ParsedTrace(BaseModel):
    """Structured details extracted from the last traceback in text."""

    error_type: str
    message: str
    frames: list[Frame]
    raw: str
    is_chained: bool


_TRACEBACK_MARKER = "Traceback (most recent call last):"
_CHAIN_MARKERS = (
    "During handling of the above exception, another exception occurred:",
    "The above exception was the direct cause of the following exception:",
)
_FRAME_PATTERN = re.compile(r'^\s*File "(.+)", line (\d+), in (.*)$')
_EXCEPTION_PATTERN = re.compile(
    r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*):(?:[ \t]*(.*))?$"
)
_BARE_EXCEPTION_PATTERN = re.compile(r"^([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*)$")
_TIMESTAMP_PATTERN = re.compile(
    r"^\s*\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?\s+"
)
_LEVEL_PATTERN = re.compile(
    r"^\s*(?:\[(?:DEBUG|INFO|WARNING|ERROR|CRITICAL)\]|"
    r"(?:DEBUG|INFO|WARNING|ERROR|CRITICAL))\s+",
    re.IGNORECASE,
)
_LOGGER_PATTERN = re.compile(r"^\s*[\w.-]+\s+-\s?")


def _clean_log_prefix(line: str) -> tuple[str, bool]:
    """Remove common timestamp, level, and logger prefixes from a log line."""
    cleaned = line
    had_prefix = False

    timestamp = _TIMESTAMP_PATTERN.match(cleaned)
    if timestamp is not None:
        cleaned = cleaned[timestamp.end() :]
        had_prefix = True

    level = _LEVEL_PATTERN.match(cleaned)
    if level is not None:
        cleaned = cleaned[level.end() :]
        had_prefix = True

    logger = _LOGGER_PATTERN.match(cleaned)
    if logger is not None:
        cleaned = cleaned[logger.end() :]
        had_prefix = True

    return cleaned, had_prefix


def _parse_exception(line: str) -> Optional[tuple[str, str]]:
    """Extract an exception class and message from a traceback line."""
    candidate = line.strip()
    match = _EXCEPTION_PATTERN.fullmatch(candidate)
    if match is not None:
        return match.group(1), match.group(2) or ""

    bare_match = _BARE_EXCEPTION_PATTERN.fullmatch(candidate)
    if bare_match is not None:
        return bare_match.group(1), ""
    return None


def parse_trace(text: str) -> ParsedTrace | None:
    """Parse the last Python traceback in arbitrary pasted text.

    Returns ``None`` when no complete traceback with an exception line is found.
    """
    if not text:
        return None

    lines = [_clean_log_prefix(line) for line in text.splitlines()]
    starts = [
        index
        for index, (line, _) in enumerate(lines)
        if line.strip() == _TRACEBACK_MARKER
    ]
    if not starts:
        return None

    start = starts[-1]
    is_chained = any(
        line.strip() in _CHAIN_MARKERS
        for line, _ in lines[:start]
    )
    frames: list[Frame] = []
    cleaned_block = [lines[start][0].strip()]
    exception: Optional[tuple[str, str]] = None
    exception_index: Optional[int] = None

    index = start + 1
    while index < len(lines):
        line, had_log_prefix = lines[index]
        stripped = line.strip()
        if not stripped:
            cleaned_block.append("")
            index += 1
            continue

        if stripped == _TRACEBACK_MARKER or stripped in _CHAIN_MARKERS:
            break

        exception = _parse_exception(line)
        if exception is not None:
            exception_index = index
            cleaned_block.append(line.rstrip())
            break

        frame_match = _FRAME_PATTERN.match(line)
        if frame_match is not None:
            try:
                frame_line = int(frame_match.group(2))
            except ValueError:
                cleaned_block.append(line.rstrip())
                index += 1
                continue
            frame = Frame(
                file=frame_match.group(1),
                line=frame_line,
                function=frame_match.group(3),
            )
            code: Optional[str] = None
            if index + 1 < len(lines):
                source_line, source_has_prefix = lines[index + 1]
                source_text = source_line.strip()
                if (
                    source_text
                    and (not source_has_prefix or source_line[:1].isspace())
                    and _FRAME_PATTERN.match(source_line) is None
                    and _parse_exception(source_line) is None
                    and source_text != _TRACEBACK_MARKER
                    and source_text not in _CHAIN_MARKERS
                ):
                    code = source_text
                    frames.append(
                        Frame(
                            file=frame.file,
                            line=frame.line,
                            function=frame.function,
                            code=code,
                        )
                    )
                    cleaned_block.append(line.rstrip())
                    cleaned_block.append(source_line.rstrip())
                    index += 2
                    continue
            frame.code = code
            frames.append(frame)
            cleaned_block.append(line.rstrip())
            index += 1
            continue

        # Ignore unstructured log noise rather than mistaking it for a message.
        if had_log_prefix:
            index += 1
            continue
        cleaned_block.append(line.rstrip())
        index += 1

    if exception is None or exception_index is None:
        return None

    error_type, message = exception
    message_lines = [message] if message else []
    index = exception_index + 1
    while index < len(lines):
        line, _ = lines[index]
        if not line.strip():
            break
        if not line[:1].isspace():
            break
        message_lines.append(line.strip())
        cleaned_block.append(line.rstrip())
        index += 1

    return ParsedTrace(
        error_type=error_type,
        message="\n".join(message_lines),
        frames=frames,
        raw="\n".join(cleaned_block).rstrip(),
        is_chained=is_chained,
    )


def project_frames(parsed: ParsedTrace, repo_root: str) -> list[Frame]:
    """Return frames inside ``repo_root`` with normalized relative paths."""
    projected: list[Frame] = []

    root_is_windows = bool(ntpath.splitdrive(repo_root)[0]) or "\\" in repo_root
    for frame in parsed.frames:
        frame_is_windows = bool(ntpath.splitdrive(frame.file)[0]) or "\\" in frame.file

        if root_is_windows or frame_is_windows:
            if not root_is_windows:
                continue
            root = ntpath.normcase(ntpath.normpath(repo_root))
            candidate = frame.file
            if not ntpath.isabs(candidate):
                candidate = ntpath.join(root, candidate.replace("/", "\\"))
            candidate = ntpath.normcase(ntpath.normpath(candidate))
            try:
                if ntpath.commonpath([root, candidate]) != root:
                    continue
                relative = ntpath.relpath(candidate, root).replace("\\", "/")
            except ValueError:
                continue
        else:
            root = os.path.abspath(repo_root)
            candidate = frame.file
            if not os.path.isabs(candidate):
                candidate = os.path.join(root, candidate)
            candidate = os.path.abspath(candidate)
            try:
                if os.path.commonpath([root, candidate]) != root:
                    continue
                relative = os.path.relpath(candidate, root).replace("\\", "/")
            except ValueError:
                continue

        projected.append(
            Frame(
                file=relative,
                line=frame.line,
                function=frame.function,
                code=frame.code,
            )
        )

    return projected
