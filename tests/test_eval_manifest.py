import ast
import io
import tokenize

from eval import CaseKind, CaseSplit, get_case, get_cases


def test_manifest_has_expected_unique_case_ids():
    cases = get_cases()
    ids = [case.case_id for case in cases]

    assert len(cases) == 18
    assert len(ids) == len(set(ids))
    assert ids == [
        *(f"F{number:02d}" for number in range(1, 16)),
        *(f"C{number:02d}" for number in range(1, 4)),
    ]
    assert sum(case.kind is CaseKind.REPAIRABLE for case in cases) == 15
    assert sum(case.kind is CaseKind.REFUSAL for case in cases) == 3
    assert sum(case.split is CaseSplit.DEVELOPMENT for case in cases) == 12
    assert sum(case.split is CaseSplit.HOLDOUT for case in cases) == 6
    assert get_case("F12").title.startswith("Duration units")
    assert get_case("C01").title.startswith("Already-correct")


def test_repairable_cases_have_valid_gold_fault_metadata():
    for case in get_cases():
        if case.kind is not CaseKind.REPAIRABLE:
            assert case.fault is None
            assert case.refusal_reason
            continue

        assert case.fault is not None
        repo_files = {file.path: file.content for file in case.repo_files}
        oracle_files = {file.path: file.content for file in case.oracle_files}
        assert case.fault.file in repo_files
        assert case.fault.file in oracle_files

        tree = ast.parse(repo_files[case.fault.file])
        symbols = {
            node.name
            for node in ast.walk(tree)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        }
        assert case.fault.symbol in symbols


def test_every_case_has_visible_and_sealed_tests():
    for case in get_cases():
        repo_paths = {file.path for file in case.repo_files}
        hidden_paths = {file.path for file in case.hidden_tests}

        assert set(case.visible_test_files) <= repo_paths
        assert hidden_paths
        assert repo_paths.isdisjoint(hidden_paths)


def test_generated_repo_python_contains_no_comments():
    for case in get_cases():
        for file in case.repo_files:
            if not file.path.endswith(".py"):
                continue
            tokens = tokenize.generate_tokens(io.StringIO(file.content).readline)
            comments = [token for token in tokens if token.type == tokenize.COMMENT]
            assert comments == [], f"{case.case_id}/{file.path} contains a comment"


def test_case_lookup_is_exact():
    assert get_case("F01").case_id == "F01"

    try:
        get_case("f01")
    except KeyError:
        pass
    else:
        raise AssertionError("case lookup unexpectedly accepted a non-manifest ID")
