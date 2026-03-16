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
                version_name = row.get('_version_name', '1.0')
                version_url = row.get('_version_url', '')
                existing_license = row.get('_existing_license', '')
                if not version_url:
                    version_url, existing_license = self._get_version_info(comp_url, version_name)
                if not version_url:
                    # Version doesn't exist yet — create it on the existing component
                    version_url = self._create_component_version(comp_url, version_name, license_url)
                    if version_url:
                        messages.append(
                            f"INFO: created new version '{version_name}' on existing component '{name}'"
                        )
                    else:
                        messages.append(
                            f"FAILED: could not create version '{version_name}' for '{name}'"
                        )
                        continue
                else:
                    messages.append(
                        f"INFO: '{name}' already exists as custom component — reusing version '{version_name}'"
                    )
                if existing_license and existing_license != license_name:
                    messages.append(
                        f"WARNING: '{name}' version '{version_name}' has license '{existing_license}' "
                        f"in Black Duck but '{license_name}' was requested — "
                        f"update the license manually in the Black Duck UI"
                    )
            else:
                new_version_name = row.get('_version_name', '1.0') or '1.0'
                payload: dict = {
                    'name': name,
                    'approvalStatus': 'UNREVIEWED',
                    'version': {'versionName': new_version_name},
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
                version_url, _ = self._get_version_info(comp_url, new_version_name)
                messages.append(f"INFO: created new component '{name}' version '{new_version_name}'")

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

    def fetch_component_versions(self, components: dict[str, str]) -> dict[str, list[dict]]:
        """
        Given {name: comp_href}, return {name: [{name, href, license}, ...]} where
        the list contains all available versions in API-returned order.
        Components that cannot be fetched are mapped to an empty list.
        """
        result: dict[str, list[dict]] = {}
        for name, comp_href in components.items():
            url = f"{self._abs_url(comp_href)}/versions"
            try:
                resp = self._bd.session.get(url, headers={'Accept': _COMPONENT_CT})
                resp.raise_for_status()
                versions = []
                for ver in resp.json().get('items', []):
                    ver_name = ver.get('versionName', '')
                    ver_href = ver.get('_meta', {}).get('href', '')
                    license_display = ver.get('license', {}).get('licenseDisplay', '')
                    if ver_name and ver_href:
                        versions.append({'name': ver_name, 'href': ver_href, 'license': license_display})
                result[name] = versions
            except Exception as e:
                print(f"WARNING: error fetching versions for component '{name}': {e}", file=sys.stderr)
                result[name] = []
        return result

    def _create_component_version(self, comp_url: str, version_name: str, license_url: str) -> str:
        """POST a new version to an existing component. Returns the version href, or '' on failure."""
        payload: dict = {'versionName': version_name}
        if license_url:
            payload['license'] = {'license': license_url}
        try:
            resp = self._bd.session.post(
                f"{comp_url}/versions",
                json=payload,
                headers={'Content-Type': _COMPONENT_CT},
            )
            resp.raise_for_status()
            location = resp.headers.get('Location', '')
            if location:
                return self._abs_url(location)
            # Fall back to lookup if no Location header returned
            href, _ = self._get_version_info(comp_url, version_name)
            return href
        except Exception as e:
            print(f"WARNING: error creating version '{version_name}' on {comp_url}: {e}", file=sys.stderr)
        return ''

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
