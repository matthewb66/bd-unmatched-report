from .BOMClass import BOM
from .ScanDataClass import ScanData
from .ConfigClass import Config
import sys

DIRECT_FILE_EXTS = {'dll', 'zip', 'exe'}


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


def main():
    conf = Config()
    conf.get_cli_args()

    conf.logger.info("BLACK DUCK UNMATCHED FILES REPORT - v1.0")
    conf.logger.info("")

    process(conf)

    sys.exit(0)


def process(conf):
    bom = BOM(conf)
    conf.logger.info(f"Working on project '{conf.bd_project}' version '{conf.bd_version}'")
    conf.logger.info(f"  {bom.complist.count() - bom.complist.count_ignored()} active components")
    conf.logger.info("")

    scan_data = ScanData(conf, bom.bd, bom.projver)
    conf.unmatched_files = scan_data.unmatched_uris

    # --- Report 1: unmatched direct files with dll/zip/exe extension ----------
    direct_of_interest = [
        uri for uri in scan_data.unmatched_uris
        if _is_direct(uri) and _ext(_uri_last_component(uri)) in DIRECT_FILE_EXTS
    ]
    if direct_of_interest:
        conf.logger.info("")
        conf.logger.info(
            f"UNMATCHED FILES (dll/zip/exe, not in archive) ({len(direct_of_interest)}):"
        )
        for uri in direct_of_interest:
            conf.logger.info(f"  {uri.replace('%2F','').replace('file://','')}")

    # --- Report 2: unmatched jar files inside (non-nested) zips ---------------
    def output_uri(uri: str) -> str:
        val = uri.split('#')[0]
        val = val.replace('%2F', '/').replace('zip:file://','')
        return val

    jar_in_zip = {
        output_uri(uri) for uri in scan_data.unmatched_uris
        if _is_single_zip(uri) and _ext(_uri_last_component(uri)) == 'jar'
    }
    if jar_in_zip:
        conf.logger.info("")
        conf.logger.info(
            f"UNMATCHED JAR FILES IN ZIP ARCHIVES ({len(jar_in_zip)}):"
        )
        for uri in jar_in_zip:
            conf.logger.info(f"  {uri}")

    conf.logger.info("")
    conf.logger.info("Done")


if __name__ == '__main__':
    main()
