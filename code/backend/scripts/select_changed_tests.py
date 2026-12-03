#!/usr/bin/env python3
"""
Change-Scoped Backend Test Selector.

Determines which pytest files in ``code/backend/tests/`` are affected by a set
of changed files using Python AST reverse-import traversal, domain-specific
triggers (memory system, catalog data, schema/core overrides), and safe
full-suite fallbacks for shared dependencies, migrations, or git/parse errors.
"""

from __future__ import annotations

import argparse
import ast
import json
import subprocess
import sys
from collections import defaultdict, deque
from pathlib import Path, PurePosixPath
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

BACKEND_DIR = "code/backend"
TESTS_DIR = "code/backend/tests"
MEMORY_INTEGRITY_TEST = "code/backend/tests/test_memory_integrity.py"
SEED_DB_TEST = "code/backend/tests/test_seed_db.py"
INGESTION_TEST = "code/backend/tests/test_ingestion.py"
MAIN_TEST = "code/backend/tests/test_main.py"

HUB_MODULES: frozenset[str] = frozenset({"code/backend/src/main.py"})

ALWAYS_INCLUDE_TESTS: Dict[str, Tuple[str, ...]] = {
    "code/backend/src/repositories/object_repository.py": (MAIN_TEST,),
    "code/backend/src/services/object_service.py": (MAIN_TEST,),
    "code/backend/src/schema.sql": (MAIN_TEST, SEED_DB_TEST),
}

FULL_SUITE_EXACT_TRIGGERS: frozenset[str] = frozenset(
    {
        "code/backend/requirements.txt",
        "code/backend/alembic.ini",
        "code/backend/tests/conftest.py",
        "code/backend/scripts/select_changed_tests.py",
        ".github/workflows/backend-ci.yml",
        ".github/workflows/deploy-production.yml",
    }
)

FULL_SUITE_PREFIX_TRIGGERS: Tuple[str, ...] = ("code/backend/alembic/",)

MEMORY_EXACT_TRIGGERS: frozenset[str] = frozenset(
    {
        "MEMORY.md",
        ".agents/scripts/memory_manager.py",
    }
)

MEMORY_PREFIX_TRIGGERS: Tuple[str, ...] = (
    ".agents/memory/",
    ".agents/rules/",
)

DATA_TRIGGER_PREFIX = "code/backend/data/"
ZERO_SHA = "0" * 40
SKIP_SCAN_DIRS: frozenset[str] = frozenset({"venv", ".venv", "__pycache__", "alembic"})


def validate_git_ref(ref: str) -> str:
    """Validate a git ref to prevent empty, whitespace, null-byte, or flag injection."""
    if not isinstance(ref, str) or not ref:
        raise ValueError("Git ref must be a non-empty string.")
    if "\x00" in ref:
        raise ValueError("Null byte detected in git ref.")
    if any(ch.isspace() for ch in ref):
        raise ValueError(f"Whitespace is not allowed in git ref: {ref!r}")
    if ref.startswith("-"):
        raise ValueError(f"Git ref must not start with '-': {ref!r}")
    return ref


def normalize_repo_path(raw_path: str) -> str:
    """Normalize a repository-relative path to POSIX format without leading './'."""
    posix = raw_path.replace("\\", "/").strip()
    while posix.startswith("./"):
        posix = posix[2:]
    return posix.lstrip("/")


def _run_git(repo_root: Path, args: Sequence[str]) -> subprocess.CompletedProcess[str]:
    """Run git safely with shell=False inside repo_root."""
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        capture_output=True,
        text=True,
        check=False,
        shell=False,
    )


def get_changed_files_from_git(
    repo_root: Path,
    base: Optional[str],
    head: str = "HEAD",
) -> Tuple[List[str], bool]:
    """
    Discover changed repository-relative POSIX paths from git.

    Returns ``(changed_paths, fallback_to_full_suite)``.
    """
    valid_head = validate_git_ref(head)

    if base is not None:
        valid_base = validate_git_ref(base)
        if valid_base == ZERO_SHA:
            print(
                f"Warning: base ref is all-zeros ({ZERO_SHA}); falling back to full suite.",
                file=sys.stderr,
            )
            return [], True

        verify = _run_git(repo_root, ["cat-file", "-e", f"{valid_base}^{{commit}}"])
        if verify.returncode != 0:
            print(
                f"Warning: base ref {valid_base!r} not found in git history; falling back to full suite.",
                file=sys.stderr,
            )
            return [], True

        diff = _run_git(repo_root, ["diff", "--name-only", valid_base, valid_head])
        if diff.returncode != 0:
            print(
                f"Warning: git diff failed ({diff.stderr.strip()}); falling back to full suite.",
                file=sys.stderr,
            )
            return [], True

        paths = sorted(
            {normalize_repo_path(line) for line in diff.stdout.splitlines() if line.strip()}
        )
        return paths, False

    # Working-tree mode: staged + unstaged vs HEAD, plus untracked non-ignored files
    diff = _run_git(repo_root, ["diff", "--name-only", valid_head])
    if diff.returncode != 0:
        print(
            f"Warning: git diff {valid_head} failed ({diff.stderr.strip()}); falling back to full suite.",
            file=sys.stderr,
        )
        return [], True

    untracked = _run_git(repo_root, ["ls-files", "--others", "--exclude-standard"])
    if untracked.returncode != 0:
        print(
            f"Warning: git ls-files failed ({untracked.stderr.strip()}); falling back to full suite.",
            file=sys.stderr,
        )
        return [], True

    combined = set()
    for line in diff.stdout.splitlines():
        if line.strip():
            combined.add(normalize_repo_path(line))
    for line in untracked.stdout.splitlines():
        if line.strip():
            combined.add(normalize_repo_path(line))

    return sorted(combined), False


def discover_all_tests(repo_root: Path) -> List[str]:
    """Return sorted repo-relative POSIX paths for all backend test_*.py files."""
    tests_dir = repo_root / TESTS_DIR
    if not tests_dir.is_dir():
        return []
    return sorted(
        p.relative_to(repo_root).as_posix()
        for p in tests_dir.rglob("test_*.py")
        if p.is_file() and "__pycache__" not in p.parts
    )


def _iter_backend_python_files(repo_root: Path) -> List[Path]:
    """List Python source/test files under code/backend, skipping venv/alembic/caches."""
    backend_root = repo_root / BACKEND_DIR
    if not backend_root.is_dir():
        return []

    py_files: List[Path] = []
    for path in sorted(backend_root.rglob("*.py")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(backend_root).parts
        if any(part in SKIP_SCAN_DIRS for part in rel_parts):
            continue
        py_files.append(path)
    return py_files


def _register_module_names(
    py_files: Iterable[Path], repo_root: Path
) -> Tuple[Dict[str, str], Dict[str, Tuple[str, ...]]]:
    """
    Build mappings:
    - ``module_to_file``: dotted module name (from backend/ or backend/src/) -> repo POSIX path
    - ``file_to_pkg_parts``: repo POSIX path -> package tuple relative to code/backend/
    """
    backend_root = (repo_root / BACKEND_DIR).resolve()
    src_root = (backend_root / "src").resolve()

    module_to_file: Dict[str, str] = {}
    file_to_pkg_parts: Dict[str, Tuple[str, ...]] = {}

    for path in py_files:
        resolved = path.resolve()
        rel_repo = resolved.relative_to(repo_root.resolve()).as_posix()

        # Register relative to code/backend/
        rel_backend = resolved.relative_to(backend_root)
        parts = list(rel_backend.parts)
        if parts[-1] == "__init__.py":
            mod_parts = parts[:-1]
            pkg_parts = tuple(parts[:-1])
        else:
            mod_parts = parts[:-1] + [PurePosixPath(parts[-1]).stem]
            pkg_parts = tuple(parts[:-1])

        if mod_parts:
            module_to_file[".".join(mod_parts)] = rel_repo
        file_to_pkg_parts[rel_repo] = pkg_parts

        # Register relative to code/backend/src/ (because PYTHONPATH includes src/)
        try:
            rel_src = resolved.relative_to(src_root)
        except ValueError:
            continue
        src_parts = list(rel_src.parts)
        if src_parts[-1] == "__init__.py":
            src_mod_parts = src_parts[:-1]
        else:
            src_mod_parts = src_parts[:-1] + [PurePosixPath(src_parts[-1]).stem]
        if src_mod_parts:
            module_to_file.setdefault(".".join(src_mod_parts), rel_repo)

    return module_to_file, file_to_pkg_parts


def _resolve_import_targets(
    tree: ast.AST,
    pkg_parts: Tuple[str, ...],
    module_to_file: Dict[str, str],
) -> Set[str]:
    """Resolve all imported local backend module file paths referenced by an AST."""
    targets: Set[str] = set()

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                _add_matching_module_or_parents(alias.name, module_to_file, targets)

        elif isinstance(node, ast.ImportFrom):
            base_mod = node.module or ""
            if node.level > 0:
                up = node.level - 1
                if up > len(pkg_parts):
                    continue
                anchor_parts = pkg_parts[: len(pkg_parts) - up]
                if base_mod:
                    resolved_base = ".".join((*anchor_parts, base_mod))
                else:
                    resolved_base = ".".join(anchor_parts)
            else:
                resolved_base = base_mod

            if resolved_base:
                _add_matching_module_or_parents(resolved_base, module_to_file, targets)

            for alias in node.names:
                if alias.name == "*":
                    continue
                candidate = f"{resolved_base}.{alias.name}" if resolved_base else alias.name
                if candidate in module_to_file:
                    targets.add(module_to_file[candidate])

    return targets


def _add_matching_module_or_parents(
    dotted_name: str, module_to_file: Dict[str, str], targets: Set[str]
) -> None:
    """Resolve a dotted import path or its nearest enclosing package in module_to_file."""
    parts = dotted_name.split(".")
    for idx in range(len(parts), 0, -1):
        prefix = ".".join(parts[:idx])
        if prefix in module_to_file:
            targets.add(module_to_file[prefix])
            return


def build_reverse_import_graph(repo_root: Path) -> Tuple[Dict[str, Set[str]], bool]:
    """
    Build a reverse import adjacency map ``{imported_file: {importing_files}}``.

    Returns ``(reverse_graph, fallback_to_full_suite)``. Falls back to full suite
    on any Python ``SyntaxError`` or unexpected read failure.
    """
    resolved_root = repo_root.resolve()
    py_files = _iter_backend_python_files(resolved_root)
    module_to_file, file_to_pkg_parts = _register_module_names(py_files, resolved_root)
    reverse_graph: Dict[str, Set[str]] = defaultdict(set)

    for path in py_files:
        rel_importer = path.resolve().relative_to(resolved_root).as_posix()
        try:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source, filename=rel_importer)
        except (SyntaxError, OSError) as exc:
            print(
                f"Warning: failed to parse {rel_importer} ({exc}); falling back to full suite.",
                file=sys.stderr,
            )
            return {}, True

        targets = _resolve_import_targets(
            tree=tree,
            pkg_parts=file_to_pkg_parts.get(rel_importer, ()),
            module_to_file=module_to_file,
        )
        for target in targets:
            if target != rel_importer:
                reverse_graph[target].add(rel_importer)

    return reverse_graph, False


def _is_full_suite_trigger(path: str) -> bool:
    if path in FULL_SUITE_EXACT_TRIGGERS:
        return True
    return any(path.startswith(prefix) for prefix in FULL_SUITE_PREFIX_TRIGGERS)


def _is_memory_trigger(path: str) -> bool:
    if path in MEMORY_EXACT_TRIGGERS:
        return True
    return any(path.startswith(prefix) for prefix in MEMORY_PREFIX_TRIGGERS)


def _is_test_file(path: str) -> bool:
    if not path.startswith(f"{TESTS_DIR}/"):
        return False
    name = PurePosixPath(path).name
    return name.startswith("test_") and name.endswith(".py")


def _bfs_affected_tests(
    start_path: str,
    reverse_graph: Dict[str, Set[str]],
    all_tests_set: Set[str],
) -> Tuple[Set[str], bool]:
    """
    Traverse reverse imports from ``start_path`` to collect affected test files.

    Stops traversal at ``HUB_MODULES`` unless ``start_path`` itself is a hub
    module, preventing unrelated tests that import ``src.main.app`` from running
    when a leaf service changes.
    """
    reached_tests: Set[str] = set()
    visited: Set[str] = {start_path}
    queue: deque[str] = deque([start_path])
    hit_hub = False

    while queue:
        current = queue.popleft()
        for importer in reverse_graph.get(current, ()):
            if _is_test_file(importer) and importer in all_tests_set:
                reached_tests.add(importer)
                continue

            if importer in HUB_MODULES:
                hit_hub = True
                continue

            if importer not in visited:
                visited.add(importer)
                queue.append(importer)

    return reached_tests, hit_hub


def select_affected_tests(
    repo_root: Path,
    changed_files: Sequence[str],
    fallback_to_full_suite: bool = False,
) -> Tuple[List[str], bool]:
    """
    Select affected backend test files for ``changed_files``.

    Returns ``(sorted_selected_tests, full_suite)``.
    """
    resolved_root = repo_root.resolve()
    all_tests = discover_all_tests(resolved_root)
    all_tests_set = set(all_tests)
    normalized_changed = [normalize_repo_path(p) for p in changed_files if p.strip()]

    if fallback_to_full_suite or any(_is_full_suite_trigger(p) for p in normalized_changed):
        return all_tests, True

    if not normalized_changed:
        return [], False

    # Only build the AST import graph if at least one backend .py file (outside tests) changed.
    needs_import_graph = any(
        p.startswith(f"{BACKEND_DIR}/") and p.endswith(".py") and not _is_test_file(p)
        for p in normalized_changed
    )
    reverse_graph: Dict[str, Set[str]] = {}
    if needs_import_graph:
        reverse_graph, parse_fallback = build_reverse_import_graph(resolved_root)
        if parse_fallback:
            return all_tests, True

    selected: Set[str] = set()

    for path in normalized_changed:
        if _is_memory_trigger(path):
            selected.add(MEMORY_INTEGRITY_TEST)

        if path.startswith(DATA_TRIGGER_PREFIX):
            selected.add(SEED_DB_TEST)
            if path.endswith((".json", ".sql")):
                selected.add(INGESTION_TEST)

        if path in ALWAYS_INCLUDE_TESTS:
            selected.update(ALWAYS_INCLUDE_TESTS[path])

        if _is_test_file(path):
            if path in all_tests_set:
                selected.add(path)
            continue

        if path.startswith(f"{BACKEND_DIR}/") and path.endswith(".py"):
            reached_tests, hit_hub = _bfs_affected_tests(
                start_path=path,
                reverse_graph=reverse_graph,
                all_tests_set=all_tests_set,
            )
            selected.update(reached_tests)
            if not reached_tests and hit_hub:
                selected.add(MAIN_TEST)

    final_tests = sorted(t for t in selected if t in all_tests_set)
    return final_tests, False


def _format_output_paths(tests: Sequence[str], relative_to_backend: bool) -> List[str]:
    if not relative_to_backend:
        return list(tests)
    prefix = f"{BACKEND_DIR}/"
    return [t[len(prefix) :] if t.startswith(prefix) else t for t in tests]


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Select backend pytest files affected by changed files."
    )
    parser.add_argument(
        "--base",
        default=None,
        help="Base git ref/SHA. If omitted, diffs working tree + untracked files against --head.",
    )
    parser.add_argument(
        "--head",
        default="HEAD",
        help="Head git ref/SHA (default: HEAD).",
    )
    parser.add_argument(
        "--files",
        nargs="*",
        default=None,
        help="Explicit changed repo-relative file paths (bypasses git).",
    )
    parser.add_argument(
        "--repo-root",
        type=Path,
        default=Path(__file__).resolve().parents[3],
        help="Repository root directory.",
    )
    parser.add_argument(
        "--relative-to-backend",
        action="store_true",
        help="Output test paths relative to code/backend/ (e.g. tests/test_main.py).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Emit JSON output with tests, full_suite flag, and changed_files.",
    )
    args = parser.parse_args(argv)

    repo_root = args.repo_root.resolve()
    try:
        if args.files is not None:
            changed_files = [normalize_repo_path(f) for f in args.files if f.strip()]
            fallback = False
        else:
            changed_files, fallback = get_changed_files_from_git(
                repo_root=repo_root,
                base=args.base,
                head=args.head,
            )
    except ValueError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    selected, full_suite = select_affected_tests(
        repo_root=repo_root,
        changed_files=changed_files,
        fallback_to_full_suite=fallback,
    )
    formatted_tests = _format_output_paths(selected, args.relative_to_backend)

    if args.json:
        print(
            json.dumps(
                {
                    "tests": formatted_tests,
                    "full_suite": full_suite,
                    "changed_files": changed_files,
                },
                indent=2,
            )
        )
    else:
        for test_path in formatted_tests:
            print(test_path)

    return 0


if __name__ == "__main__":
    sys.exit(main())
