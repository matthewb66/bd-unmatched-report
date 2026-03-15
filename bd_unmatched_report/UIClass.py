import csv
import re
import sys

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QApplication,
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

_COMPONENT_CT  = 'application/vnd.blackducksoftware.component-detail-4+json'
_BOM_CT        = 'application/vnd.blackducksoftware.bill-of-materials-6+json'
_OUTPUT_FIELDS = ['name', 'path', 'size', 'sha1', 'clean_sha1', 'license']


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
            r.setdefault('license', '')

        self._licenses = licenses          # {name: href}
        self._output_file = output_file
        self._bd = bd
        self._projver_href = projver_href.rstrip('/')

        # Extract project / version IDs for the BOM endpoint
        m = re.search(r'/projects/([0-9a-f-]{36})/versions/([0-9a-f-]{36})', projver_href)
        self._proj_id = m.group(1) if m else ''
        self._ver_id  = m.group(2) if m else ''

        self._app = QApplication.instance() or QApplication(sys.argv)
        self._window = QMainWindow()
        self._window.setWindowTitle("Black Duck – Unmatched Files")
        self._window.resize(1300, 750)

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
        self._build_license_panel(splitter)
        splitter.setSizes([950, 350])

        layout.addWidget(self._build_button_bar())

    def _build_table(self, parent):
        self._table = QTableWidget()
        self._table.setColumnCount(4)
        self._table.setHorizontalHeaderLabels(['Name', 'Size', 'Path', 'License'])
        self._table.setRowCount(len(self._rows))
        self._table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self._table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)

        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        for i, row in enumerate(self._rows):
            name_item = QTableWidgetItem(row.get('name', ''))
            name_item.setData(Qt.ItemDataRole.UserRole, i)
            self._table.setItem(i, 0, name_item)
            self._table.setItem(i, 1, QTableWidgetItem(str(row.get('size', ''))))
            self._table.setItem(i, 2, QTableWidgetItem(row.get('path', '')))
            self._table.setItem(i, 3, QTableWidgetItem(row.get('license', '')))

        self._table.selectionModel().selectionChanged.connect(self._on_selection_changed)
        parent.addWidget(self._table)

    def _build_license_panel(self, parent):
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

        parent.addWidget(group)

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

        export_btn = QPushButton("Export & Add to BOM →")
        export_btn.clicked.connect(self._export)
        layout.addWidget(export_btn)

        return bar

    # ------------------------------------------------------------------
    # Event handlers
    # ------------------------------------------------------------------

    def _on_selection_changed(self):
        n = len(self._table.selectionModel().selectedRows())
        self._sel_label.setText(f"{n} / {len(self._rows)} selected")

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
        for orig_idx in indices:
            self._rows[orig_idx]['license'] = license_name
        for visual_idx in self._table.selectionModel().selectedRows():
            orig = self._table.item(visual_idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            self._table.item(visual_idx.row(), 3).setText(self._rows[orig]['license'])

    def _clear_license(self):
        for visual_idx in self._table.selectionModel().selectedRows():
            orig = self._table.item(visual_idx.row(), 0).data(Qt.ItemDataRole.UserRole)
            self._rows[orig]['license'] = ''
            self._table.item(visual_idx.row(), 3).setText('')

    def _export(self):
        indices = self._selected_row_indices()
        if not indices:
            QMessageBox.information(self._window, "No Items Selected", "Select the rows you want to export.")
            return

        selected_rows = [self._rows[i] for i in indices]

        # 1. Write CSV
        rows_to_write = [
            {
                k: (r.get(k, '') or 'Unknown') if k == 'license' else r.get(k, '')
                for k in _OUTPUT_FIELDS
            }
            for r in selected_rows
        ]
        try:
            with open(self._output_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=_OUTPUT_FIELDS)
                writer.writeheader()
                writer.writerows(rows_to_write)
        except Exception as e:
            QMessageBox.critical(self._window, "Export Failed", str(e))
            return

        # 2. Create custom components and add to BOM
        messages = self._create_and_add_components(selected_rows)

        summary = f"Exported {len(rows_to_write)} row(s) to '{self._output_file}'.\n\n"
        summary += "\n".join(messages)
        QMessageBox.information(self._window, "Export Complete", summary)
        self._window.close()

    # ------------------------------------------------------------------
    # Black Duck API: component creation + BOM addition
    # ------------------------------------------------------------------

    def _abs_url(self, url: str) -> str:
        """Ensure url is absolute, prepending bd.base_url if relative."""
        if url.startswith('/'):
            return f"{self._bd.base_url.rstrip('/')}{url}"
        return url

    def _create_and_add_components(self, rows: list[dict]) -> list[str]:
        messages = []

        if not self._proj_id or not self._ver_id:
            messages.append("ERROR: Could not determine project/version IDs — skipping BOM addition.")
            return messages

        bom_url = (
            f"{self._bd.base_url.rstrip('/')}/api/projects"
            f"/{self._proj_id}/versions/{self._ver_id}/components"
        )

        for row in rows:
            name = row.get('name', 'Unknown')
            license_name = row.get('license', '')
            license_url = self._licenses.get(license_name, '')

            # --- Step 1: create custom component ---
            payload: dict = {
                "name": name,
                "approvalStatus": "UNREVIEWED",
                "version": {"versionName": "1.0"},
            }
            if license_url:
                payload["version"]["license"] = {"license": license_url}

            try:
                resp = self._bd.session.post(
                    f"{self._bd.base_url.rstrip('/')}/api/components",
                    json=payload,
                    headers={'Content-Type': _COMPONENT_CT},
                )
                resp.raise_for_status()
            except Exception as e:
                messages.append(f"FAILED to create component '{name}': {e}")
                continue

            location = resp.headers.get('Location', '')
            if not location:
                messages.append(f"FAILED: no Location header returned for '{name}'")
                continue

            comp_url = self._abs_url(location)

            # --- Step 2: resolve component version URL ---
            version_url = self._get_version_url(comp_url, '1.0')
            if not version_url:
                messages.append(f"FAILED: could not resolve version URL for component '{name}' ({comp_url})")
                continue

            # --- Step 3: add to BOM ---
            try:
                resp = self._bd.session.post(
                    bom_url,
                    json={"component": version_url},
                    headers={'Content-Type': _BOM_CT},
                )
                resp.raise_for_status()
                messages.append(f"OK: '{name}' added to BOM")
            except Exception as e:
                messages.append(f"FAILED to add '{name}' to BOM: {e}")

        return messages

    def _get_version_url(self, comp_url: str, version_name: str) -> str:
        """GET {comp_url}/versions and return the href matching version_name."""
        try:
            resp = self._bd.session.get(f"{comp_url}/versions")
            resp.raise_for_status()
            for ver in resp.json().get('items', []):
                if ver.get('versionName') == version_name:
                    return ver.get('_meta', {}).get('href', '')
        except Exception:
            pass
        return ''

    # ------------------------------------------------------------------
    # Entry point
    # ------------------------------------------------------------------

    def run(self):
        self._window.show()
        self._app.exec()
