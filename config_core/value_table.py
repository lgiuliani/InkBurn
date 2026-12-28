"""Editable table whose cells follow the fields of a data model."""

from dataclasses import dataclass, field
from typing import (
    Any,
    Callable,
    Dict,
    Generic,
    List,
    NamedTuple,
    Optional,
    Sequence,
    Tuple,
    TypeVar,
)

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk, Pango

from models.job import JobParamSpec
from models.library import Values, format_value, parse_value, value_choices
from translation import _

Key = TypeVar("Key")
_WARNING_COLOR = "#c01c28"


class Title(NamedTuple):
    """One of the first columns.

    Attributes:
        name: Header.
        editable: Whether the user can type in the column.
        width: Width in characters for long texts, which are then shortened;
            0 to follow the content.
    """

    name: str
    editable: bool = False
    width: int = 0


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
        titles: Sequence[Title],
        fields: Sequence[JobParamSpec],
        on_value: Callable[[Key, str, Any], None],
        on_title: Callable[[Key, int, str], None],
        on_error: Callable[[str], None],
    ) -> None:
        """Build an empty table.

        Args:
            titles: First columns.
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
        for column, title in enumerate(titles):
            self._add_title_column(column, title)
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

    def _add_title_column(self, column: int, title: Title) -> None:
        """Add a column of names."""
        renderer = Gtk.CellRendererText(editable=title.editable)
        if title.width:
            renderer.set_property("width-chars", title.width)
            renderer.set_property("ellipsize", Pango.EllipsizeMode.END)
        renderer.connect(
            "edited",
            lambda _r, path, text: self._on_title(
                self.rows[int(path)].key, column, text.strip()
            ),
        )
        view_column = Gtk.TreeViewColumn(title.name, renderer)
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
        choices = value_choices(spec)
        if choices:
            renderer = self._choice_renderer(spec.name, choices)
        else:
            renderer = Gtk.CellRendererText()
            renderer.connect("edited", self._on_edited, spec.name)
        view_column = Gtk.TreeViewColumn(_(spec.label).replace(" (", "\n("), renderer)
        view_column.set_resizable(True)
        view_column.set_cell_data_func(renderer, self._draw_value, spec.name)
        self._view.append_column(view_column)

    def _choice_renderer(
        self, name: str, choices: List[Tuple[Any, str]]
    ) -> Gtk.CellRendererCombo:
        """Create the list of values offered in the cells of a field.

        Args:
            name: Field.
            choices: Value and text of each line of the list.

        Returns:
            Renderer that passes on the value of the line picked by the user.
        """
        model = Gtk.ListStore(str)
        for _value, text in choices:
            model.append([text])
        renderer = Gtk.CellRendererCombo(model=model, text_column=0, has_entry=False)
        picked: List[Any] = []

        def pick(_combo: Gtk.CellRendererCombo, _path: str, line: Gtk.TreeIter) -> None:
            """Remember the line: the table cannot change before the end."""
            picked[:] = [choices[model.get_path(line)[0]][0]]

        def finish(_combo: Gtk.CellRendererCombo, path: str, _text: str) -> None:
            """Pass on the value, if one was picked."""
            if picked:
                self._on_value(self.rows[int(path)].key, name, picked.pop())

        renderer.connect("editing-started", lambda *_args: picked.clear())
        renderer.connect("changed", pick)
        renderer.connect("edited", finish)
        return renderer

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
            self._on_error(
                _("{field}: '{text}' was refused, {reason}").format(
                    field=_(spec.label), text=text, reason=exc
                )
            )
            return
        self._on_value(row.key, name, value)
