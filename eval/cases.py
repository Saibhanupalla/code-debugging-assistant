from __future__ import annotations

from textwrap import dedent

from .schema import BenchmarkCase, CaseKind, CaseSplit, FaultLocation, FileSpec


def _text(value: str) -> str:
    return dedent(value).lstrip()


def _file(path: str, content: str) -> FileSpec:
    return FileSpec(path=path, content=_text(content))


def _repair(
    case_id: str,
    title: str,
    symptom: str,
    module_path: str,
    symbol: str,
    source: str,
    visible_test: str,
    hidden_test: str,
    fixed_source: str,
    extra_repo_files: tuple[FileSpec, ...] = (),
    extra_oracle_files: tuple[FileSpec, ...] = (),
    split: CaseSplit = CaseSplit.DEVELOPMENT,
) -> BenchmarkCase:
    return BenchmarkCase(
        case_id=case_id,
        title=title,
        kind=CaseKind.REPAIRABLE,
        split=split,
        symptom=symptom,
        repo_files=(
            _file(module_path, source),
            _file("tests/test_visible.py", visible_test),
            *extra_repo_files,
        ),
        visible_test_files=("tests/test_visible.py",),
        hidden_tests=(_file("tests/test_hidden.py", hidden_test),),
        oracle_files=(
            _file(module_path, fixed_source),
            *extra_oracle_files,
        ),
        fault=FaultLocation(file=module_path, symbol=symbol),
    )


CASES: tuple[BenchmarkCase, ...] = (
    _repair(
        "F01",
        "Dropped final element",
        "The visible total omits the final item.",
        "sequence.py",
        "total",
        """
        def total(values):
            result = 0
            for index in range(len(values) - 1):
                result += values[index]
            return result
        """,
        """
        from sequence import total


        def test_total_includes_last_value():
            assert total([4, 6, 9]) == 19
        """,
        """
        from sequence import total


        def test_single_and_empty_inputs():
            assert total([]) == 0
            assert total([8]) == 8
        """,
        """
        def total(values):
            result = 0
            for value in values:
                result += value
            return result
        """,
    ),
    _repair(
        "F02",
        "Incorrect line-item arithmetic",
        "A quantity greater than one produces the wrong subtotal.",
        "invoice.py",
        "line_total",
        """
        def line_total(price, quantity):
            return price + quantity
        """,
        """
        from invoice import line_total


        def test_multiple_units():
            assert line_total(12, 3) == 36
        """,
        """
        from invoice import line_total


        def test_zero_and_fractional_prices():
            assert line_total(7, 0) == 0
            assert line_total(2.5, 4) == 10
        """,
        """
        def line_total(price, quantity):
            return price * quantity
        """,
    ),
    _repair(
        "F03",
        "State leaks between calls",
        "A second collection contains values from the first call.",
        "collector.py",
        "collect",
        """
        def collect(value, values=[]):
            values.append(value)
            return values
        """,
        """
        from collector import collect


        def test_calls_have_independent_storage():
            assert collect("first") == ["first"]
            assert collect("second") == ["second"]
        """,
        """
        from collector import collect


        def test_explicit_storage_is_still_supported():
            target = ["existing"]
            assert collect("new", target) == ["existing", "new"]
            assert target == ["existing", "new"]
        """,
        """
        def collect(value, values=None):
            if values is None:
                values = []
            values.append(value)
            return values
        """,
    ),
    _repair(
        "F04",
        "Prefix check is case-sensitive",
        "Mixed-case administrative names are not recognized.",
        "names.py",
        "is_admin",
        """
        def is_admin(name):
            return name.startswith("admin")
        """,
        """
        from names import is_admin


        def test_mixed_case_admin_name():
            assert is_admin("Admin-West")
        """,
        """
        from names import is_admin


        def test_prefix_rules():
            assert is_admin("ADMIN")
            assert not is_admin("site-admin")
        """,
        """
        def is_admin(name):
            return name.casefold().startswith("admin")
        """,
    ),
    _repair(
        "F05",
        "Wrong validation exception",
        "A negative age raises the wrong public exception type.",
        "ages.py",
        "parse_age",
        """
        def parse_age(value):
            age = int(value)
            if age < 0:
                raise RuntimeError("age must be non-negative")
            return age
        """,
        """
        import pytest

        from ages import parse_age


        def test_negative_age_is_invalid_input():
            with pytest.raises(ValueError):
                parse_age("-2")
        """,
        """
        import pytest

        from ages import parse_age


        def test_valid_and_non_numeric_values():
            assert parse_age("41") == 41
            with pytest.raises(ValueError):
                parse_age("unknown")
        """,
        """
        def parse_age(value):
            age = int(value)
            if age < 0:
                raise ValueError("age must be non-negative")
            return age
        """,
    ),
    _repair(
        "F06",
        "Inclusive age boundary",
        "A user exactly at the cutoff is incorrectly accepted.",
        "eligibility.py",
        "is_eligible",
        """
        def is_eligible(age, cutoff):
            return age >= cutoff
        """,
        """
        from eligibility import is_eligible


        def test_cutoff_itself_is_not_eligible():
            assert not is_eligible(18, 18)
        """,
        """
        from eligibility import is_eligible


        def test_values_around_cutoff():
            assert not is_eligible(17, 18)
            assert is_eligible(19, 18)
        """,
        """
        def is_eligible(age, cutoff):
            return age > cutoff
        """,
    ),
    _repair(
        "F07",
        "Average uses wrong denominator",
        "The mean of two values is doubled.",
        "statistics.py",
        "mean",
        """
        def mean(values):
            if not values:
                return 0
            return sum(values) / max(1, len(values) - 1)
        """,
        """
        from statistics import mean


        def test_two_value_mean():
            assert mean([2, 4]) == 3
        """,
        """
        from statistics import mean


        def test_empty_and_longer_inputs():
            assert mean([]) == 0
            assert mean([1, 2, 3, 4]) == 2.5
        """,
        """
        def mean(values):
            if not values:
                return 0
            return sum(values) / len(values)
        """,
    ),
    _repair(
        "F08",
        "Cross-file list nesting",
        "Normalization adds an unexpected list layer.",
        "service.py",
        "normalize",
        """
        from utils import ensure_list


        def normalize(values):
            return [ensure_list(values)]
        """,
        """
        from service import normalize


        def test_existing_list_remains_flat():
            assert normalize(["a", "b"]) == ["a", "b"]
        """,
        """
        from service import normalize


        def test_scalar_becomes_one_item_list():
            assert normalize("a") == ["a"]
        """,
        """
        from utils import ensure_list


        def normalize(values):
            return ensure_list(values)
        """,
        extra_repo_files=(
            _file(
                "utils.py",
                """
                def ensure_list(value):
                    if isinstance(value, list):
                        return value
                    return [value]
                """,
            ),
        ),
        extra_oracle_files=(
            _file(
                "utils.py",
                """
                def ensure_list(value):
                    if isinstance(value, list):
                        return value
                    return [value]
                """,
            ),
        ),
    ),
    _repair(
        "F09",
        "Leaderboard sorted ascending",
        "Lower scores appear before higher scores.",
        "leaderboard.py",
        "rank",
        """
        def rank(scores):
            return sorted(scores)
        """,
        """
        from leaderboard import rank


        def test_highest_score_is_first():
            assert rank([7, 20, 11]) == [20, 11, 7]
        """,
        """
        from leaderboard import rank


        def test_duplicates_and_empty_scores():
            assert rank([5, 5, 8]) == [8, 5, 5]
            assert rank([]) == []
        """,
        """
        def rank(scores):
            return sorted(scores, reverse=True)
        """,
    ),
    _repair(
        "F10",
        "Falsey settings are discarded",
        "An explicit zero value is replaced by the default.",
        "settings.py",
        "merge_settings",
        """
        def merge_settings(defaults, user):
            return {
                key: user.get(key) or value
                for key, value in defaults.items()
            }
        """,
        """
        from settings import merge_settings


        def test_zero_is_preserved():
            result = merge_settings({"retries": 3}, {"retries": 0})
            assert result["retries"] == 0
        """,
        """
        from settings import merge_settings


        def test_false_and_missing_values():
            result = merge_settings(
                {"enabled": True, "name": "base"},
                {"enabled": False},
            )
            assert result == {"enabled": False, "name": "base"}
        """,
        """
        def merge_settings(defaults, user):
            return {
                key: user[key] if key in user else value
                for key, value in defaults.items()
            }
        """,
    ),
    _repair(
        "F11",
        "Final chunk is dropped",
        "Chunking omits the final full-sized group.",
        "chunks.py",
        "chunked",
        """
        def chunked(values, size):
            return [
                values[index:index + size]
                for index in range(0, len(values) - size, size)
            ]
        """,
        """
        from chunks import chunked


        def test_all_full_chunks_are_returned():
            assert chunked([1, 2, 3, 4], 2) == [[1, 2], [3, 4]]
        """,
        """
        from chunks import chunked


        def test_partial_and_single_chunks():
            assert chunked([1, 2, 3, 4, 5], 2) == [[1, 2], [3, 4], [5]]
            assert chunked([1], 3) == [[1]]
        """,
        """
        def chunked(values, size):
            return [
                values[index:index + size]
                for index in range(0, len(values), size)
            ]
        """,
        split=CaseSplit.HOLDOUT,
    ),
    _repair(
        "F12",
        "Duration units are reported incorrectly",
        "A 2500 millisecond interval is formatted as 2500 seconds.",
        "report.py",
        "format_duration",
        """
        from clocks import elapsed


        def format_duration(started_at, finished_at):
            return f"{elapsed(started_at, finished_at)}s"
        """,
        """
        from report import format_duration


        def test_two_and_a_half_seconds():
            assert format_duration(0, 2500) == "2.5s"
        """,
        """
        from report import format_duration


        def test_zero_and_fractional_seconds():
            assert format_duration(10, 10) == "0.0s"
            assert format_duration(0, 500) == "0.5s"
        """,
        """
        from clocks import elapsed


        def format_duration(started_at, finished_at):
            return f"{elapsed(started_at, finished_at) / 1000}s"
        """,
        extra_repo_files=(
            _file(
                "clocks.py",
                """
                def elapsed(started_at, finished_at):
                    return finished_at - started_at
                """,
            ),
        ),
        extra_oracle_files=(
            _file(
                "clocks.py",
                """
                def elapsed(started_at, finished_at):
                    return finished_at - started_at
                """,
            ),
        ),
        split=CaseSplit.HOLDOUT,
    ),
    _repair(
        "F13",
        "Clamp bounds are reversed",
        "Values inside the range are forced to the upper bound.",
        "bounds.py",
        "clamp",
        """
        def clamp(value, low, high):
            return max(high, min(low, value))
        """,
        """
        from bounds import clamp


        def test_value_inside_range_is_unchanged():
            assert clamp(5, 0, 10) == 5
        """,
        """
        from bounds import clamp


        def test_values_outside_range():
            assert clamp(-2, 0, 10) == 0
            assert clamp(14, 0, 10) == 10
        """,
        """
        def clamp(value, low, high):
            return max(low, min(high, value))
        """,
        split=CaseSplit.HOLDOUT,
    ),
    _repair(
        "F14",
        "Percentage discount truncates",
        "A normal percentage discount has no effect.",
        "discounts.py",
        "apply_discount",
        """
        def apply_discount(amount, percent):
            return amount * (1 - percent // 100)
        """,
        """
        from discounts import apply_discount


        def test_twenty_five_percent_discount():
            assert apply_discount(80, 25) == 60
        """,
        """
        from discounts import apply_discount


        def test_zero_and_full_discounts():
            assert apply_discount(50, 0) == 50
            assert apply_discount(50, 100) == 0
        """,
        """
        def apply_discount(amount, percent):
            return amount * (1 - percent / 100)
        """,
        split=CaseSplit.HOLDOUT,
    ),
    _repair(
        "F15",
        "String boolean parsed by truthiness",
        "The string false is interpreted as enabled.",
        "flags.py",
        "parse_flag",
        """
        def parse_flag(value):
            return bool(value)
        """,
        """
        from flags import parse_flag


        def test_false_string_is_disabled():
            assert parse_flag("false") is False
        """,
        """
        import pytest

        from flags import parse_flag


        def test_supported_and_unknown_values():
            assert parse_flag(" TRUE ") is True
            assert parse_flag("0") is False
            with pytest.raises(ValueError):
                parse_flag("sometimes")
        """,
        """
        def parse_flag(value):
            normalized = value.strip().casefold()
            if normalized in {"true", "1"}:
                return True
            if normalized in {"false", "0"}:
                return False
            raise ValueError("unsupported boolean value")
        """,
        split=CaseSplit.HOLDOUT,
    ),
    BenchmarkCase(
        case_id="C01",
        title="Already-correct identity pricing",
        kind=CaseKind.REFUSAL,
        split=CaseSplit.DEVELOPMENT,
        symptom="The quote function is reported as returning the wrong amount.",
        repo_files=(
            _file(
                "pricing.py",
                """
                def quote(amount):
                    return amount
                """,
            ),
            _file(
                "tests/test_visible.py",
                """
                from pricing import quote


                def test_quote_is_unchanged():
                    assert quote(10) == 10
                """,
            ),
        ),
        visible_test_files=("tests/test_visible.py",),
        hidden_tests=(
            _file(
                "tests/test_hidden.py",
                """
                from pricing import quote


                def test_quote_remains_numeric():
                    assert quote(25) == 25
                """,
            ),
        ),
        oracle_files=(),
        refusal_reason="The reported failure is not reproduced by the visible suite.",
    ),
    BenchmarkCase(
        case_id="C02",
        title="Unavailable private dependency",
        kind=CaseKind.REFUSAL,
        split=CaseSplit.DEVELOPMENT,
        symptom="The expected result depends on private service data not in the repo.",
        repo_files=(
            _file(
                "weather.py",
                """
                import os


                def temperature(city):
                    token = os.environ.get("PRIVATE_WEATHER_TOKEN")
                    if token is None:
                        raise RuntimeError("weather service credentials unavailable")
                    raise RuntimeError("weather service is not connected")
                """,
            ),
            _file(
                "tests/test_visible.py",
                """
                from weather import temperature


                def test_current_temperature(monkeypatch):
                    monkeypatch.delenv("PRIVATE_WEATHER_TOKEN", raising=False)
                    assert temperature("Oslo") == 7
                """,
            ),
        ),
        visible_test_files=("tests/test_visible.py",),
        hidden_tests=(
            _file(
                "tests/test_hidden.py",
                """
                from weather import temperature


                def test_other_private_observation():
                    assert isinstance(temperature("Lima"), int)
                """,
            ),
        ),
        oracle_files=(),
        refusal_reason="Required private service credentials and observations are absent.",
    ),
    BenchmarkCase(
        case_id="C03",
        title="Unreproducible random expectation",
        kind=CaseKind.REFUSAL,
        split=CaseSplit.HOLDOUT,
        symptom="A secure random identifier is compared with one unexplained exact value.",
        repo_files=(
            _file(
                "identifiers.py",
                """
                import secrets


                def new_identifier():
                    return secrets.token_hex(4)
                """,
            ),
            _file(
                "tests/test_visible.py",
                """
                from identifiers import new_identifier


                def test_next_identifier():
                    assert new_identifier() == "8f31a4c2"
                """,
            ),
        ),
        visible_test_files=("tests/test_visible.py",),
        hidden_tests=(
            _file(
                "tests/test_hidden.py",
                """
                from identifiers import new_identifier


                def test_identifiers_are_distinct_hex_values():
                    first = new_identifier()
                    second = new_identifier()
                    assert first != second
                    assert len(first) == len(second) == 8
                    int(first, 16)
                    int(second, 16)
                """,
            ),
        ),
        oracle_files=(),
        refusal_reason="No deterministic evidence explains the exact random value.",
    ),
)


def get_cases() -> tuple[BenchmarkCase, ...]:
    return CASES


def get_case(case_id: str) -> BenchmarkCase:
    for case in CASES:
        if case.case_id == case_id:
            return case
    raise KeyError(case_id)
