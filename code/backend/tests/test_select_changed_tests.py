"""
Unit tests for code/backend/scripts/select_changed_tests.py.

Follows the AAA (Arrange, Act, Assert) pattern across Normal, Edge, and
Extraordinary test cases with isolated git/filesystem mocks.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent.parent

if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from scripts.select_changed_tests import (  # noqa: E402
    ZERO_SHA,
    discover_all_tests,
    get_changed_files_from_git,
    main,
    select_affected_tests,
    validate_git_ref,
)


class TestNormalCases:
    """Happy-path selection across leaf modules, tests, memory, data, and hubs."""

    def test_select_affected_tests_leaf_museum_adapter_selects_only_discovery_tests(self):
        # Arrange
        changed = ["code/backend/src/services/museums/met.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert "code/backend/tests/test_museum_discovery.py" in selected
        assert "code/backend/tests/test_bot_defense.py" not in selected
        assert "code/backend/tests/test_bulk_import.py" not in selected
        assert "code/backend/tests/test_s3_service.py" not in selected
        assert "code/backend/tests/test_memory_integrity.py" not in selected

    def test_select_affected_tests_worker_depiction_scorer_selects_scorer_and_discovery(self):
        # Arrange
        changed = ["code/backend/src/services/worker_depiction_scorer.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert "code/backend/tests/test_worker_depiction_scorer.py" in selected
        assert "code/backend/tests/test_museum_discovery.py" in selected
        assert "code/backend/tests/test_bot_defense.py" not in selected

    def test_select_affected_tests_direct_test_file_edit_selects_only_that_test(self):
        # Arrange
        changed = ["code/backend/tests/test_bot_defense.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert selected == ["code/backend/tests/test_bot_defense.py"]

    def test_select_affected_tests_memory_files_select_only_memory_integrity(self):
        # Arrange
        changed = ["MEMORY.md", ".agents/memory/archive.md"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert selected == ["code/backend/tests/test_memory_integrity.py"]

    def test_select_affected_tests_data_sql_selects_seed_and_ingestion(self):
        # Arrange
        changed = ["code/backend/data/filtered_small.sql"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert "code/backend/tests/test_seed_db.py" in selected
        assert "code/backend/tests/test_ingestion.py" in selected

    def test_select_affected_tests_object_repository_includes_test_main(self):
        # Arrange
        changed = ["code/backend/src/repositories/object_repository.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert "code/backend/tests/test_main.py" in selected

    def test_select_affected_tests_hub_main_fans_out_to_all_app_tests(self):
        # Arrange
        changed = ["code/backend/src/main.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        for expected in (
            "code/backend/tests/test_main.py",
            "code/backend/tests/test_bot_defense.py",
            "code/backend/tests/test_bulk_import.py",
            "code/backend/tests/test_museum_discovery.py",
            "code/backend/tests/test_user_management_and_reset.py",
        ):
            assert expected in selected

    def test_main_relative_to_backend_outputs_backend_relative_paths(self, capsys):
        # Arrange
        argv = [
            "--files",
            "code/backend/tests/test_bot_defense.py",
            "--relative-to-backend",
        ]

        # Act
        exit_code = main(argv)
        captured = capsys.readouterr()

        # Assert
        assert exit_code == 0
        assert captured.out.strip().splitlines() == ["tests/test_bot_defense.py"]


class TestEdgeCases:
    """Boundary conditions, unrelated files, full-suite triggers, and zero SHAs."""

    def test_select_affected_tests_empty_file_list_returns_empty(self):
        # Arrange
        changed: list[str] = []

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert selected == []

    def test_select_affected_tests_frontend_and_docs_only_returns_empty(self):
        # Arrange
        changed = ["README.md", "code/frontend/src/App.jsx"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert selected == []

    @pytest.mark.parametrize(
        "trigger_path",
        [
            "code/backend/requirements.txt",
            "code/backend/alembic/versions/foo.py",
            "code/backend/scripts/select_changed_tests.py",
            ".github/workflows/backend-ci.yml",
        ],
    )
    def test_select_affected_tests_full_suite_triggers_select_all_tests(
        self, trigger_path: str
    ):
        # Arrange
        all_tests = discover_all_tests(REPO_ROOT)

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, [trigger_path])

        # Assert
        assert full_suite is True
        assert selected == all_tests

    def test_select_affected_tests_deleted_test_file_is_ignored_gracefully(self):
        # Arrange
        changed = ["code/backend/tests/test_deleted_nonexistent.py"]

        # Act
        selected, full_suite = select_affected_tests(REPO_ROOT, changed)

        # Assert
        assert full_suite is False
        assert selected == []

    def test_get_changed_files_from_git_zero_sha_falls_back_to_full_suite(self):
        # Arrange & Act
        with patch("scripts.select_changed_tests._run_git") as mock_run_git:
            changed, fallback = get_changed_files_from_git(REPO_ROOT, ZERO_SHA, "HEAD")

        # Assert
        assert fallback is True
        assert changed == []
        mock_run_git.assert_not_called()


class TestExtraordinaryCases:
    """Invalid refs, subprocess failures, syntax errors, and JSON CLI contract."""

    @pytest.mark.parametrize(
        "bad_ref",
        [
            "",
            "--exec=evil",
            "-n",
            "main\x00bad",
            "main branch",
        ],
    )
    def test_validate_git_ref_rejects_malicious_or_malformed_refs(self, bad_ref: str):
        # Arrange & Act & Assert
        with pytest.raises(ValueError):
            validate_git_ref(bad_ref)

    def test_get_changed_files_from_git_subprocess_failure_falls_back_to_full_suite(self):
        # Arrange
        cat_file_ok = SimpleNamespace(returncode=0, stdout="", stderr="")
        diff_failed = SimpleNamespace(returncode=128, stdout="", stderr="fatal: bad diff")

        # Act
        with patch(
            "scripts.select_changed_tests._run_git",
            side_effect=[cat_file_ok, diff_failed],
        ):
            changed, fallback = get_changed_files_from_git(
                REPO_ROOT, "abc1234", "HEAD"
            )

        # Assert
        assert fallback is True
        assert changed == []

    def test_select_affected_tests_syntax_error_in_temp_repo_falls_back_to_full_suite(
        self, tmp_path: Path
    ):
        # Arrange
        src_dir = tmp_path / "code" / "backend" / "src"
        tests_dir = tmp_path / "code" / "backend" / "tests"
        src_dir.mkdir(parents=True)
        tests_dir.mkdir(parents=True)

        (src_dir / "broken.py").write_text("def oops(:\n", encoding="utf-8")
        (tests_dir / "test_alpha.py").write_text("def test_a(): pass\n", encoding="utf-8")
        (tests_dir / "test_beta.py").write_text("def test_b(): pass\n", encoding="utf-8")

        # Act
        selected, full_suite = select_affected_tests(
            tmp_path, ["code/backend/src/broken.py"]
        )

        # Assert
        assert full_suite is True
        assert selected == [
            "code/backend/tests/test_alpha.py",
            "code/backend/tests/test_beta.py",
        ]

    def test_main_json_mode_returns_valid_json_with_expected_keys(self, capsys):
        # Arrange
        argv = [
            "--files",
            "code/backend/tests/test_s3_service.py",
            "--relative-to-backend",
            "--json",
        ]

        # Act
        exit_code = main(argv)
        captured = capsys.readouterr()
        payload = json.loads(captured.out)

        # Assert
        assert exit_code == 0
        assert set(payload.keys()) == {"tests", "full_suite", "changed_files"}
        assert payload["tests"] == ["tests/test_s3_service.py"]
        assert payload["full_suite"] is False
        assert payload["changed_files"] == ["code/backend/tests/test_s3_service.py"]
