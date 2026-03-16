import csv
import re
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .BDComponentClass import BDComponentManager

_OUTPUT_FIELDS = ['name', 'path', 'size', 'sha1', 'clean_sha1', 'license', 'version']


class UnmatchedUI:
    """
    PyQt6 UI for reviewing unmatched scan items, assigning licenses,
    exporting selected rows to CSV, and creating custom components in
    the Black Duck BOM.
    """

    def __init__(
        self,
        output_rows: list[dict],
        licenses: dict[str, str],
        output_file: str,
        bd,
        projver_href: str,
    ):
        self._rows = [dict(r) for r in output_rows]
        for r in self._rows:
            if not r.get('license'):
                r['license'] = 'Unknown License'

        self._licenses = licenses          # {name: href}
        self._output_file = output_file
        self._bd = bd
        self._projver_href = projver_href.rstrip('/')

        # Extract project / version IDs for the BOM endpoint
        m = re.search(r'/projects/([0-9a-f-]{36})/versions/([0-9a-f-]{36})', projver_href)
        proj_id = m.group(1) if m else ''
        ver_id  = m.group(2) if m else ''

        self._manager = BDComponentManager(bd, proj_id, ver_id, licenses)
        existing = self._manager.fetch_existing_custom_components()
        self._existing_names: set[str] = set(existing.keys())

        # For rows that already have a custom component, fetch available versions
        # and pre-populate _version_name, _version_url, _existing_license, and license.
        row_names_in_existing = {r.get('name', '') for r in self._rows} & self._existing_names
        self._component_versions: dict[str, list[dict]] = {}
        if row_names_in_existing:
            existing_subset = {n: h for n, h in existing.items() if n in row_names_in_existing}
            self._component_versions = self._manager.fetch_component_versions(existing_subset)
            for r in self._rows:
                name = r.get('name', '')
                versions = self._component_versions.get(name, [])
                if versions:
                    last = versions[-1]
                    r['_version_name'] = last['name']
                    r['_version_url'] = last['href']
                    r['_existing_license'] = last.get('license', '')
                    if last.get('license'):
                        r['license'] = last['license']
                else:
                    r['_version_name'] = '1.0'
                    r['_version_url'] = ''
                    r['_existing_license'] = ''

        # Default version for new components
        for r in self._rows:
            if r.get('name', '') not in self._existing_names:
                r.setdefault('_version_name', '1.0')

        self.export_messages: list[str] = []

        self._app = QApplication.instance() or QApplication(sys.argv)
        self._window = QMainWindow()
        self._window.setWindowTitle("Black Duck – Unmatched Files")
        self._window.resize(1400, 750)

        self._build_ui()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        central = QWidget()
        self._window.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        layout.addWidget(
            QLabel("Select items to export, assign a license, then click Export & Add to BOM.")
        )

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter, stretch=1)

        self._build_table(splitter)
        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        self._build_license_panel(right_layout)
        self._build_version_panel(right_layout)
        splitter.addWidget(right)
        splitter.setSizes([1000, 380])

        layout.addWidget(self._build_button_bar())

    def _build_table(self, parent):
        self._table = QTableWidget()
        self._table.setColumnCount(6)
        self._table.setHorizontalHeaderLabels(
            ['File Name', 'Component Version', 'Size', 'Path', 'License', 'CustomComp Exists']
        )
        self._table.setRowCount(len(self._rows))
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)

        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)

        for i, row in enumerate(self._rows):
            name = row.get('name', '')
            name_item = QTableWidgetItem(name)
            name_item.setData(Qt.ItemDataRole.UserRole, i)
            self._table.setItem(i, 0, name_item)
            self._table.setItem(i, 1, QTableWidgetItem(row.get('_version_name', '1.0')))
            self._table.setItem(i, 2, QTableWidgetItem(str(row.get('size', ''))))
            self._table.setItem(i, 3, QTableWidgetItem(row.get('path', '')))
            self._table.setItem(i, 4, QTableWidgetItem(row.get('license', '')))
            exists_text = 'Yes' if name in self._existing_names else 'No'
            self._table.setItem(i, 5, QTableWidgetItem(exists_text))

        self._table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        parent.addWidget(self._table)

    def _build_license_panel(self, parent_layout):
        group = QGroupBox("License")
        layout = QVBoxLayout(group)

        layout.addWidget(QLabel("Filter:"))
        self._lic_filter = QLineEdit()
        self._lic_filter.setPlaceholderText("Type to filter …")
        self._lic_filter.textChanged.connect(self._filter_licenses)
        layout.addWidget(self._lic_filter)

        self._lic_list = QListWidget()
        self._lic_list.addItems(list(self._licenses.keys()))
        layout.addWidget(self._lic_list, stretch=1)

        set_btn = QPushButton("Set License for Selected")
        set_btn.clicked.connect(self._set_license)
        layout.addWidget(set_btn)

        clear_btn = QPushButton("Clear License for Selected")
        clear_btn.clicked.connect(self._clear_license)
        layout.addWidget(clear_btn)

        parent_layout.addWidget(group, stretch=2)

    def _build_version_panel(self, parent_layout):
        group = QGroupBox("Existing Versions:")
        layout = QVBoxLayout(group)

        self._ver_panel_label = QLabel("Select a row to set its version.")
        self._ver_panel_label.setWordWrap(True)
        layout.addWidget(self._ver_panel_label)

        self._version_list = QListWidget()
        self._version_list.currentItemChanged.connect(self._on_version_list_item_changed)
        layout.addWidget(self._version_list, stretch=1)

        layout.addWidget(QLabel("Enter New Version:"))
        self._version_edit = QLineEdit('1.0')
        self._version_edit.setPlaceholderText('e.g. 1.0')
        layout.addWidget(self._version_edit)

        set_ver_btn = QPushButton("Set Version for Selected")
        set_ver_btn.clicked.connect(self._set_version)
        layout.addWidget(set_ver_btn)

        parent_layout.addWidget(group, stretch=1)

    def _build_button_bar(self) -> QWidget:
        bar = QWidget()
        layout = QHBoxLayout(bar)
        layout.setContentsMargins(0, 0, 0, 0)

        sel_all = QPushButton("Select All")
        sel_all.clicked.connect(self._table.selectAll)
        layout.addWidget(sel_all)

        clear_sel = QPushButton("Clear Selection")
        clear_sel.clicked.connect(self._table.clearSelection)
        layout.addWidget(clear_sel)

        self._sel_label = QLabel(f"0 / {len(self._rows)} selected")
        layout.addWidget(self._sel_label)
        layout.addStretch()

        export_btn = QPushButton("Create/Add Selected Components to BOM")
        export_btn.clicked.connect(self._export)
        layout.addWidget(export_btn)

        return bar

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_selection_changed(self):
        n = len(self._table.selectionModel().selectedRows())
        self._sel_label.setText(f"{n} / {len(self._rows)} selected")
        self._update_version_panel()

    def _on_version_list_item_changed(self, current, _previous):
        if current:
            self._version_edit.setText(current.text())

    def _update_version_panel(self):
        indices = self._selected_row_indices()
        if not indices:
            self._ver_panel_label.setText("Select a row to set its version.")
            self._version_list.clear()
            return

        # Pre-fill the text field with the common version of all selected rows
        versions_set = {self._rows[i].get('_version_name', '1.0') for i in indices}
        if len(versions_set) == 1:
            self._version_edit.setText(next(iter(versions_set)))

        # Show existing-component version list only when all selected rows
        # are the same single existing component
        existing_indices = [i for i in indices if self._rows[i].get('name', '') in self._existing_names]
        if existing_indices and len(existing_indices) == len(indices):
            names = {self._rows[i].get('name', '') for i in existing_indices}
            if len(names) == 1:
                comp_name = next(iter(names))
                comp_versions = self._component_versions.get(comp_name, [])
                self._ver_panel_label.setText(f"Existing Versions for '{comp_name}':")
                self._version_list.clear()
                for v in comp_versions:
                    self._version_list.addItem(v['name'])
                current = self._rows[existing_indices[0]].get('_version_name', '')
                for i in range(self._version_list.count()):
                    if self._version_list.item(i).text() == current:
                        self._version_list.setCurrentRow(i)
                        break
                return

        self._ver_panel_label.setText("Select a row to set its version.")
        self._version_list.clear()

    def _filter_licenses(self, text: str):
        query = text.lower()
        for i in range(self._lic_list.count()):
            item = self._lic_list.item(i)
            item.setHidden(query not in item.text().lower())

    def _selected_row_indices(self) -> list[int]:
        return [
            self._table.item(idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            for idx in self._table.selectionModel().selectedRows()
        ]

    def _set_license(self):
        indices = self._selected_row_indices()
        if not indices:
            QMessageBox.information(self._window, "No Items Selected", "Select one or more rows first.")
            return
        lic_item = self._lic_list.currentItem()
        if not lic_item:
            QMessageBox.information(self._window, "No License Selected", "Choose a license from the list.")
            return
        license_name = lic_item.text()

        updatable = {i for i in indices if self._rows[i].get('name', '') not in self._existing_names}
        if not updatable:
            QMessageBox.information(
                self._window, "Cannot Modify License",
                "All selected components already exist in Black Duck.\n"
                "Update their licenses directly in the Black Duck UI."
            )
            return

        for orig_idx in updatable:
            self._rows[orig_idx]['license'] = license_name
        for visual_idx in self._table.selectionModel().selectedRows():
            orig = self._table.item(visual_idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            if orig in updatable:
                self._table.item(visual_idx.row(), 4).setText(license_name)

    def _clear_license(self):
        for visual_idx in self._table.selectionModel().selectedRows():
            orig = self._table.item(visual_idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            if self._rows[orig].get('name', '') in self._existing_names:
                continue
            self._rows[orig]['license'] = 'Unknown License'
            self._table.item(visual_idx.row(), 4).setText('Unknown License')

    def _set_version(self):
        indices = self._selected_row_indices()
        if not indices:
            QMessageBox.information(self._window, "No Items Selected", "Select one or more rows first.")
            return

        version_name = self._version_edit.text().strip() or '1.0'
        for visual_idx in self._table.selectionModel().selectedRows():
            orig = self._table.item(visual_idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            self._rows[orig]['_version_name'] = version_name
            self._rows[orig]['_version_url'] = ''
            self._rows[orig]['_existing_license'] = ''
            self._table.item(visual_idx.row(), 1).setText(version_name)

    def _export(self):
        indices = self._selected_row_indices()
        if not indices:
            QMessageBox.information(self._window, "No Items Selected", "Select the rows you want to export.")
            return

        selected_rows = [self._rows[i] for i in indices]

        # 1. Write CSV
        rows_to_write = []
        for r in selected_rows:
            row_out = {k: r.get(k, '') for k in _OUTPUT_FIELDS}
            row_out['license'] = r.get('license', '') or 'Unknown License'
            row_out['version'] = r.get('_version_name', '1.0') or '1.0'
            rows_to_write.append(row_out)
        try:
            with open(self._output_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=_OUTPUT_FIELDS)
                writer.writeheader()
                writer.writerows(rows_to_write)
        except Exception as e:
            QMessageBox.critical(self._window, "Export Failed", str(e))
            return

        # 2. Create custom components and add to BOM
        messages = self._manager.create_and_add_components(selected_rows)
        self.export_messages = messages

        summary = f"Exported {len(rows_to_write)} row(s) to '{self._output_file}'.\n\n"
        summary += "\n".join(messages)
        QMessageBox.information(self._window, "Export Complete", summary)
        self._window.close()

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def run(self):
        self._window.show()
        self._app.exec()


class ProjectVersionDialog(QDialog):
    """
    Dialog for selecting a Black Duck project and version.

    If project_name is empty, shows both a project list and a version list.
    If project_name is provided, skips the project list and loads versions directly.

    Public attributes after accept():
      selected_project  str – project name  (empty if project_name was pre-supplied)
      selected_version  str – version name
    """

    def __init__(self, bd, project_name: str = ''):
        app = QApplication.instance() or QApplication(sys.argv)  # noqa: F841
        super().__init__()
        self._bd = bd
        self._project_name = project_name
        self._projects: list[dict] = []   # [{name, href}]
        self._versions: list[dict] = []   # [{name, href}]

        self.selected_project: str = project_name
        self.selected_version: str = ''

        self.setWindowTitle('Black Duck – Select Project / Version')
        self.resize(600, 450)
        self._build_ui()

        if project_name:
            self._load_versions_for_project_name(project_name)
        else:
            self._load_projects()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self):
        layout = QVBoxLayout(self)

        if not self._project_name:
            proj_group = QGroupBox('Project')
            proj_layout = QVBoxLayout(proj_group)
            self._proj_filter = QLineEdit()
            self._proj_filter.setPlaceholderText('Filter projects …')
            self._proj_filter.textChanged.connect(self._filter_projects)
            proj_layout.addWidget(self._proj_filter)
            self._proj_list = QListWidget()
            self._proj_list.currentItemChanged.connect(self._on_project_selected)
            proj_layout.addWidget(self._proj_list, stretch=1)
            layout.addWidget(proj_group, stretch=1)

        ver_group = QGroupBox('Version')
        ver_layout = QVBoxLayout(ver_group)
        self._ver_filter = QLineEdit()
        self._ver_filter.setPlaceholderText('Filter versions …')
        self._ver_filter.textChanged.connect(self._filter_versions)
        ver_layout.addWidget(self._ver_filter)
        self._ver_list = QListWidget()
        self._ver_list.currentItemChanged.connect(self._on_version_selected)
        ver_layout.addWidget(self._ver_list, stretch=1)
        layout.addWidget(ver_group, stretch=1)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)
        layout.addWidget(self._buttons)

    # ------------------------------------------------------------------
    # Data loading
    # ------------------------------------------------------------------

    def _load_projects(self):
        try:
            url = f"{self._bd.base_url.rstrip('/')}/api/projects?limit=500&sort=name"
            data = self._bd.get_json(url)
            self._projects = [
                {'name': item['name'], 'href': item['_meta']['href']}
                for item in data.get('items', [])
                if item.get('name') and item.get('_meta', {}).get('href')
            ]
        except Exception as e:
            print(f"WARNING: error fetching projects: {e}", file=sys.stderr)

        self._proj_list.clear()
        for p in self._projects:
            self._proj_list.addItem(p['name'])

    def _load_versions(self, project_href: str):
        self._versions = []
        self._ver_list.clear()
        try:
            url = f"{project_href.rstrip('/')}/versions?limit=500&sort=versionName"
            data = self._bd.get_json(url)
            self._versions = [
                {'name': item['versionName'], 'href': item['_meta']['href']}
                for item in data.get('items', [])
                if item.get('versionName') and item.get('_meta', {}).get('href')
            ]
        except Exception as e:
            print(f"WARNING: error fetching versions: {e}", file=sys.stderr)

        for v in self._versions:
            self._ver_list.addItem(v['name'])

    def _load_versions_for_project_name(self, project_name: str):
        try:
            import urllib.parse
            url = (
                f"{self._bd.base_url.rstrip('/')}/api/projects"
                f"?q=name:{urllib.parse.quote(project_name)}&limit=10"
            )
            data = self._bd.get_json(url)
            for item in data.get('items', []):
                if item.get('name') == project_name:
                    self._load_versions(item['_meta']['href'])
                    break
        except Exception as e:
            print(f"WARNING: error fetching project '{project_name}': {e}", file=sys.stderr)

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _filter_projects(self, text: str):
        query = text.lower()
        for i in range(self._proj_list.count()):
            item = self._proj_list.item(i)
            item.setHidden(query not in item.text().lower())

    def _filter_versions(self, text: str):
        query = text.lower()
        for i in range(self._ver_list.count()):
            item = self._ver_list.item(i)
            item.setHidden(query not in item.text().lower())

    def _on_project_selected(self, current, _previous):
        if not current:
            return
        self.selected_project = current.text()
        href = next((p['href'] for p in self._projects if p['name'] == self.selected_project), '')
        if href:
            self._load_versions(href)
        self.selected_version = ''
        self._update_ok()

    def _on_version_selected(self, current, _previous):
        self.selected_version = current.text() if current else ''
        self._update_ok()

    def _update_ok(self):
        ok = bool(self.selected_version)
        if not self._project_name:
            ok = ok and bool(self.selected_project)
        self._buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(ok)
