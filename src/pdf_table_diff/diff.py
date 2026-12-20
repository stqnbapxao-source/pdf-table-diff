"""Deterministic, identity-based comparison of complete logical tables."""

from __future__ import annotations

from typing import Sequence

from .models import CellDelta, DiffResult, LogicalTable, RowKey, UnsupportedLayoutError, normalize
from .rows import InvoiceRowAssembler


class TableDiffer:
    """Compare logical tables in source order, independent of pagination.

    Args:
        None.
    """

    @staticmethod
    def _schema(table: LogicalTable) -> dict[str, str]:
        """Verify evidence before interpreting missing rows as removals.

        Args:
            table: Input table.
        Returns:
            Display headers by normalized name.
        Raises:
            UnsupportedLayoutError: Empty, incomplete or inconsistent extraction.
        """
        schema = {normalize(name): name for name in table.columns}
        if not table.diagnostics.complete or not table.rows:
            raise UnsupportedLayoutError("Cannot compare incomplete or empty extraction")
        if not schema or "" in schema or len(schema) != len(table.columns):
            raise UnsupportedLayoutError("Missing or ambiguous column names")
        columns = set(table.columns)
        if any(row.cells.keys() != columns for row in table.rows):
            raise UnsupportedLayoutError("Incomplete row schema")
        return schema

    def diff(
        self, before: LogicalTable, after: LogicalTable, key: str | Sequence[str]
    ) -> DiffResult:
        """Compare exact strings by a unique, explicitly requested identity.

        Args:
            before: Earlier table.
            after: Later table.
            key: Column names in composite key order.
        Returns:
            Grouped cell edits, additions, removals and unchanged page shifts.
        Raises:
            KeyResolutionError: Either input lacks a valid unique key.
            UnsupportedLayoutError: Inconsistent schemas or incomplete tables.
        """
        old_schema = self._schema(before)
        new_schema = self._schema(after)
        names = InvoiceRowAssembler.resolve_key(before.columns, key)
        old = InvoiceRowAssembler.index(before, names)
        new = InvoiceRowAssembler.index(after, names)
        if old_schema.keys() != new_schema.keys():
            raise UnsupportedLayoutError("Incompatible table columns")
        line = old_schema.get("line")
        changed: dict[RowKey, tuple[CellDelta, ...]] = {}
        unchanged: list[RowKey] = []
        moved: dict[RowKey, tuple[int, int]] = {}
        for identity, prior in old.items():
            if identity not in new:
                continue
            current = new[identity]
            deltas = tuple(
                CellDelta(identity, name, prior.cells[name], current.cells[new_schema[column]],
                          prior.page, current.page, prior.cells[line] if line else None)
                for column, name in old_schema.items()
                if prior.cells[name] != current.cells[new_schema[column]]
            )
            if deltas:
                changed[identity] = deltas
                continue
            unchanged.append(identity)
            if prior.page != current.page:
                moved[identity] = (prior.page, current.page)
        notes = tuple(f"{side} — {note}" for side, table in (("Before", before), ("After", after))
                      for note in table.diagnostics.warnings)
        return DiffResult(
            key_columns=names,
            added={k: row for k, row in new.items() if k not in old},
            removed={k: row for k, row in old.items() if k not in new},
            changed=changed, unchanged=tuple(unchanged), moved_pages=moved, notes=notes,
        )

    compare = diff
