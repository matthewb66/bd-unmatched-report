# bd-unmatched-report

A tool to identify files that were scanned by a [Black Duck](https://www.blackducksoftware.com/) signature scan but have not been matched to any BOM component.

---

## How it works

1. **Locate the signature codelocation** — fetches the project version's `/codelocations` endpoint and finds entries whose name ends with ` signature`.
2. **Download scan CSV data** — follows the `scan-csv-data` link for each signature codelocation, downloads the zip, and extracts all `uri` fields from the enclosed CSV files.
3. **Fetch matched-files** — retrieves all matched-file URIs from the project version's `/matched-files` endpoint (paged, 1 000 per request).
4. **Compute unmatched** — subtracts the matched-file URI set from the scan CSV URI set.
5. **Report** — prints two filtered views of the unmatched URIs:
   - Files sitting directly on disk (not inside any archive) with extensions `dll`, `zip`, or `exe`.
   - JAR files found inside a single (non-nested) ZIP archive.

---

## Requirements

- Python 3.10 or later
- A Black Duck instance accessible over HTTPS
- A Black Duck API token with read access to the target project

### Dependencies

```
blackduck>=1.1.3
requests
aiohttp
asyncio
```

Install:

```bash
pip install .
```

---

## Usage

```
bd-unmatched-report [options]
```

### Required arguments

| Argument | Environment variable | Description |
|---|---|---|
| `--blackduck_url URL` | `BLACKDUCK_URL` | Black Duck server base URL |
| `--blackduck_api_token TOKEN` | `BLACKDUCK_API_TOKEN` | Black Duck API token |
| `-p PROJECT` / `--project PROJECT` | — | Black Duck project name |
| `-v VERSION` / `--version VERSION` | — | Black Duck project version name |

CLI arguments take precedence over environment variables.

### Optional arguments

| Argument | Description |
|---|---|
| `--blackduck_trust_cert` | Disable TLS certificate verification (also set via `BLACKDUCK_TRUST_CERT=true`) |
| `--logfile FILE` | Write log output to FILE in addition to stdout |
| `--debug` | Enable debug-level logging |

---

## Examples

**Basic run using CLI arguments:**
```bash
bd-unmatched-report \
  --blackduck_url https://my-blackduck-server.example.com \
  --blackduck_api_token <token> \
  -p "My Project" \
  -v "1.0"
```

**Using environment variables:**
```bash
export BLACKDUCK_URL=https://my-blackduck-server.example.com
export BLACKDUCK_API_TOKEN=<token>

bd-unmatched-report -p "My Project" -v "1.0"
```

**Trust a self-signed certificate and write a log file:**
```bash
bd-unmatched-report \
  -p "My Project" \
  -v "1.0" \
  --blackduck_trust_cert \
  --logfile unmatched.log
```

**Enable debug logging:**
```bash
bd-unmatched-report -p "My Project" -v "1.0" --debug
```

---

## Output

Progress is logged to stdout (and optionally to `--logfile`). At the end of a successful run the tool prints two report sections (when matches are found):

```
UNMATCHED FILES (dll/zip/exe, not in archive) (3):
  /opt/scans/myproject/installer.exe
  /opt/scans/myproject/runtime.dll
  /opt/scans/myproject/dist.zip

UNMATCHED JAR FILES IN ZIP ARCHIVES (2):
  /opt/scans/myproject/libs.zip!/commons-lang3-3.12.jar
  /opt/scans/myproject/libs.zip!/log4j-core-2.17.jar
```

If no unmatched files of a given type are found, that section is omitted.

---

## License

MIT
