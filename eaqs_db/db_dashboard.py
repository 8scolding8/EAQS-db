"""Generate an offline database dashboard from one status.json snapshot."""
import argparse
from base64 import b64encode
from hashlib import sha256
from html import escape
import json
import os
from pathlib import Path
import sys
import tempfile


TEMPLATE = Path(__file__).resolve().with_suffix(".html")


def _snapshot(path: Path) -> str:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError("状态文件不存在。") from exc
    except OSError as exc:
        raise ValueError("不能读取状态文件，请检查文件路径和读取权限。") from exc
    except UnicodeDecodeError as exc:
        raise ValueError("状态文件不是有效的 UTF-8 文本。") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 格式错误（第 {exc.lineno} 行，第 {exc.colno} 列）。") from exc
    except ValueError as exc:
        raise ValueError("状态文件中的 JSON 数值无效。") from exc

    if not isinstance(data, dict):
        raise ValueError("状态文件的顶层必须是 JSON 对象。")
    if "tables" not in data:
        raise ValueError("状态文件缺少 tables 表清单。")
    for field in ("tables", "runs"):
        rows = data.get(field)
        if field == "runs" and rows is None:
            continue
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ValueError(f"状态文件中的 {field} 必须是对象数组。")
    for field in ("summary", "last_update", "backfill"):
        if data.get(field) is not None and not isinstance(data[field], dict):
            raise ValueError(f"状态文件中的 {field} 必须是对象。")
    for row in data["tables"]:
        if row.get("backfill") is not None and not isinstance(row["backfill"], dict):
            raise ValueError("状态文件中的 tables[].backfill 必须是对象。")

    try:
        encoded = json.dumps(data, allow_nan=False, separators=(",", ":"))
    except ValueError as exc:
        raise ValueError("状态文件含无效数值，无法生成 JSON。") from exc
    # Script data is raw text in HTML. Escape delimiters as JSON, not HTML entities.
    return encoded.replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")


def _publish(out: Path, page: str) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    temp = tempfile.NamedTemporaryFile(
        dir=out.parent, prefix=f".{out.name}.", suffix=".tmp",
        mode="w", encoding="utf-8", newline="\n", delete=False,
    )
    try:
        with temp:
            temp.write(page)
        os.replace(temp.name, out)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def generate_dashboard(status: str | Path, out: str | Path) -> int:
    """Write a complete page. Return 1 for an input error page, 0 for valid data.

    Output and template I/O errors propagate to callers. Keep db_dashboard.html
    next to this module when moving it into another project.
    """
    status, out = Path(status), Path(out)
    if out.resolve() in (status.resolve(), TEMPLATE, Path(__file__).resolve()):
        raise ValueError("输出路径不能与状态文件、生成器或模板相同。")

    template = TEMPLATE.read_text(encoding="utf-8")
    script = template.split("<script>", 1)[1].split("</script>", 1)[0]
    digest = b64encode(sha256(script.encode("utf-8")).digest()).decode("ascii")
    reason = ""
    try:
        encoded = _snapshot(status)
    except ValueError as exc:
        reason = str(exc)
    except RecursionError:
        reason = "状态文件的 JSON 嵌套过深。"
    error = ""
    if reason:
        encoded = "null"
        error = (f'<h2 class="hot">无法读取 status.json</h2><p>{escape(reason)}'
                 '请检查文件或重新生成快照。</p>')
        print(f"无法读取 status.json，{reason}", file=sys.stderr)
    # Substitute data last so even template tokens inside input strings stay literal.
    page = template.replace("{{SCRIPT_HASH}}", digest).replace("{{ERROR_HTML}}", error)
    _publish(out, page.replace("{{STATUS_JSON}}", encoded))
    return int(bool(reason))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--status", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        return generate_dashboard(args.status, args.out)
    except (OSError, ValueError) as exc:
        print(f"无法生成看板，{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
