"""Editable table whose cells follow the fields of a data model."""

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Generic, List, Optional, Sequence, Tuple, TypeVar

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk

from models.job import JobParamSpec
from models.library import Values, format_value, parse_value

Key = TypeVar("Key")
_WARNING_COLOR = "#c01c28"


@dataclass(slots=True)
class Row(Generic[Key]):
    """One line of the table.

    Attributes:
        key: Identity of the line for the caller.
        titles: Text of the first columns.
        specs: Fields that exist on this line.
        values: Known values.
        warnings: Message for each value to show in red.
        notes: Text added after a value.
    """

    key: Key
    titles: Sequence[str]
    specs: Dict[str, JobParamSpec]
    values: Values
    warnings: Dict[str, str] = field(default_factory=dict)
    notes: Dict[str, str] = field(default_factory=dict)


class ValueTable(Generic[Key]):
    """Table of rows sharing the same columns.

    Attributes:
        widget: Scrollable widget to place in a window.
        rows: Displayed rows.
    """

    def __init__(
        self,
        titles: Sequence[Tuple[str, bool]],
        fields: Sequence[JobParamSpec],
        on_value: Callable[[Key, str, Any], None],
        on_title: Callable[[Key, int, str], None],
        on_error: Callable[[str], None],
    ) -> None:
        """Build an empty table.

        Args:
            titles: Header of the first columns, and whether they are editable.
            fields: Field of each other column.
            on_value: Called with the row key, the field and its new value.
            on_title: Called with the row key, the column and its new text.
            on_error: Called with a message when a typed value is refused.
        """
        self.rows: List[Row[Key]] = []
        self._on_value, self._on_title = on_value, on_title
        self._on_error = on_error
        self._store = Gtk.ListStore(int)
        self._view = Gtk.TreeView(
            model=self._store, enable_grid_lines=Gtk.TreeViewGridLines.BOTH
        )
        for column, (title, editable) in enumerate(titles):
            self._add_title_column(column, title, editable)
        for spec in fields:
            self._add_value_column(spec)
        self.widget = Gtk.ScrolledWindow(shadow_type=Gtk.ShadowType.IN)
        self.widget.add(self._view)

    @property
    def selected(self) -> Optional[Key]:
        """Key of the selected row, or None."""
        model, position = self._view.get_selection().get_selected()
        return self.rows[model[position][0]].key if position else None

    def show(self, rows: List[Row[Key]], selected: Optional[Key] = None) -> None:
        """Replace the rows.

        Args:
            rows: New rows.
            selected: Key of the row to select, if it is still there.
        """
        self.rows = rows
        self._store.clear()
        for index, row in enumerate(rows):
            self._store.append([index])
            if row.key == selected:
                self._view.get_selection().select_path(Gtk.TreePath(index))

    def _add_title_column(self, column: int, title: str, editable: bool) -> None:
        """Add a column of names."""
        renderer = Gtk.CellRendererText(editable=editable)
        renderer.connect(
            "edited",
            lambda _r, path, text: self._on_title(
                self.rows[int(path)].key, column, text.strip()
            ),
        )
        view_column = Gtk.TreeViewColumn(title, renderer)
        view_column.set_resizable(True)
        view_column.set_cell_data_func(
            renderer,
            lambda _c, cell, model, it, _d: cell.set_property(
                "text", self.rows[model[it][0]].titles[column]
            ),
        )
        self._view.append_column(view_column)

    def _add_value_column(self, spec: JobParamSpec) -> None:
        """Add a column for one field."""
        labels = [label for _value, label in spec.options]
        if spec.value_type is bool:
            labels = ["yes", "no"]
        if labels:
            choices = Gtk.ListStore(str)
            for label in labels:
                choices.append([label])
            renderer = Gtk.CellRendererCombo(
                model=choices, text_column=0, has_entry=False
            )
        else:
            renderer = Gtk.CellRendererText()
        renderer.connect("edited", self._on_edited, spec.name)
        view_column = Gtk.TreeViewColumn(spec.label.replace(" (", "\n("), renderer)
        view_column.set_resizable(True)
        view_column.set_cell_data_func(renderer, self._draw_value, spec.name)
        self._view.append_column(view_column)

    def _draw_value(
        self,
        _column: Gtk.TreeViewColumn,
        cell: Gtk.CellRendererText,
        model: Gtk.ListStore,
        position: Gtk.TreeIter,
        name: str,
    ) -> None:
        """Fill a cell, greyed when the field does not exist on the row."""
        row = self.rows[model[position][0]]
        spec = row.specs.get(name)
        text = format_value(spec, row.values.get(name)) if spec else ""
        cell.set_property("text", text + row.notes.get(name, ""))
        cell.set_property("editable", spec is not None)
        cell.set_property("cell-background", None if spec else "#e4e4e4")
        cell.set_property("foreground", _WARNING_COLOR if name in row.warnings else None)

    def _on_edited(
        self, _renderer: Gtk.CellRendererText, path: str, text: str, name: str
    ) -> None:
        """Check what was typed and pass it on."""
        row = self.rows[int(path)]
        spec = row.specs[name]
        text = text.removesuffix(row.notes.get(name, ""))
        try:
            value = parse_value(spec, text)
        except ValueError as exc:
            self._on_error(f"{spec.label}: '{text}' was refused, {exc}")
            return
        self._on_value(row.key, name, value)
