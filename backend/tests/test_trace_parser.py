"""Tests for parsing Python traceback and application log text."""

from pathlib import Path

import pytest

from app.core.trace_parser import Frame, ParsedTrace, parse_trace, project_frames


FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> str:
    """Load a traceback fixture as text."""
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_parses_frames_and_keyerror() -> None:
    """Frames stay in call order and retain their source lines."""
    parsed = parse_trace(load_fixture("simple_keyerror.txt"))

    assert parsed is not None
    assert parsed.error_type == "KeyError"
    assert parsed.message == "'price'"
    assert [(frame.file, frame.line, frame.function) for frame in parsed.frames] == [
        ("shop/app.py", 18, "dispatch_request"),
        ("shop/orders.py", 42, "create_order"),
        ("shop/orders.py", 17, "calculate_total"),
    ]
    assert parsed.frames[-1].code == "return item['price'] * quantity"
    assert parsed.raw.startswith("Traceback (most recent call last):")


@pytest.mark.parametrize(
    ("fixture", "error_type", "message"),
    [
        (
            "none_attribute.txt",
            "AttributeError",
            "'NoneType' object has no attribute 'discount'",
        ),
        ("zero_division.txt", "ZeroDivisionError", "division by zero"),
        ("no_message.txt", "KeyError", ""),
    ],
)
def test_parses_common_exception_forms(
    fixture: str, error_type: str, message: str
) -> None:
    """Common exceptions, including a bare exception, are extracted."""
    parsed = parse_trace(load_fixture(fixture))

    assert parsed is not None
    assert parsed.error_type == error_type
    assert parsed.message == message


def test_ignores_noisy_log_lines() -> None:
    """Timestamped traceback lines are parsed without absorbing nearby logs."""
    parsed = parse_trace(load_fixture("noisy_log.txt"))

    assert parsed is not None
    assert parsed.error_type == "ValueError"
    assert parsed.message == "invalid page number"
    assert len(parsed.frames) == 2
    assert "INFO shop.orders" not in parsed.message


def test_returns_last_traceback() -> None:
    """When a log contains multiple exceptions, the final traceback wins."""
    parsed = parse_trace(load_fixture("multiple_tracebacks.txt"))

    assert parsed is not None
    assert parsed.error_type == "ZeroDivisionError"
    assert parsed.message == "division by zero"
    assert parsed.frames[-1].function == "average_order_value"


def test_marks_chained_exceptions_and_returns_last_exception() -> None:
    """Chained exceptions yield the final exception and a chained flag."""
    parsed = parse_trace(load_fixture("chained.txt"))

    assert parsed is not None
    assert parsed.error_type == "RuntimeError"
    assert parsed.message == "could not apply discount"
    assert parsed.is_chained is True
    assert parsed.frames[-1].function == "apply_discount"


def test_parses_multiline_message_without_following_log_noise() -> None:
    """Indented exception continuations belong to the message."""
    parsed = parse_trace(load_fixture("multiline_message.txt"))

    assert parsed is not None
    assert parsed.error_type == "RuntimeError"
    assert parsed.message == "discount calculation failed\ncoupon code was expired"


@pytest.mark.parametrize(
    "text",
    [
        "",
        "INFO shop.orders - startup complete\nDEBUG shop.orders - ready",
        "Traceback is mentioned here, but this is not a traceback.",
        "garbage input",
    ],
)
def test_returns_none_without_a_traceback(text: str) -> None:
    """Empty, noisy, and malformed input does not raise or parse."""
    assert parse_trace(text) is None


def test_malformed_frame_number_does_not_raise() -> None:
    """An oversized frame number is ignored without losing the exception."""
    text = (
        'Traceback (most recent call last):\n'
        f'  File "shop/orders.py", line {"9" * 5000}, in create_order\n'
        "KeyError: 'price'\n"
    )

    parsed = parse_trace(text)

    assert parsed is not None
    assert parsed.error_type == "KeyError"
    assert parsed.frames == []


def test_parses_module_prefixed_exception() -> None:
    """Exception names may include their defining modules."""
    parsed = parse_trace(
        'Traceback (most recent call last):\n'
        '  File "shop/orders.py", line 9, in create_order\n'
        '    raise_error()\n'
        'sqlalchemy.exc.OperationalError: database unavailable\n'
    )

    assert parsed is not None
    assert parsed.error_type == "sqlalchemy.exc.OperationalError"
    assert parsed.message == "database unavailable"


def test_parses_windows_paths_and_filters_outside_repository() -> None:
    """Windows path separators are normalized and external frames are dropped."""
    parsed = ParsedTrace(
        error_type="KeyError",
        message="'price'",
        frames=[
            Frame(
                file=r"C:\work\shop\orders.py",
                line=17,
                function="calculate_total",
                code="return item['price']",
            ),
            Frame(
                file=r"C:\Python311\Lib\site-packages\flask\app.py",
                line=100,
                function="dispatch_request",
                code=None,
            ),
        ],
        raw="traceback",
        is_chained=False,
    )

    frames = project_frames(parsed, r"C:\work")

    assert len(frames) == 1
    assert frames[0].file == "shop/orders.py"
    assert frames[0].line == 17
