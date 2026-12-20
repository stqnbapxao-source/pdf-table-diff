"""Command line interface and deterministic renderers for local PDF data."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict
from io import StringIO
from pathlib import Path
from typing import Sequence

from .diff import TableDiffer
from .extractor import PdfPlumberExtractor
from .models import (
    DiffResult, ExtractedRow, KeyResolutionError, LogicalTable, PdfReadError,
    RowKey, UnsupportedLayoutError,
)


def _row_data(row: ExtractedRow) -> dict[str, object]:
    """Serialize an immutable row without changing its cell types.

    Args:
        row: Physical or logical row.
    Returns:
        JSON-compatible cells, page and source boxes.
    """
    return {
        "page": row.page, "cells": dict(row.cells),
        "boxes": {name: [asdict(box) for box in boxes] for name, boxes in row.boxes.items()},
    }


def _extract_output(table: LogicalTable, fmt: str) -> str:
    """Format the extracted table.

    Args:
        table: Assembled rows.
        fmt: csv or json.
    Returns:
        CSV with CRLF records or a JSON document.
    """
    if fmt == "json":
        return json.dumps({
            "columns": table.columns, "rows": [_row_data(row) for row in table.rows],
            "diagnostics": asdict(table.diagnostics),
        }, ensure_ascii=False, indent=2) + "\n"
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(table.columns)
    writer.writerows([row.cells[c] for c in table.columns] for row in table.rows)
    return buffer.getvalue()


def _diff_json(result: DiffResult) -> str:
    """Encode composite keys as arrays to avoid delimiter collisions.

    Args:
        result: Complete comparison.
    Returns:
        JSON report including row and cell counts.
    """
    return json.dumps({
        "summary": result.summary,
        "key_columns": result.key_columns,
        "added": [{"key": key, **_row_data(row)} for key, row in result.added.items()],
        "removed": [{"key": key, **_row_data(row)} for key, row in result.removed.items()],
        "changed": list(result.changed),
        "cell_deltas": [asdict(delta) for delta in result.cell_deltas],
        "unchanged": result.unchanged,
        "page_relocations": [
            {"key": key, "before_page": pages[0], "after_page": pages[1]}
            for key, pages in result.moved_pages.items()
        ],
        "notes": result.notes,
    }, ensure_ascii=False, indent=2) + "\n"


def _report(result: DiffResult, markdown: bool) -> str:
    """Render human-readable row counts and cell changes.

    Args:
        result: Complete comparison.
        markdown: Emit Markdown headings and table markup.
    Returns:
        A newline-terminated report.
    """
    def identity(key: RowKey) -> str:
        """Label each component of an identity.

        Args:
            key: Identity in schema order.
        Returns:
            Display string of key pairs.
        """
        return ", ".join(f"{name}={value}" for name, value in zip(result.key_columns, key))

    def record(values: Sequence[str]) -> str:
        """Render a row with escaped pipe delimiters.

        Args:
            values: Values in display order.
        Returns:
            A readable table row.
        """
        text = " | ".join(value.replace("|", r"\|") for value in values)
        return f"| {text} |" if markdown else text

    prefix = "- " if markdown else ""
    lines = ["## PDF table diff" if markdown else "PDF table diff", ""]
    lines.extend(f"{prefix}{name} = {count}" for name, count in result.summary.items())
    if result.changed:
        lines.extend(["", record(("Line", "Key", "Column", "Before", "After", "Page"))])
        if markdown:
            lines.append("| --- | --- | --- | --- | --- | --- |")
        for delta in result.cell_deltas:
            pages = f"{delta.before_page} -> {delta.after_page}"
            lines.append(record((delta.line or "—", identity(delta.key), delta.column, delta.before,
                                 delta.after, pages)))
    lines.append("")
    for action, rows in (("Added", result.added), ("Removed", result.removed)):
        for key, row in rows.items():
            lines.append(f"{prefix}{action} {identity(key)} (page {row.page})")
    for key, (start, end) in result.moved_pages.items():
        lines.append(f"{prefix}Moved {identity(key)} (page {start} -> {end})")
    lines.extend(f"{prefix}Note — {note}" for note in result.notes)
    return "\n".join(lines).rstrip() + "\n"


class DiffCommand:
    """Coordinate argument parsing, local extraction, comparison and output.

    Args:
        None.
    """

    @staticmethod
    def _parser() -> argparse.ArgumentParser:
        """Define the two supported subcommands.

        Returns:
            Configured argument parser.
        """
        parser = argparse.ArgumentParser(prog="pdf-table-diff",
                                         description="Extract and compare local PDF tables.")
        commands = parser.add_subparsers(dest="command", required=True)
        extract = commands.add_parser("extract", help="Extract logical item rows")
        extract.add_argument("pdf", type=Path)
        extract.add_argument("--format", choices=("csv", "json"), default="csv")
        extract.add_argument("--output", type=Path, help="Write to a local file")
        diff = commands.add_parser("diff", help="Compare rows using explicit key columns")
        diff.add_argument("before", type=Path)
        diff.add_argument("after", type=Path)
        diff.add_argument("--key", required=True, help="Column name or comma-separated names")
        diff.add_argument("--format", choices=("text", "json", "markdown"), default="text")
        diff.add_argument("--fail-on-changed", action="store_true",
                          help="Exit 1 on content differences (default)")
        diff.add_argument("--fail-on-page-shift", action="store_true",
                          help="Also exit 1 for unchanged rows that move pages")
        diff.add_argument("--output", type=Path, help="Write diff output to a local file instead of stdout")
        for command in (diff, extract):
            command.add_argument("--json", dest="format", action="store_const", const="json",
                                 help="Alias for --format json")
        return parser

    @staticmethod
    def _write(text: str, output: Path | None = None, protected: Sequence[Path] = ()) -> None:
        """Write a single rendered document without overwriting protected input PDFs.

        Args:
            text: Rendered output.
            output: Optional file destination.
            protected: Source PDF paths that must never be overwritten.
        Returns:
            None.
        Raises:
            OSError: The destination cannot be safely written.
        """
        try:
            if output is None:
                sys.stdout.write(text)
                return
            if output.exists() and any(src.exists() and output.samefile(src) for src in protected):
                raise OSError("Output would overwrite an input PDF")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(text, encoding="utf-8", newline="")
        except (OSError, UnicodeError) as exc:
            raise OSError(f"Cannot write {output or 'stdout'} ({exc})") from exc

    def run(self, argv: Sequence[str] | None = None) -> int:
        """Execute a command and reserve stdout for rendered results.

        Args:
            argv: Arguments excluding the executable, or None for process arguments.
        Returns:
            Zero for success, one for differences, two for invalid input or I/O failure.
        """
        try:
            args = self._parser().parse_args(argv)
            extractor = PdfPlumberExtractor()
            if args.command == "extract":
                table = extractor.extract(args.pdf)
                self._write(_extract_output(table, args.format), args.output, (args.pdf,))
                return 0
            before = extractor.extract(args.before, args.key)
            after = extractor.extract(args.after, args.key)
            result = TableDiffer().diff(before, after, args.key)
            text = _diff_json(result) if args.format == "json" else _report(
                result, args.format == "markdown"
            )
            self._write(text, args.output, (args.before, args.after))
            return int(result.has_changes or (args.fail_on_page_shift and bool(result.moved_pages)))
        except SystemExit as exc:
            return int(exc.code or 0)
        except (PdfReadError, UnsupportedLayoutError, KeyResolutionError, OSError) as exc:
            print(f"pdf-table-diff error — {exc}", file=sys.stderr)
            return 2


def main(argv: Sequence[str] | None = None) -> int:
    """Run the installed console entry point.

    Args:
        argv: Optional command arguments excluding the executable.
    Returns:
        Process exit code from the command.
    """
    return DiffCommand().run(argv)


if __name__ == "__main__":
    raise SystemExit(main())
