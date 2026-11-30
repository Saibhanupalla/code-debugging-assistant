import json
from pathlib import Path

from eval import CaseKind, get_cases, materialize_suite


def _python_files(root: Path):
    return sorted(root.rglob("*.py"))


def test_all_cases_materialize_into_separate_repo_and_oracle_dirs(tmp_path):
    materialized = materialize_suite(tmp_path)

    assert len(materialized) == 18
    assert {item.case_id for item in materialized} == {
        case.case_id for case in get_cases()
    }
    for item in materialized:
        assert item.repo == tmp_path / item.case_id / "repo"
        assert item.oracle == tmp_path / item.case_id / "oracle"
        assert item.repo.is_dir()
        assert (item.oracle / "fixed").is_dir()
        assert (item.oracle / "hidden_tests").is_dir()
        assert (item.oracle / "manifest.json").is_file()


def test_hidden_tests_are_sealed_outside_indexed_repos(tmp_path):
    materialized = {item.case_id: item for item in materialize_suite(tmp_path)}

    for case in get_cases():
        item = materialized[case.case_id]
        repo_files = {
            path.relative_to(item.repo).as_posix(): path.read_text(encoding="utf-8")
            for path in item.repo.rglob("*")
            if path.is_file()
        }
        for hidden_test in case.hidden_tests:
            sealed_path = item.oracle / "hidden_tests" / hidden_test.path
            assert sealed_path.read_text(encoding="utf-8") == hidden_test.content
            assert hidden_test.path not in repo_files
            assert hidden_test.content not in repo_files.values()


def test_oracle_manifest_contains_gold_metadata_only_outside_repo(tmp_path):
    materialized = {item.case_id: item for item in materialize_suite(tmp_path)}

    for case in get_cases():
        item = materialized[case.case_id]
        metadata = json.loads(
            (item.oracle / "manifest.json").read_text(encoding="utf-8")
        )
        assert metadata["id"] == case.case_id
        assert not (item.repo / "manifest.json").exists()

        if case.kind is CaseKind.REPAIRABLE:
            assert metadata["gold_fault"] == {
                "file": case.fault.file,
                "symbol": case.fault.symbol,
            }
            assert metadata["refusal_reason"] is None
        else:
            assert metadata["gold_fault"] is None
            assert metadata["refusal_reason"] == case.refusal_reason


def test_all_generated_python_sources_compile(tmp_path):
    materialized = materialize_suite(tmp_path)

    for item in materialized:
        for path in (*_python_files(item.repo), *_python_files(item.oracle)):
            source = path.read_text(encoding="utf-8")
            compile(source, str(path), "exec")


def test_existing_case_requires_explicit_overwrite(tmp_path):
    materialize_suite(tmp_path)

    try:
        materialize_suite(tmp_path)
    except FileExistsError:
        pass
    else:
        raise AssertionError("materialization unexpectedly replaced existing cases")

    replaced = materialize_suite(tmp_path, overwrite=True)
    assert len(replaced) == 18
