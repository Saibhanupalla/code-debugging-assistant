from __future__ import annotations

import ast
import hashlib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class SourceChunk:
    id: str
    file_path: str
    symbol: str
    symbol_kind: str
    start_line: int
    end_line: int
    text: str
    is_test: bool
    imports: tuple[str, ...] = ()
    referenced_names: tuple[str, ...] = ()
    content_hash: str = ""
    metadata: dict[str, str] = field(default_factory=dict)


class _SymbolCollector(ast.NodeVisitor):
    def __init__(self, source: str, relative_path: str):
        self.source = source
        self.lines = source.splitlines()
        self.relative_path = relative_path
        self.stack: list[str] = []
        self.nodes: list[tuple[ast.AST, str, str]] = []

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        qualified = ".".join([*self.stack, node.name])
        self.nodes.append((node, qualified, "class"))
        self.stack.append(node.name)
        for child in node.body:
            self.visit(child)
        self.stack.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        qualified = ".".join([*self.stack, node.name])
        kind = "method" if self.stack else "function"
        self.nodes.append((node, qualified, kind))
        self.stack.append(node.name)
        for child in node.body:
            self.visit(child)
        self.stack.pop()

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        qualified = ".".join([*self.stack, node.name])
        kind = "method" if self.stack else "function"
        self.nodes.append((node, qualified, kind))
        self.stack.append(node.name)
        for child in node.body:
            self.visit(child)
        self.stack.pop()


def _node_names(node: ast.AST) -> tuple[str, ...]:
    names = {
        child.id
        for child in ast.walk(node)
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load)
    }
    names.update(
        child.attr for child in ast.walk(node) if isinstance(child, ast.Attribute)
    )
    return tuple(sorted(names))


def _module_imports(tree: ast.Module) -> tuple[str, ...]:
    imports: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imports.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            imports.update(f"{module}.{alias.name}".strip(".") for alias in node.names)
    return tuple(sorted(imports))


class PythonASTChunker:
    def chunk_file(
        self, file_path: str | Path, repo_root: str | Path
    ) -> list[SourceChunk]:
        path = Path(file_path).resolve()
        root = Path(repo_root).resolve()
        relative_path = path.relative_to(root).as_posix()
        source = path.read_text(encoding="utf-8", errors="ignore")
        if not source.strip():
            return []

        try:
            tree = ast.parse(source, filename=relative_path)
        except SyntaxError:
            return [self._fallback_chunk(relative_path, source)]

        imports = _module_imports(tree)
        collector = _SymbolCollector(source, relative_path)
        collector.visit(tree)
        chunks = [
            self._chunk_node(
                node,
                relative_path=relative_path,
                source=source,
                symbol=symbol,
                symbol_kind=kind,
                imports=imports,
            )
            for node, symbol, kind in collector.nodes
        ]

        module_nodes = [
            node
            for node in tree.body
            if not isinstance(
                node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
            )
        ]
        if module_nodes:
            start = min(getattr(node, "lineno", 1) for node in module_nodes)
            end = max(getattr(node, "end_lineno", start) for node in module_nodes)
            text = "\n".join(source.splitlines()[start - 1 : end])
            chunks.insert(
                0,
                self._make_chunk(
                    relative_path,
                    "<module>",
                    "module",
                    start,
                    end,
                    text,
                    imports,
                    _node_names(tree),
                ),
            )
        elif not chunks:
            chunks.append(self._fallback_chunk(relative_path, source))
        return chunks

    def _chunk_node(
        self,
        node: ast.AST,
        *,
        relative_path: str,
        source: str,
        symbol: str,
        symbol_kind: str,
        imports: tuple[str, ...],
    ) -> SourceChunk:
        start = getattr(node, "lineno", 1)
        end = getattr(node, "end_lineno", start)
        text = "\n".join(source.splitlines()[start - 1 : end])
        return self._make_chunk(
            relative_path,
            symbol,
            symbol_kind,
            start,
            end,
            text,
            imports,
            _node_names(node),
        )

    def _fallback_chunk(self, relative_path: str, source: str) -> SourceChunk:
        lines = source.splitlines()
        return self._make_chunk(
            relative_path,
            "<module>",
            "module",
            1,
            len(lines),
            source,
            (),
            (),
        )

    def _make_chunk(
        self,
        relative_path: str,
        symbol: str,
        symbol_kind: str,
        start: int,
        end: int,
        text: str,
        imports: tuple[str, ...],
        referenced_names: tuple[str, ...],
    ) -> SourceChunk:
        content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
        identity = f"{relative_path}\0{symbol}\0{start}\0{end}\0{content_hash}".encode()
        chunk_id = hashlib.sha256(identity).hexdigest()
        normalized = relative_path.replace("\\", "/").lower()
        is_test = "/tests/" in f"/{normalized}" or Path(normalized).name.startswith(
            "test_"
        )
        return SourceChunk(
            id=f"{relative_path}::{symbol}::{chunk_id}",
            file_path=relative_path,
            symbol=symbol,
            symbol_kind=symbol_kind,
            start_line=start,
            end_line=end,
            text=text,
            is_test=is_test,
            imports=imports,
            referenced_names=referenced_names,
            content_hash=content_hash,
        )
