import sys

_COMPONENT_CT = 'application/vnd.blackducksoftware.component-detail-4+json'
_BOM_CT       = 'application/vnd.blackducksoftware.bill-of-materials-6+json'


class BDComponentManager:
    """
    Creates custom Black Duck components and adds them to a project version BOM.
    Shared by the interactive UI (UIClass) and the batch CSV path (main.py).
    """

    def __init__(self, bd, proj_id: str, ver_id: str, licenses: dict[str, str]):
        self._bd = bd
        self._proj_id = proj_id
        self._ver_id = ver_id
        self._licenses = licenses  # {name: href}

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def create_and_add_components(self, rows: list[dict]) -> list[str]:
        """
        For each row (requires 'name'; uses 'license' if present), create or
        reuse a custom component then add it to the BOM.
        Returns a list of human-readable status message strings.
        """
        messages = []

        if not self._proj_id or not self._ver_id:
            messages.append("ERROR: Could not determine project/version IDs — skipping BOM addition.")
            return messages

        bom_url = (
            f"{self._bd.base_url.rstrip('/')}/api/projects"
            f"/{self._proj_id}/versions/{self._ver_id}/components"
        )

        existing_custom = self.fetch_existing_custom_components()

        for row in rows:
            name = row.get('name', 'Unknown')
            license_name = row.get('license', '') or 'Unknown License'
            license_url = self._licenses.get(license_name, '')

            # Step 1: reuse or create custom component; resolve version URL
            version_url = ''
            if name in existing_custom:
                comp_url = self._abs_url(existing_custom[name])
                messages.append(f"INFO: '{name}' already exists as custom component — reusing")
                version_url, existing_license = self._get_version_info(comp_url, '1.0')
                if version_url and existing_license and existing_license != license_name:
                    messages.append(
                        f"WARNING: '{name}' has license '{existing_license}' in Black Duck "
                        f"but '{license_name}' was requested — "
                        f"update the license manually in the Black Duck UI"
                    )
            else:
                payload: dict = {
                    'name': name,
                    'approvalStatus': 'UNREVIEWED',
                    'version': {'versionName': '1.0'},
                }
                if license_url:
                    payload['version']['license'] = {'license': license_url}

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
                version_url, _ = self._get_version_info(comp_url, '1.0')

            # Step 2: verify version URL was resolved
            if not version_url:
                messages.append(
                    f"FAILED: could not resolve version URL for component '{name}' ({comp_url})"
                )
                continue

            # Step 3: add to BOM
            try:
                resp = self._bd.session.post(
                    bom_url,
                    json={'component': version_url},
                    headers={'Content-Type': _BOM_CT},
                )
                resp.raise_for_status()
                messages.append(f"OK: '{name}' added to BOM")
            except Exception as e:
                messages.append(f"FAILED to add '{name}' to BOM: {e}")

        return messages

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    def _abs_url(self, url: str) -> str:
        if url.startswith('/'):
            return f"{self._bd.base_url.rstrip('/')}{url}"
        return url

    def fetch_existing_custom_components(self) -> dict[str, str]:
        """Return {name: component_href} for all custom components in the system."""
        base = f"{self._bd.base_url.rstrip('/')}/api/components"
        params = "filter=componentSource%3Acustom&limit=1000"
        headers = {'Accept': 'application/vnd.blackducksoftware.internal-1+json'}
        result: dict[str, str] = {}
        offset = 0
        total = None

        while True:
            try:
                resp = self._bd.session.get(
                    f"{base}?{params}&offset={offset}", headers=headers
                )
                resp.raise_for_status()
                data = resp.json()
            except Exception as e:
                print(f"WARNING: error fetching custom components at offset {offset}: {e}",
                      file=sys.stderr)
                break

            if total is None:
                total = data.get('totalCount', 0)

            items = data.get('items', [])
            if not items:
                break

            for item in items:
                name = item.get('name', '')
                href = item.get('_meta', {}).get('href', '')
                if name and href:
                    result[name] = href

            offset += len(items)
            if offset >= total:
                break

        return result

    def _get_version_info(self, comp_url: str, version_name: str) -> tuple[str, str]:
        """
        GET {comp_url}/versions and return (href, license_display_name) for the
        version matching version_name, or ('', '') if not found.
        """
        try:
            resp = self._bd.session.get(
                f"{comp_url}/versions",
                headers={'Accept': _COMPONENT_CT},
            )
            resp.raise_for_status()
            for ver in resp.json().get('items', []):
                if ver.get('versionName') == version_name:
                    href = ver.get('_meta', {}).get('href', '')
                    license_display = ver.get('license', {}).get('licenseDisplay', '')
                    return href, license_display
        except Exception as e:
            print(f"WARNING: error fetching versions for {comp_url}: {e}", file=sys.stderr)
        return '', ''
