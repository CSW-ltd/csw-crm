"""MySQL'ga xos DDL cheklovlari (testlar SQLite'da — bu xatolar faqat prod'da chiqadi).

2026-12-21: 0070 migratsiyasi `TEXT ... DEFAULT '[]'` bilan prod'da yiqildi (MySQL 1101: BLOB / TEXT / JSON ustunda literal
sukut qiymat bo'lmaydi). Sukut qiymat bunday ustunlarda faqat modelda (Python `default=`) beriladi."""
import ast
from pathlib import Path

from sqlalchemy import JSON, LargeBinary, Text

from app.models import Base

VERSIONS = Path(__file__).resolve().parents[1] / "alembic" / "versions"
NO_DEFAULT = {"Text", "UnicodeText", "JSON", "LargeBinary", "LONGTEXT", "MEDIUMTEXT", "TINYTEXT", "BLOB", "LONGBLOB", "MEDIUMBLOB"}


def _type_name(node: ast.expr) -> str | None:
    if isinstance(node, ast.Call):
        node = node.func
    if isinstance(node, ast.Attribute):
        return node.attr
    if isinstance(node, ast.Name):
        return node.id
    return None


def test_migrations_no_server_default_on_text_columns():
    bad = []
    for f in sorted(VERSIONS.glob("*.py")):
        for node in ast.walk(ast.parse(f.read_text(), str(f))):
            if not (isinstance(node, ast.Call) and _type_name(node.func) == "Column"):
                continue
            types = [_type_name(a) for a in node.args[1:2]] + [_type_name(k.value) for k in node.keywords if k.arg == "type_"]
            if any(t in NO_DEFAULT for t in types) and any(k.arg == "server_default" for k in node.keywords):
                bad.append(f"{f.name}:{node.lineno}")
    assert not bad, f"MySQL: TEXT / BLOB / JSON ustunda server_default bo'lmaydi (1101): {bad}"


def test_models_no_server_default_on_text_columns():
    bad = [f"{t.name}.{c.name}" for t in Base.metadata.tables.values() for c in t.columns
           if isinstance(c.type, (Text, JSON, LargeBinary)) and c.server_default is not None]
    assert not bad, f"MySQL: TEXT / BLOB / JSON ustunda server_default bo'lmaydi (1101): {bad}"
