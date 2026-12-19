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
