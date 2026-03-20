import csv
import re
import sys
import os

# from blackduck import Client
from PyQt6.QtWidgets import QApplication, QDialog

from .BDComponentClass import BDComponentManager
from .BOMClass import BOM
from .ScanDataClass import ScanData
from .ConfigClass import Config
from .UIClass import ProjectVersionDialog, UnmatchedUI

LICENSES_ACCEPT = 'application/vnd.blackducksoftware.component-detail-5+json'


def _fetch_licenses(conf) -> dict[str, str]:
    """Return an ordered dict of {license_name: license_href} from Black Duck."""
    base_url = f"{conf.bd.base_url.rstrip('/')}/api/licenses"
    headers = {'Accept': LICENSES_ACCEPT}
    limit = 1000
    offset = 0
    licenses: dict[str, str] = {}
    total = None

    while True:
        url = f"{base_url}?limit={limit}&offset={offset}"
        try:
            res = conf.bd.get_json(url, headers=headers)
        except Exception as e:
            conf.logger.error(f"Error fetching licenses at offset {offset}: {e}")
            break

        if total is None:
            total = res.get('totalCount', 0)
            conf.logger.info(f"  {total} license(s) available")

        items = res.get('items', [])
        if not items:
            break

        for item in items:
            name = item.get('name', '')
            href = item.get('_meta', {}).get('href', '')
            if name and href:
                licenses[name] = href

        offset += len(items)
        if offset >= total:
            break

    return dict(sorted(licenses.items()))

DIRECT_FILE_EXTS = {'dll', 'exe', 'sys', 'drv', 'msi', 'msp', 'msix', 'appx', 'so', 'a', 'app', 'dylib', 'pkg', 'dmg'}
ARCHIVE_EXTS = {'jar', 'war', 'ear', 'zip', 'tar', '7z', 'tgz', 'rar', 'deb', 'rpm'}


def _uri_last_component(uri: str) -> str:
    """Return the filename at the end of a URI (after the last '/' or '!/')."""
    # Split on '!/' first (zip entry separator) to get the deepest entry name
    arr = uri.split('#')
    parts = arr[0].replace('!/', '/').split('/')
    return parts[-1] if parts else ''


def _ext(name: str) -> str:
    """Lowercase extension of a filename, without the dot. '' if none."""
    return name.rsplit('.', 1)[-1].lower() if '.' in name else ''


def _is_direct(uri: str) -> bool:
    """True when the URI is a plain on-disk file (no archive scheme prefix)."""
    return uri.startswith('file://')


def _is_single_zip(uri: str) -> bool:
    """True when the URI is one level inside a zip (zip:file://) but not nested."""
    return uri.startswith('zip:file:')


def process_batch_csv(conf):
    """Read --unmatched_csv and create/add custom components to the BOM."""
    try:
        with open(conf.unmatched_csv, newline='', encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
    except Exception as e:
        conf.logger.error(f"Failed to read '{conf.unmatched_csv}': {e}")
        return

    if not rows:
        conf.logger.info("No rows found in CSV file.")
        conf.logger.info("Done")
        return

    conf.logger.info(f"Read {len(rows)} row(s) from '{conf.unmatched_csv}'")

    bom = BOM(conf)
    conf.logger.info(f"Working on project '{conf.bd_project}' version '{conf.bd_version}'")
    conf.logger.info(f"  {bom.complist.count() - bom.complist.count_ignored()} active components")
    conf.logger.info("")

    # Filter rows already present in the BOM as custom components
    bom_custom_names = {
        comp.name for comp in bom.complist.components
        if comp.data.get('componentType') == 'CUSTOM_COMPONENT'
    }
    if bom_custom_names:
        before = len(rows)
        rows = [r for r in rows if r.get('name') not in bom_custom_names]
        removed = before - len(rows)
        if removed:
            conf.logger.info(
                f"  Filtered {removed} row(s) already present as custom components in BOM"
            )

    if not rows:
        conf.logger.info("No items to process after filtering existing BOM components.")
        conf.logger.info("Done")
        return

    conf.logger.info("Fetching license list from Black Duck ...")
    licenses = _fetch_licenses(conf)

    m = re.search(r'/projects/([0-9a-f-]{36})/versions/([0-9a-f-]{36})', bom.projver)
    if not m:
        conf.logger.error("Could not determine project/version IDs from BOM href.")
        return
    proj_id, ver_id = m.group(1), m.group(2)

    # Map the CSV 'version' column to the internal '_version_name' key used by
    # BDComponentManager so the correct version is created or resolved.
    for row in rows:
        row['_version_name'] = row.get('version', '').strip() or '1.0'

    conf.logger.info(f"Processing {len(rows)} component(s) ...")
    manager = BDComponentManager(conf.bd, proj_id, ver_id, licenses)
    messages = manager.create_and_add_components(rows)

    conf.logger.info("")
    conf.logger.info("COMPONENT ACTIONS SUMMARY:")
    for msg in messages:
        conf.logger.info(f"  {msg}")
    conf.logger.info("")
    conf.logger.info("Done")


def main():
    conf = Config()
    conf.get_cli_args()

    conf.logger.info("BLACK DUCK UNMATCHED FILES REPORT - v1.0")
    conf.logger.info("")

    conf.connect()

    if conf.unmatched_csv:
        process_batch_csv(conf)
        sys.exit(0)

    if conf.use_ui and (not conf.bd_project or not conf.bd_version):
        _app = QApplication.instance() or QApplication(sys.argv)
        dlg = ProjectVersionDialog(conf.bd, conf.bd_project)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            conf.logger.info("No project/version selected. Exiting.")
            sys.exit(0)
        conf.bd_project = dlg.selected_project
        conf.bd_version = dlg.selected_version
        conf.logger.info(f"Selected project '{conf.bd_project}' version '{conf.bd_version}'")
        conf.logger.info("")

    process(conf)

    sys.exit(0)


def process(conf):
    bom = BOM(conf)
    conf.logger.info(f"Working on project '{conf.bd_project}' version '{conf.bd_version}'")
    conf.logger.info(f"  {bom.complist.count() - bom.complist.count_ignored()} active components")
    conf.logger.info("")

    scan_data = ScanData(conf, conf.bd, bom.projver)

    if conf.show_all:
        print('\n\nALL UNMATCHED FILES:')
        all_uris = {
            uri.split('#')[0] for uri in scan_data.unmatched_uris
            if _is_direct(uri)
        }
        for uri in all_uris:
            outuri = _output_uri(uri)
            if not os.path.isdir(outuri):
                print(outuri)
        return

    # --- Report 1: unmatched direct files with dll/zip/exe extension ----------
    direct_of_interest = [
        uri for uri in scan_data.unmatched_uris
        if _is_direct(uri) and _ext(_uri_last_component(uri)) in DIRECT_FILE_EXTS
    ]
    if direct_of_interest:
        conf.logger.info("")
        conf.logger.info(
            f"UNMATCHED FILES (dll/exe/msi/msp/so etc., not in archive) ({len(direct_of_interest)}):"
        )
        for uri in direct_of_interest:
            conf.logger.info(f"  {uri.replace('%2F','').replace('file://','')}")

    # --- Report 2: unmatched archive files inside (non-nested) zips ---------------
    # Deduplicate by archive filename — keep first raw URI seen for each unique name
    _seen_archives: dict[str, str] = {}
    for uri in scan_data.unmatched_uris:
        if _is_single_zip(uri) and (_ext(_uri_last_component(uri)) in ARCHIVE_EXTS):
            archive_name = _uri_last_component(uri)
            if archive_name not in _seen_archives:
                _seen_archives[archive_name] = uri

    archives_raw = list(_seen_archives.values())   # one URI per unique archive name
    archives_list = [_output_uri(uri) for uri in archives_raw]
    if archives_list:
        conf.logger.info("")
        conf.logger.info(
            f"UNMATCHED ARCHIVES (zip/jar/war/ear/tar etc.) ({len(archives_list)}):"
        )
        for uri in archives_list:
            conf.logger.info(f"  {uri}")

    # --- Write output CSV with full rows for reported entries -----------------
    _OUTPUT_FIELDS = ['name', 'path', 'size', 'sha1', 'clean_sha1', 'license', 'version']

    def _filter_row(row: dict, etype: str) -> dict:
        archive_context = row.get('archive_context', '')
        filename = archive_context.replace('!/', '/').rstrip('/').split('/')[-1] if archive_context else row.get('name', '')
        result = {k: row.get(k, '') for k in _OUTPUT_FIELDS}
        result['name'] = filename
        result['version'] = '1.0'
        if etype == 'FILE':
            result['path'] = _output_uri(row.get('uri', ''))
        elif etype == 'ARCHIVE':
            result['path'] = _output_uri(archive_context)
            result['sha1'] = ''
            result['clean_sha1'] = ''
            result['size'] = ''
        return result

    output_rows = []
    for uri in direct_of_interest:
        if uri in scan_data.scan_rows:
            output_rows.append(_filter_row(scan_data.scan_rows[uri], 'FILE'))
    for uri in archives_raw:
        if uri in scan_data.scan_rows:
            output_rows.append(_filter_row(scan_data.scan_rows[uri], 'ARCHIVE'))

    if not output_rows:
        conf.logger.info("")
        conf.logger.info("No unmatched elements to process.")
        conf.logger.info("Done")
        return

    # Filter out items already present in the BOM as custom components
    bom_custom_names = {
        comp.name for comp in bom.complist.components
        if comp.data.get('componentType') == 'CUSTOM_COMPONENT'
    }
    if bom_custom_names:
        before = len(output_rows)
        output_rows = [r for r in output_rows if r.get('name') not in bom_custom_names]
        removed = before - len(output_rows)
        if removed:
            conf.logger.info(
                f"  Filtered {removed} item(s) already present as custom components in BOM"
            )

    if not output_rows:
        conf.logger.info("")
        conf.logger.info("No unmatched elements to process after filtering existing custom components.")
        conf.logger.info("Done")
        return

    if conf.use_ui:
        conf.logger.info("")
        conf.logger.info("Fetching license list from Black Duck ...")
        licenses = _fetch_licenses(conf)
        conf.logger.info("Launching UI ...")
        ui = UnmatchedUI(output_rows, licenses, conf.output_file, conf.bd, bom.projver)
        ui.run()
        if ui.export_messages:
            conf.logger.info("")
            conf.logger.info("COMPONENT ACTIONS SUMMARY:")
            for msg in ui.export_messages:
                conf.logger.info(f"  {msg}")
    else:
        try:
            with open(conf.output_file, 'w', newline='', encoding='utf-8') as f:
                writer = csv.DictWriter(f, fieldnames=_OUTPUT_FIELDS)
                writer.writeheader()
                writer.writerows(output_rows)
            conf.logger.info("")
            conf.logger.info(
                f"Output written to '{conf.output_file}' ({len(output_rows)} row(s))"
            )
        except Exception as e:
            conf.logger.error(f"Failed to write output file '{conf.output_file}': {e}")

    conf.logger.info("")
    conf.logger.info("Done")

def _output_uri(uri: str) -> str:
    val = uri.split('#')[0]
    val = (val.replace('%2F', '/').replace('zip:','').
        replace('file://', '').replace('!/', ''))
    return val



if __name__ == '__main__':
    main()
