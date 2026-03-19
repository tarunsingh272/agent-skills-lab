from __future__ import annotations

import ast
import operator
from pathlib import Path

from langchain_core.tools import tool

OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_safe_eval(node.operand))
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_safe_eval(node.left), _safe_eval(node.right))
    raise ValueError("Unsupported calculator expression")


def list_documents_impl(document_root: Path) -> str:
    docs = sorted(path.name for path in document_root.glob("*") if path.is_file())
    return "\n".join(docs)


def read_document_impl(document_root: Path, path: str) -> str:
    candidate = (document_root / path).resolve()
    if document_root.resolve() not in candidate.parents and candidate != document_root.resolve():
        raise ValueError("Path must stay inside the document root")
    if not candidate.exists() or not candidate.is_file():
        raise FileNotFoundError(path)
    return candidate.read_text(encoding="utf-8")


def search_documents_impl(document_root: Path, query: str, top_k: int = 5) -> str:
    terms = {part.lower() for part in query.split() if part.strip()}
    scored: list[tuple[int, str]] = []
    for path in sorted(document_root.glob("*")):
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        haystack = f"{path.name}\n{text}".lower()
        score = sum(haystack.count(term) for term in terms)
        if score <= 0:
            continue
        snippet = ""
        for line in text.splitlines():
            if any(term in line.lower() for term in terms):
                snippet = line.strip()
                break
        scored.append((score, f"{path.name}: {snippet[:180]}"))

    scored.sort(key=lambda item: item[0], reverse=True)
    return "\n".join(result for _, result in scored[:top_k]) or "No matches found."


def calculator_impl(expression: str) -> str:
    parsed = ast.parse(expression, mode="eval")
    value = _safe_eval(parsed)
    return str(value)


def build_tools(document_root: Path):
    @tool
    def list_documents() -> str:
        """List all local benchmark documents."""
        return list_documents_impl(document_root)

    @tool
    def search_documents(query: str, top_k: int = 5) -> str:
        """Search local benchmark documents and return ranked hits with snippets."""
        return search_documents_impl(document_root, query=query, top_k=top_k)

    @tool
    def read_document(path: str) -> str:
        """Read a specific benchmark document by relative path."""
        return read_document_impl(document_root, path=path)

    @tool
    def calculator(expression: str) -> str:
        """Evaluate arithmetic for deltas, percentages, and normalized cost calculations."""
        return calculator_impl(expression)

    return [list_documents, search_documents, read_document, calculator]

