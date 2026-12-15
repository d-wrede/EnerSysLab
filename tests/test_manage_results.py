"""Explicit result cleanup respects retained evidence."""

import importlib.util
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "manage_results", Path(__file__).parents[1] / "scripts/manage_results.py"
)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def run_folder(root, name):
    run = root / name
    run.mkdir(parents=True)
    (run / "manifest.json").write_text("{}")
    (run / "trace.csv").write_text("accepted samples")
    return run


def test_preview_preserves_files_and_apply_removes_only_selected_run(tmp_path):
    run = run_folder(tmp_path, "scratch")
    reference = run_folder(tmp_path, "reference")
    args = ["--root", str(tmp_path), "--prune", "scratch"]
    MODULE.main(args)
    assert (run / "trace.csv").exists()
    MODULE.main([*args, "--apply"])
    assert not run.exists()
    assert (reference / "trace.csv").exists()


@pytest.mark.parametrize(
    "marker", [".keep", "scratch/.keep", "scratch/nested/.keep"]
)
def test_protected_ancestors_and_descendants_block_deletion(tmp_path, marker):
    run = run_folder(tmp_path, "scratch")
    path = tmp_path / marker
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    with pytest.raises(SystemExit):
        MODULE.main(["--root", str(tmp_path), "--prune", "scratch", "--apply"])
    assert run.exists()


def test_invalid_selection_does_not_partially_delete(tmp_path):
    run = run_folder(tmp_path, "scratch")
    for selection in ("../outside", ".", "unknown"):
        with pytest.raises(SystemExit):
            MODULE.main(
                [
                    "--root",
                    str(tmp_path),
                    "--prune",
                    "scratch",
                    selection,
                    "--apply",
                ]
            )
        assert run.exists()


def test_symlink_alias_is_not_a_cleanup_target(tmp_path):
    run = run_folder(tmp_path, "reference")
    (tmp_path / "alias").symlink_to(run, target_is_directory=True)
    with pytest.raises(SystemExit):
        MODULE.main(["--root", str(tmp_path), "--prune", "alias", "--apply"])
    assert (run / "trace.csv").exists()


def test_keep_persists_and_inventory_ignores_symlink_data(
    tmp_path,
):
    run = run_folder(tmp_path, "reference")
    (run / "alias.csv").symlink_to(run / "trace.csv")
    before = MODULE.size_bytes(tmp_path)
    MODULE.main(["--root", str(tmp_path), "--keep", "reference"])
    assert (run / ".keep").exists()
    assert MODULE.size_bytes(tmp_path) == before
    with pytest.raises(SystemExit):
        MODULE.main(["--root", str(tmp_path), "--prune", "reference"])
