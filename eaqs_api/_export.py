"""Export only to an external configured folder; never accept a user filename."""
import hashlib
import json
import re
import time
from uuid import uuid4

import pyarrow as pa
import pyarrow.parquet as pq

from ._core import QueryError, external, number, public, redirected, root
from ._query import Query


def _identity(path):
    info = path.stat()
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(name=path.name, inode=info.st_ino, bytes=info.st_size, sha256=digest)


@public
def export(table, codes=None, start=None, end=None, fields=None, fmt="parquet", *, code_field=None):
    """Export a complete, primary-key ordered result. Return a basename, row count and size."""
    if fmt not in ("parquet", "csv"):
        raise QueryError("fmt 仅支持 parquet 或 csv")
    cap = number("EAQS_DB_EXPORT_MAX_ROWS", 5_000_000, 1, 100_000_000)
    query = Query(root(), table, codes, start, end, fields, code_field)
    target = external("EAQS_DB_EXPORT_DIR", create=False)
    frame, count = query.read(limit=cap)
    if count > cap:
        raise QueryError("导出超过行数上限，请按日期或代码分段导出")
    target.mkdir(parents=True, exist_ok=True)
    path = target / f"eaqs_export_{uuid4().hex}.{fmt}"
    with path.open("xb") as stream:
        if fmt == "parquet":
            pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), stream)
        else:
            frame.to_csv(stream, index=False, encoding="utf-8-sig", lineterminator="\n")
    identity = _identity(path)
    with path.with_suffix(path.suffix + ".receipt").open("x", encoding="utf-8") as proof:
        json.dump(identity, proof)
    result = dict(filename=path.name, rows=count, bytes=identity["bytes"])
    if query.notice:
        result["notice"] = query.notice  # 换源期间导出的数据里接缝日起是备用源，每行带 _src
    return result


@public
def cleanup_exports():
    """Remove only expired outputs whose name, file identity and digest still match."""
    folder = external("EAQS_DB_EXPORT_DIR", create=False)
    cutoff = time.time() - 7 * 86400
    deleted = 0
    if folder.is_dir():
        for proof in folder.glob("eaqs_export_*.receipt"):
            if not re.fullmatch(r"eaqs_export_[0-9a-f]{32}\.(parquet|csv)\.receipt", proof.name):
                continue
            path = proof.with_suffix("")
            if any(redirected(p) or not p.is_file() or p.stat().st_nlink != 1 for p in (proof, path)):
                continue
            if path.stat().st_mtime >= cutoff or proof.stat().st_size > 1024:
                continue
            try:
                saved = json.loads(proof.read_bytes())
            except (UnicodeError, ValueError):
                continue
            if saved == _identity(path):
                path.unlink()
                proof.unlink()
                deleted += 1
    return {"deleted": deleted}
