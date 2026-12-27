"""Find what nobody uses: parts of the code, pages and other files.

Old code with old tests looks alive to ordinary tools. This follows single functions,
because a new module can keep a whole old one alive by borrowing one function from it.
"""

import ast
import re
from collections.abc import Iterable
from pathlib import Path
from urllib.parse import unquote, urlsplit

from vulture import Vulture

# Pydantic calls the first two, and Python's HTML reader the methods.
CALLED_BY_LIBRARIES = ["@model_validator", "@field_validator"]
CALLBACKS = ["handle_*"]
KINDS = {"class", "function", "import", "method", "property", "unreachable_code"}
# The part of a module that runs when it is imported.
ON_IMPORT = ""


class Module:
    """What one file defines at its top, and what it imports."""

    def __init__(self, name: str, path: Path) -> None:
        tree = ast.parse(path.read_text(encoding="utf8"))
        package = name if path.name == "__init__.py" else name.rpartition(".")[0]
        # The full name behind each imported one.
        self.imported: dict[str, str] = {}
        self.parts: dict[str, list[ast.stmt]] = {ON_IMPORT: []}
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    full = alias.name if alias.asname else alias.name.split(".")[0]
                    self.imported[alias.asname or full] = full
            elif isinstance(node, ast.ImportFrom):
                base = _base(node, package)
                for alias in node.names:
                    self.imported[alias.asname or alias.name] = f"{base}.{alias.name}"
        for node in tree.body:
            for own in _defines(node):
                self.parts.setdefault(own, []).append(node)


def _base(node: ast.ImportFrom, package: str) -> str:
    """The full name of the module that `from … import` names."""
    if not node.level:
        return node.module or ""
    above = package.split(".")
    kept = above[: len(above) - node.level + 1]
    return ".".join([*kept, *([node.module] if node.module else [])])


def _defines(node: ast.stmt) -> list[str]:
    """The names that a statement at the top of a module gives."""
    match node:
        case ast.Import() | ast.ImportFrom() | ast.Expr(value=ast.Constant()):
            return []
        case ast.FunctionDef(name=name) | ast.ClassDef(name=name):
            return [name]
        case ast.TypeAlias(name=target) | ast.AnnAssign(target=target):
            places = [target]
        case ast.AugAssign(target=target):
            places = [target]
        case ast.Assign(targets=places):
            pass
        case _:
            return [ON_IMPORT]
    return [n.id for p in places for n in ast.walk(p) if isinstance(n, ast.Name)]


def _written(node: ast.AST) -> str | None:
    """`a.b.c` as it stands in the code, or None for anything else."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *parts[::-1]]) if isinstance(node, ast.Name) else None


def modules(source: Path) -> dict[str, Path]:
    """Every module below a source folder, by its full name."""
    found = {}
    for path in source.rglob("*.py"):
        parts = path.relative_to(source).with_suffix("").parts
        found[".".join(parts[:-1] if parts[-1] == "__init__" else parts)] = path
    return found


def used(folder: Path, source: Path) -> dict[str, set[str]]:
    """The parts of a package that the scripts in another folder name, by module."""
    every, package = modules(source), min(modules(source))
    found: dict[str, set[str]] = {}
    for path in folder.glob("*.py"):
        script = Module(path.stem, path)
        nodes = ast.walk(ast.parse(path.read_text(encoding="utf8")))
        for written in filter(None, map(_written, nodes)):
            first, _, rest = written.partition(".")
            full = script.imported.get(first, "")
            if full.partition(".")[0] != package:
                continue
            words = ".".join(filter(None, [full, rest])).split(".")
            cut = max(
                n for n in range(1, len(words) + 1) if ".".join(words[:n]) in every
            )
            names = found.setdefault(".".join(words[:cut]), set())
            names |= set(words[cut : cut + 1])
    return {module: names for module, names in found.items() if names}


def lost_parts(
    source: Path, commands: Iterable[str], single: Iterable[str]
) -> set[str]:
    """Functions, classes and constants that no start leads to.

    A command starts what it runs, and `single` names parts one by one.
    """
    every = {name: Module(name, path) for name, path in modules(source).items()}

    def place(full: str) -> tuple[str, str] | None:
        """The module of a full name, and the part of it that is meant."""
        words = full.split(".")
        for cut in range(len(words), 0, -1):
            module = every.get(".".join(words[:cut]))
            if module is None:
                continue
            part = words[cut] if cut < len(words) else ON_IMPORT
            # A module can pass on what it only imports itself.
            if part not in module.parts and part in module.imported:
                return place(module.imported[part])
            return ".".join(words[:cut]), part
        return None

    todo = [(m, ON_IMPORT) for m in commands]
    todo += [found for name in single if (found := place(name))]
    seen: set[tuple[str, str]] = set()
    while todo:
        name, part = todo.pop()
        if (name, part) in seen:
            continue
        seen.add((name, part))
        # Using a part runs its module, and that runs the packages around it.
        if around := name if part else name.rpartition(".")[0]:
            todo.append((around, ON_IMPORT))
        module = every[name]
        nodes = [n for top in module.parts.get(part, []) for n in ast.walk(top)]
        for written in filter(None, map(_written, nodes)):
            first, _, rest = written.partition(".")
            if first in module.parts:
                todo.append((name, first))
            elif first in module.imported:
                full = ".".join(filter(None, [module.imported[first], rest]))
                if found := place(full):
                    todo.append(found)
    return {
        f"{name}.{part}".rstrip(".")
        for name, module in every.items()
        for part, nodes in module.parts.items()
        if nodes and (name, part) not in seen
    }


def uncalled(*places: Path) -> dict[str, str]:
    """Functions, classes, methods and imports whose name appears nowhere else."""
    finder = Vulture(ignore_names=CALLBACKS, ignore_decorators=CALLED_BY_LIBRARIES)
    finder.scavenge([str(place) for place in places])
    return {
        item.name: f"{item.filename}:{item.first_lineno}"
        for item in finder.get_unused_code(min_confidence=60)
        if item.typ in KINDS
    }


def lost_pages(root: Path) -> set[str]:
    """Pages that cannot be reached from the front page, link by link."""
    pages = {p.resolve() for p in [*root.glob("*.md"), *root.glob("docs/**/*.md")]}
    seen: set[Path] = set()
    todo = [(root / "README.md").resolve()]
    while todo:
        page = todo.pop()
        if page in seen or page not in pages:
            continue
        seen.add(page)
        for link in re.findall(r"\]\(([^)\s]+)\)", page.read_text(encoding="utf8")):
            url = urlsplit(link)
            if not url.scheme and url.path:
                todo.append((page.parent / unquote(url.path)).resolve())
    return {str(page.relative_to(root.resolve())) for page in pages - seen}


def lost_files(files: dict[str, str]) -> set[str]:
    """Scripts, settings and data that nothing names. `files` holds each text by its
    path. A guide can name a script. Only code or a workflow can name the rest."""
    lost = set()
    for name in files:
        folder = name.partition("/")[0]
        if folder in (name, "src", "tests", "docs", ".github"):
            continue
        stem = Path(name).stem
        # One script can import another by its bare name.
        named = re.compile(
            rf"{re.escape(Path(name).name)}|(?m:^\s*(?:from|import) {re.escape(stem)}\b)"
        )
        users = (
            text
            for user, text in files.items()
            if user != name
            and not user.startswith("tests/")
            and (folder == "scripts" or not user.endswith(".md"))
        )
        if not any(named.search(text) for text in users):
            lost.add(name)
    return lost
