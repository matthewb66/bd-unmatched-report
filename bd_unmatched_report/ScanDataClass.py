import csv
import io
import zipfile

from .ConfigClass import Config

MATCHED_FILES_ACCEPT = 'application/vnd.blackducksoftware.bill-of-materials-6+json'


class ScanData:
    """
    Reports unmatched files for a Black Duck signature scan.

    Flow:
      1. Fetch /codelocations for the project version.
      2. Find entries whose name ends with ' signature'.
      3. For each, follow the 'scan-csv-data' link to download a zip.
      4. Parse all CSV files in the zip and collect their 'uri' fields.
      5. Fetch all matched-files URIs for the project version (paged, limit=1000).
      6. unmatched = scan_csv_uris - matched_uris.

    Public attributes after __init__:
      scan_rows       dict[str,dict] – URI → full CSV row for every scanned file
      scan_uris       set[str]       – all URIs from the scan CSV zip(s)
      matched_uris    set[str]       – all URIs from the matched-files API
      unmatched_uris  list[str]      – sorted URIs present in scan but not matched
    """

    def __init__(self, conf: Config, bd, projver_href: str):
        self.conf = conf
        self.bd = bd
        self.scan_rows: dict[str, dict] = {}
        self.scan_uris: set[str] = set()
        self.matched_uris: set[str] = set()
        self.unmatched_uris: list[str] = []

        # Step 1-4: collect URIs from scan CSV data
        conf.logger.info("Fetching scan CSV data from codelocations ...")
        self.scan_rows = self._get_scan_csv_rows(projver_href)
        self.scan_uris = set(self.scan_rows.keys())
        # conf.logger.info(f"  {len(self.scan_uris)} URI(s) in scan CSV")

        if not self.scan_uris:
            conf.logger.warning("No scan CSV URIs found; cannot compute unmatched files")
            return

        # Step 5: collect matched-files URIs
        conf.logger.info("Fetching matched-files ...")
        self.matched_uris = self._get_matched_uris(projver_href)
        conf.logger.info(f"  {len(self.matched_uris)} matched URI(s)")

        # Step 6: subtract
        self.unmatched_uris = sorted(self.scan_uris - self.matched_uris)
        conf.logger.info(f"  {len(self.unmatched_uris)} unmatched URI(s)")

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    def _get_link_href(self, resource: dict, rel: str):
        for link in resource.get('_meta', {}).get('links', []):
            if link.get('rel') == rel:
                return link.get('href')
        return None

    def _get_scan_csv_rows(self, projver_href: str) -> dict:
        url = f"{projver_href.rstrip('/')}/codelocations?limit=200"
        try:
            headers = {
                'accept': 'application/vnd.blackducksoftware.internal-1+json',
            }
            res = self.bd.get_json(url, headers=headers)
        except Exception as e:
            self.conf.logger.error(f"Error fetching codelocations: {e}")
            return {}

        items = res.get('items', [])
        self.conf.logger.info(f"  Found {len(items)} codelocation(s)")

        all_rows: dict[str, dict] = {}
        for item in items:
            name = item.get('name', '')
            if not name.lower().endswith(' signature'):
                continue
            self.conf.logger.info(f"  Processing signature codelocation: '{name}'")

            csv_href = self._get_link_href(item, 'scan-csv-data')
            if not csv_href:
                self.conf.logger.warning(f"    No 'scan-csv-data' link found for '{name}'")
                continue

            rows = self._download_and_parse_zip(csv_href)
            self.conf.logger.info(f"    {len(rows)} URI(s) extracted from zip")
            all_rows.update(rows)

        return all_rows

    def _download_and_parse_zip(self, url: str) -> dict:
        try:
            resp = self.bd.session.get(url)
            resp.raise_for_status()
        except Exception as e:
            self.conf.logger.error(f"Error downloading scan CSV zip from {url}: {e}")
            return {}

        rows: dict[str, dict] = {}
        try:
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                for filename in zf.namelist():
                    self.conf.logger.debug(f"    Processing zip entry: {filename}")
                    with zf.open(filename) as raw:
                        try:
                            reader = csv.DictReader(
                                io.TextIOWrapper(raw, encoding='utf-8')
                            )
                            for row in reader:
                                uri = row.get('uri', '').strip()
                                if uri:
                                    rows[uri] = dict(row)
                        except Exception as e:
                            self.conf.logger.warning(
                                f"    Could not parse '{filename}' as CSV: {e}"
                            )
        except Exception as e:
            self.conf.logger.error(f"Error reading zip file: {e}")

        return rows

    def _get_matched_uris(self, projver_href: str) -> set:
        base_url = f"{projver_href.rstrip('/')}/matched-files"
        headers = {'accept': MATCHED_FILES_ACCEPT}
        limit = 1000
        offset = 0
        uris: set[str] = set()
        total = None

        while True:
            url = f"{base_url}?limit={limit}&offset={offset}"
            try:
                res = self.bd.get_json(url, headers=headers)
            except Exception as e:
                self.conf.logger.error(
                    f"Error fetching matched-files at offset {offset}: {e}"
                )
                break

            if total is None:
                total = res.get('totalCount', 0)
                self.conf.logger.debug(f"  matched-files totalCount: {total}")

            items = res.get('items', [])
            if not items:
                break

            for item in items:
                uri = item.get('uri', '').strip()
                if uri:
                    uris.add(uri)

            offset += len(items)
            if offset >= total:
                break

        return uris
