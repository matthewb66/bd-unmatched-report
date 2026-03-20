# bd-unmatched-report

A tool to identify files that were scanned by a [Black Duck](https://www.blackducksoftware.com/) signature scan but have not been matched to any BOM component.
Operates on projects scanned with '--detect.blackduck.signature.scanner.csv.archive=true'.

Unmatched files can be reviewed interactively via a PyQt6 UI (`--use_ui`) or processed in batch mode.

If '--use_ui' is specified, then project and version can be selected if not provided as options,
and unmatched files not already in the BOM can be managed in the UI, including specifying the license for each.
Custom components will be created (if not already existing) and added to the project version BOM, and the 
output file 'unmatched.csv' created.

If '--use_ui' is not specified, then unmatched entries will be processed and 'unmatched.csv' output file will be created;
the script will stop at this point.

The '--unmatched_csv CSV_FILE' option can be used to create custom components (if required) and add to the project version BOM
from the supplied CSV_FILE.

---

## How it works

1. Identify the project and version to be scanned (UI allows selection)
2. **Download scan CSV data** — follows the `scan-csv-data` link for each signature codelocation, downloads the zip, and extracts all `uri` fields from the enclosed CSV files.
3. **Fetch matched-files** — retrieves all matched-file URIs from the project version's `/matched-files` endpoint (paged, 1 000 per request).
4. **Compute unmatched** — subtracts the matched-file URI set from the scan CSV URI set.
5. **Report** — prints two filtered views of the unmatched URIs:
   - Unmatched files (not inside any archive) with binary extensions 'dll', 'exe', 'sys', 'drv', 'msi' etc.
   - Top-level archives ('jar', 'war', 'ear', 'zip', 'tar', '7z' etc.), deduplicated by filename.
6. **Act** — depending on the mode selected, either write the results to a CSV file, launch an interactive UI, or process a previously saved CSV in batch.

---

## Requirements

- Python 3.10 or later
- A Black Duck instance accessible over HTTPS
- A Black Duck API token with read/write access to the target project and global component manager permissions to create Custom Components
- Black Duck project version scanned with '--detect.blackduck.signature.scanner.csv.archive=true' and a Signature scan

### Dependencies

```
blackduck>=1.1.3
requests
PyQt6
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

### Connection arguments

| Argument | Environment variable | Description |
|---|---|---|
| `--blackduck_url URL` | `BLACKDUCK_URL` | Black Duck server base URL |
| `--blackduck_api_token TOKEN` | `BLACKDUCK_API_TOKEN` | Black Duck API token |
| `--blackduck_trust_cert` | `BLACKDUCK_TRUST_CERT=true` | Disable TLS certificate verification |

CLI arguments take precedence over environment variables.

### Project / version selection

| Argument | Description |
|---|---|
| `-p PROJECT` / `--project PROJECT` | Black Duck project name |
| `-v VERSION` / `--version VERSION` | Black Duck project version name |

- Required when `--use_ui` is **not** specified.
- When `--use_ui` is specified and `--project` or `--version` is omitted, a graphical selection dialog is shown at startup so you can pick the project and/or version interactively.

### Output and mode arguments

| Argument               | Default | Description |
|------------------------|---|---|
| `--output FILE`        | `unmatched.csv` | CSV file to write unmatched entries to (scan mode) |
| `--use_ui`             | off | Launch the interactive UI after the scan completes |
| `--unmatched_csv FILE` | — | Batch mode: read a previously saved CSV and create/add components (cannot be combined with `--use_ui`) |
| `--show_all`      | — | Show all unmatched files and stop |

### Logging arguments

| Argument | Description |
|---|---|
| `--logfile FILE` | Write log output to FILE in addition to stdout |
| `--debug` | Enable debug-level logging |

---

## Modes of operation

### 1. Scan only (default)

Runs the full scan analysis and writes unmatched entries to `--output` (default: `unmatched.csv`). No components are created in Black Duck.

```bash
bd-unmatched-report -p "My Project" -v "1.0"
```

### 2. Interactive UI (`--use_ui`)

Runs the scan analysis and then launches a PyQt6 window listing all unmatched entries. You can:

- Select one or more rows.
- Assign a license from the full Black Duck license catalog (filterable). Rows default to **Unknown License** if no license is assigned.
- Export selected rows to the output CSV **and** create the corresponding custom components in Black Duck, adding them to the project version BOM.

If `--project` or `--version` is not supplied on the command line, a project/version selection dialog is shown before scanning begins.

```bash
bd-unmatched-report --use_ui
bd-unmatched-report --use_ui -p "My Project"
bd-unmatched-report --use_ui -p "My Project" -v "1.0" --output results.csv
```

### 3. Batch CSV (`--unmatched_csv`)

Reads a CSV file produced by a previous scan run (or the interactive UI export) and creates/adds each entry as a custom component in the specified project version BOM — no UI is shown. This is useful for automating BOM population after an offline review of the CSV.

- Items already present in the BOM as custom components are skipped.
- If a custom component with the same name already exists system-wide it is reused rather than duplicated.
- If the existing component's license differs from the license specified in the CSV, the component is still added to the BOM and a warning is printed advising you to update the license manually in the Black Duck UI.
- `--project` and `--version` are required.

```bash
bd-unmatched-report -p "My Project" -v "1.0" --unmatched_csv unmatched.csv
```

---

## CSV format

The output CSV (written by scan mode or the UI export) uses the following columns:

| Column | Description |
|---|---|
| `name` | Filename of the unmatched entry |
| `path` | Full path or archive path of the file |
| `size` | File size in bytes (blank for archive entries) |
| `sha1` | SHA-1 hash (blank for archive entries) |
| `clean_sha1` | Clean SHA-1 hash (blank for archive entries) |
| `license` | License name assigned in the UI, or blank (defaults to **Unknown License** when creating components) |

---

## Component creation behaviour

When creating custom components (UI export or `--unmatched_csv`):

1. The full Black Duck license catalog is fetched and the license name from each row is looked up to obtain the license URL. Rows with no license default to **Unknown License**.
2. A check is made against all existing custom components in the Black Duck instance to avoid creating duplicates.
3. Each component is created as version `1.0` with approval status `UNREVIEWED`.
4. The component version is then added to the project version BOM.
5. If an existing custom component is reused but its current license in Black Duck differs from the requested license, a `WARNING` is logged and you are advised to update the license manually in the Black Duck UI.

A summary of all actions (created, reused, added, failed, warnings) is printed to the console at the end of the run.

---

## Examples

**Scan and write CSV:**
```bash
bd-unmatched-report \
  --blackduck_url https://my-blackduck-server.example.com \
  --blackduck_api_token <token> \
  -p "My Project" -v "1.0"
```

**Interactive UI with project/version selection at startup:**
```bash
export BLACKDUCK_URL=https://my-blackduck-server.example.com
export BLACKDUCK_API_TOKEN=<token>

bd-unmatched-report --use_ui
```

**Interactive UI for a known project, choose version interactively:**
```bash
bd-unmatched-report --use_ui -p "My Project"
```

**Batch-process a previously saved CSV:**
```bash
bd-unmatched-report \
  -p "My Project" -v "1.0" \
  --unmatched_csv unmatched.csv
```

**Trust a self-signed certificate and write a log file:**
```bash
bd-unmatched-report \
  -p "My Project" -v "1.0" \
  --blackduck_trust_cert \
  --logfile unmatched.log
```

---

## License

MIT
