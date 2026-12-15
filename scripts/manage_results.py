"""Inspect local result storage; prune explicitly selected, unprotected runs.

Run without arguments for an inventory. Deletion always requires both --prune
and --apply. A .keep file in a run or an ancestor protects its entire subtree.
"""

import argparse
import shutil
from pathlib import Path

GIB = 1024**3


def files_below(root):
    """Walk ordinary files without following directory or file symlinks."""
    for parent, directories, files in root.walk(follow_symlinks=False):
        directories[:] = [
            d for d in directories if not (parent / d).is_symlink()
        ]
        for name in files:
            path = parent / name
            if not path.is_symlink():
                yield path


def size_bytes(root):
    return sum(path.stat().st_size for path in files_below(root))


def protected(root, path):
    return any(
        (parent / ".keep").exists()
        for parent in (path, *path.parents)
        if parent == root or root in parent.parents
    )


def select_run(root, name):
    path = root / name
    # Check every path segment before resolving, including aliases into root.
    if path.is_absolute() and not path.is_relative_to(root):
        raise ValueError(f"Run must be inside {root}: {name}")
    if any(p.is_symlink() for p in (path, *path.parents)):
        raise ValueError(f"Symlink paths are not eligible: {name}")
    path = path.resolve()
    if path == root or not path.is_relative_to(root):
        raise ValueError(f"Select a run below the result root: {name}")
    manifest = path / "manifest.json"
    if not manifest.is_file() or manifest.is_symlink():
        raise ValueError(f"Run has no ordinary manifest.json: {name}")
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("results"))
    parser.add_argument("--budget-gib", type=float, default=5)
    parser.add_argument("--keep", nargs="+", default=[], metavar="RUN")
    parser.add_argument("--prune", nargs="+", default=[], metavar="RUN")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.budget_gib <= 0 or not args.budget_gib < float("inf"):
        parser.error("--budget-gib must be finite and positive")
    if args.root.is_symlink():
        parser.error("Result root must not be a symlink")
    root = args.root.resolve()
    if not root.is_dir():
        parser.error(f"Result root does not exist: {root}")
    if args.apply and not args.prune:
        parser.error("--apply requires explicit --prune runs")
    try:
        keep = [select_run(root, name) for name in args.keep]
        prune = [select_run(root, name) for name in args.prune]
        for run in prune:
            if protected(root, run) or any(
                p.name == ".keep" for p in files_below(run)
            ):
                raise ValueError(f"Protected run: {run.relative_to(root)}")
            if any(
                k == run or k.is_relative_to(run) or run.is_relative_to(k)
                for k in keep
            ):
                raise ValueError("Cannot keep and prune the same subtree")
        if any(a != b and a in b.parents for a in prune for b in prune):
            raise ValueError("Prune selections must not overlap")
    except ValueError as error:
        parser.error(str(error))

    for run in keep:
        (run / ".keep").touch()
    total = size_bytes(root)
    manifests = sorted(
        p for p in files_below(root) if p.name == "manifest.json"
    )
    for manifest in manifests:
        run = manifest.parent
        flag = "KEEP" if protected(root, run) else "local"
        print(
            f"{size_bytes(run) / GIB:8.3f} GiB  {flag:5}  "
            f"{run.relative_to(root)}"
        )
    print(f"Total (including unclassified files): {total / GIB:.3f} GiB")
    print(f"Budget: {args.budget_gib:g} GiB")
    if total > args.budget_gib * GIB:
        print("Budget exceeded; select disposable runs with --prune.")
    for run in dict.fromkeys(prune):
        action = "DELETE" if args.apply else "WOULD DELETE"
        print(
            f"{action}: {run.relative_to(root)} "
            f"({size_bytes(run) / GIB:.3f} GiB)"
        )
        if args.apply:
            shutil.rmtree(run)


if __name__ == "__main__":
    main()
