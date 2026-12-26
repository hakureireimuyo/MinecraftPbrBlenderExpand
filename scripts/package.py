"""Validate and package the `mc_pbr_manager` Blender add-on into a clean installable ZIP.

Usage:
    python scripts/package.py
    python scripts/package.py --output dist/mc_pbr_manager.zip
"""
from __future__ import annotations

import argparse
import ast
from pathlib import Path
import sys
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_DIR = REPO_ROOT / "mc_pbr_manager"
DEFAULT_OUTPUT = REPO_ROOT / "dist" / "mc_pbr_manager.zip"
FIXED_TIMESTAMP = (2026, 1, 1, 0, 0, 0)


def iter_package_sources() -> list[Path]:
    if not (PACKAGE_DIR / "__init__.py").is_file():
        raise FileNotFoundError(f"Missing add-on entry point: {PACKAGE_DIR / '__init__.py'}")
    sources = sorted(
        path
        for path in PACKAGE_DIR.rglob("*.py")
        if "__pycache__" not in path.parts
    )
    if not sources:
        raise ValueError(f"No Python files found under {PACKAGE_DIR}")
    return sources


def _resolve_relative_module(source_file: Path, level: int, module: str | None) -> Path:
    anchor = source_file.parent
    for _ in range(level - 1):
        anchor = anchor.parent
    target = anchor / Path(*module.split(".")) if module else anchor
    if target.is_dir() and (target / "__init__.py").is_file():
        return target / "__init__.py"
    py_file = target.with_suffix(".py")
    if py_file.is_file():
        return py_file
    raise ImportError(
        f"{source_file.relative_to(REPO_ROOT)}: unresolved relative import "
        f"{'.' * level}{module or ''}"
    )


def _exported_names(py_file: Path, cache: dict[Path, set[str]]) -> set[str]:
    if py_file in cache:
        return cache[py_file]
    tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
    names: set[str] = set()
    if py_file.name == "__init__.py":
        for child in py_file.parent.iterdir():
            if child.is_file() and child.suffix == ".py" and child.name != "__init__.py":
                names.add(child.stem)
            elif child.is_dir() and (child / "__init__.py").is_file():
                names.add(child.name)
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    names.add(target.id)
                elif isinstance(target, ast.Tuple):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            names.add(elt.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name.split(".")[0])
        elif isinstance(node, ast.Try):
            for branch in (*node.body, *node.orelse):
                if isinstance(branch, ast.Import):
                    for alias in branch.names:
                        names.add(alias.asname or alias.name.split(".")[0])
    cache[py_file] = names
    return names


def verify_package_sources(sources: list[Path]) -> None:
    """Verify Python AST syntax, `bl_info`, and all intra-package relative imports."""
    exports_cache: dict[Path, set[str]] = {}
    init_tree = ast.parse(
        (PACKAGE_DIR / "__init__.py").read_text(encoding="utf-8"),
        filename=str(PACKAGE_DIR / "__init__.py"),
    )
    has_bl_info = any(
        isinstance(node, ast.Assign)
        and any(isinstance(t, ast.Name) and t.id == "bl_info" for t in node.targets)
        for node in init_tree.body
    )
    if not has_bl_info:
        raise ValueError("mc_pbr_manager/__init__.py must define bl_info")

    for src in sources:
        tree = ast.parse(src.read_text(encoding="utf-8"), filename=str(src))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.level > 0:
                target_file = _resolve_relative_module(src, node.level, node.module)
                if not target_file.is_relative_to(PACKAGE_DIR):
                    raise ImportError(
                        f"{src.relative_to(REPO_ROOT)}: relative import escapes package root"
                    )
                available = _exported_names(target_file, exports_cache)
                for alias in node.names:
                    if alias.name == "*":
                        continue
                    if alias.name in available:
                        continue
                    if target_file.name == "__init__.py":
                        sub_mod = target_file.parent / f"{alias.name}.py"
                        sub_pkg = target_file.parent / alias.name / "__init__.py"
                        if sub_mod.is_file() or sub_pkg.is_file():
                            continue
                    raise ImportError(
                        f"{src.relative_to(REPO_ROOT)}:{node.lineno}: symbol `{alias.name}` "
                        f"not found in {target_file.relative_to(REPO_ROOT)}"
                    )


def build_zip(output_path: Path) -> Path:
    sources = iter_package_sources()
    verify_package_sources(sources)

    resolved_out = output_path.resolve()
    resolved_out.parent.mkdir(parents=True, exist_ok=True)

    with ZipFile(resolved_out, "w", compression=ZIP_DEFLATED) as archive:
        for src in sources:
            arcname = src.relative_to(REPO_ROOT).as_posix()
            info = ZipInfo(filename=arcname, date_time=FIXED_TIMESTAMP)
            info.compress_type = ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            data = src.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
            archive.writestr(info, data)
    return resolved_out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help="Destination path for the installable Blender add-on ZIP (default: dist/mc_pbr_manager.zip)",
    )
    parser.add_argument(
        "--check-only",
        action="store_true",
        help="Only validate AST syntax and package relative imports without writing a ZIP file",
    )
    args = parser.parse_args(argv)
    try:
        sources = iter_package_sources()
        verify_package_sources(sources)
        if args.check_only:
            print(f"Verified {len(sources)} modules under mc_pbr_manager/.")
            return 0
        built = build_zip(args.output)
        print(f"Packaged {len(sources)} modules -> {built}")
        return 0
    except Exception as exc:
        print(f"Packaging failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
