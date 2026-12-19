import subprocess
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "package/rill-runtime-manager/files/usr/libexec/rill-runtime-manager"


class ConsumerVersions(unittest.TestCase):
    def test_exact_versions_and_package_revisions(self):
        source = BACKEND.read_text()
        function = source[source.index("installed_consumer_compatible() {"):source.index("consumer_manifests_compatible() {")]
        harness = """
path() { echo /dev/null; }
jsonfilter() {
    case "$4" in
        '@.minVersion') echo 1.5.6 ;;
        '@.maxVersionExclusive') echo 1.10.1 ;;
        '@.supportedVersions') echo '["1.5.6","1.9.0","1.10.0"]' ;;
        '@.supportedVersions[*]') printf '%s\\n' 1.5.6 1.9.0 1.10.0 ;;
        *) return 1 ;;
    esac
}
version_gte() { return 0; }
version_lt() { return 0; }
RILL_CHECK_VERSION="$1"
installed_consumer_compatible luci-app-performance-manager-all
"""
        for version in ("1.5.6-8", "1.9.0-r1", "1.10.0-1", "1.10.0", "1.10.0-r1",
                        "1.6.0-r1", "1.9.1", "1.10.0-rc.1", "1.10.1"):
            expected = 3 if version in ("1.6.0-r1", "1.9.1", "1.10.0-rc.1", "1.10.1") else 0
            result = subprocess.run(["sh", "-c", function + harness, "test", version])
            self.assertEqual(result.returncode, expected, version)

    def test_package_comparators_use_native_operators_and_fail_closed(self):
        source = BACKEND.read_text()
        functions = source[source.index("version_gte() {"):source.index("candidate_version() {")]
        harness = """
opkg() {
    [ "$1" = compare-versions ] && [ "$2" = 1.10.0-1 ] || return 1
    case "$3:$4" in '>=:1.5.6'|'<<:1.10.1') return 0 ;; *) return 1 ;; esac
}
RILL_PKGTYPE=ipk
version_gte 1.10.0-1 1.5.6 || exit 1
version_lt 1.10.0-1 1.10.1 || exit 2
RILL_PKGTYPE=apk
apk() { return 1; }
if version_gte 1.10.0-r1 1.5.6; then exit 3; fi
if version_lt 1.10.0-r1 1.10.1; then exit 4; fi
"""
        subprocess.run(["sh", "-c", functions + harness], check=True)
