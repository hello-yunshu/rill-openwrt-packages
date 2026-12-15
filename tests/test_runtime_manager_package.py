import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "package/rill-runtime-manager/files/usr/libexec/rill-runtime-manager"
PACKAGE = ROOT / "package/rill-runtime-manager"

# OpenWrt 24.10 opkg accepts <= < > >= = << >>, not ge/lt.  Keep this
# comparator deliberately strict so a regression to the long operator names
# fails instead of inheriting the mock's former unconditional `exit 0`.
OPKG_COMPARE_STUB = r"""#!/usr/bin/env python3
import operator
import re
import sys


def version_key(value):
    upstream, separator, revision = value.rpartition("-")
    if not separator:
        upstream, revision = value, ""

    def parts(text):
        return tuple(
            (0, int(piece)) if piece.isdigit() else (1, piece)
            for piece in re.split(r"(\d+)", text)
            if piece
        )

    return parts(upstream), parts(revision)


def main(argv):
    if len(argv) != 3:
        print("usage: opkg compare-versions <v1> <op> <v2>", file=sys.stderr)
        return 1
    left_value, op, right_value = argv
    operations = {
        ">=": operator.ge,
        "<<": operator.lt,
        "<=": operator.le,
        "<": operator.lt,
        ">": operator.gt,
        ">>": operator.gt,
        "=": operator.eq,
    }
    if op not in operations:
        print(f"pkg_version_satisfied: Unknown operator: {op}.", file=sys.stderr)
        return 1
    left = version_key(left_value)
    right = version_key(right_value)
    return 0 if operations[op](left, right) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
"""


class RuntimeManagerPackageTests(unittest.TestCase):
    def invoke(
        self,
        method,
        *args,
        arch="x86_64",
        configure_ipk_feed=False,
        key_filename=None,
        installed_package="",
        installed_packages="",
        update_packages="",
        legacy_source=False,
        available_version="1.5.6-r7",
        ipk_status="install user installed",
        release="24.10.8",
        runtime_binary_exists=False,
        supports_apk_list_installed=True,
        call_function=False,
    ):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "etc").mkdir()
            (root / "var/lock").mkdir(parents=True)
            (root / "etc/openwrt_release").write_text(
                f'DISTRIB_RELEASE="{release}"\nDISTRIB_ARCH="{arch}"\n'
            )
            if runtime_binary_exists:
                runtime = root / "usr/bin/rill-runtime"
                runtime.parent.mkdir(parents=True)
                runtime.write_text("test runtime\n")
                runtime.chmod(0o755)
            if configure_ipk_feed:
                (root / "etc/opkg/keys").mkdir(parents=True)
                (root / "etc/opkg/customfeeds.conf").write_text(
                    "src/gz yun-openwrt "
                    "https://hello-yunshu.github.io/yun-openwrt-packages/24.10.8/x86_64/\n"
                    + (
                        "src/gz rill https://hello-yunshu.github.io/rill-openwrt-packages/preview/24.10.8/x86_64/\n"
                        if legacy_source
                        else ""
                    )
                )
                (root / "etc/opkg.conf").write_text("option check_signature\n")
                (root / "etc/opkg/keys" / key_filename).write_text("test public key\n")
            if release == "25.12.6":
                repositories = root / "etc/apk/repositories.d"
                repositories.mkdir(parents=True)
                (repositories / "yun.list").write_text(
                    "https://hello-yunshu.github.io/yun-openwrt-packages/25.12.6/"
                    f"{arch}/packages.adb\n"
                )
                keys = root / "etc/apk/keys"
                keys.mkdir(parents=True)
                (keys / "yun-feed.rsa.pub").write_text("test public key\n")
            bindir = root / "bin"
            bindir.mkdir()
            opkg = bindir / "opkg"
            opkg.write_text(
                "#!/bin/sh\n"
                "case \"$1\" in\n"
                "  status)\n"
                "    case \" ${TEST_INSTALLED_PACKAGES:-${TEST_INSTALLED_PACKAGE:-}} \" in *\" $2 \"*) printf 'Status: %s\\n' \"${TEST_IPK_STATUS:-install user installed}\"; exit 0;; esac\n"
                "    exit 1;;\n"
                "  list-installed)\n"
                "    case \" ${TEST_INSTALLED_PACKAGES:-${TEST_INSTALLED_PACKAGE:-}} \" in *\" $2 \"*) printf '%s - %s\\n' \"$2\" \"${TEST_CURRENT_VERSION:-1.5.6-r7}\"; exit 0;; esac\n"
                "    exit 0;;\n"
                "  list-upgradable)\n"
                "    case \" ${TEST_UPDATE_PACKAGES:-} \" in *\" $2 \"*) printf '%s - 1.0\\n' \"$2\";; esac; exit 0;;\n"
                "  list) if [ -n \"${TEST_CANDIDATE_VERSION:-}\" ]; then printf '%s - %s\\n' \"$2\" \"$TEST_CANDIDATE_VERSION\"; fi; exit 0;;\n"
                "  compare-versions)\n"
                "    shift\n"
                "    \"$TEST_OPKG_COMPARE_HELPER\" \"$@\"\n"
                "    _rc=$?\n"
                "    printf '%s rc=%s\\n' \"$*\" \"$_rc\" >> \"$TEST_OPKG_COMPARE_LOG\"\n"
                "    exit \"$_rc\";;\n"
                "  install) printf '%s\\n' \"$*\" >> \"${TEST_OPKG_LOG:-/dev/null}\"; exit 0;;\n"
                "  *) exit 0;;\n"
                "esac\n"
            )
            opkg.chmod(0o755)
            compare_helper = bindir / "opkg-version-compare.py"
            compare_helper.write_text(OPKG_COMPARE_STUB)
            compare_helper.chmod(0o755)
            if configure_ipk_feed:
                usign = bindir / "usign"
                usign.write_text("#!/bin/sh\nprintf 'e58db45ab792599d\\n'\n")
                usign.chmod(0o755)
            if release == "25.12.6":
                apk = bindir / "apk"
                apk.write_text(
                    "#!/bin/sh\n"
                    "printf '%s\\n' \"$*\" >> \"${TEST_APK_ARGS_LOG:-/dev/null}\"\n"
                    "case \"$1\" in\n"
                    "  info)\n"
                    "    if [ \"$2\" = -e ]; then\n"
                    "      case \" ${TEST_INSTALLED_PACKAGE:-} \" in *\" $3 \"*) exit 0;; esac\n"
                "      case \" ${TEST_INSTALLED_PACKAGES:-} \" in *\" $3 \"*) exit 0;; esac\n"
                    "      exit 1\n"
                    # apk 3.x prints the package description for `info -v`; the
                    # installed record from `list -I` carries <name>-<version>.
                    "    elif [ \"$2\" = -v ]; then printf '%s: Generic test package description.\\n' \"$3\"; exit 0\n"
                    "    elif [ \"$2\" = -p ]; then exit 0\n"
                    "    else printf '%s-%s description:\\n' \"$2\" \"${TEST_CURRENT_VERSION:-1.5.6-r7}\"; exit 0; fi;;\n"
                    "  list)\n"
                    "    if [ \"$2\" = -I ]; then\n"
                    "      [ \"${TEST_APK_LIST_INSTALLED:-1}\" = 1 ] || exit 1\n"
                    "      case \" ${TEST_INSTALLED_PACKAGES:-${TEST_INSTALLED_PACKAGE:-}} \" in *\" $3 \"*) printf '%s-%s x86_64 {test} (MIT) [installed]\\n' \"$3\" \"${TEST_CURRENT_VERSION:-1.5.6-r7}\";; esac\n"
                    "      exit 0\n"
                    "    elif [ \"$2\" = -u ]; then\n"
                    "      case \" ${TEST_UPDATE_PACKAGES:-} \" in *\" $3 \"*) printf '%s-2.0.0-r0 x86_64 {test} (MIT) [upgradable from: 1.0.0-r0]\\n' \"$3\";; esac\n"
                    "    elif [ \"$2\" = -a ] && [ -n \"${TEST_CANDIDATE_VERSION:-}\" ]; then\n"
                    "      printf '%s-%s x86_64 {test} (MIT)\\n' \"$3\" \"$TEST_CANDIDATE_VERSION\"\n"
                    "    fi; exit 0;;\n"
                    "  add|upgrade) printf '%s\\n' \"$*\" >> \"${TEST_APK_LOG:-/dev/null}\"; exit 0;;\n"
                    "  update|fix) exit 0;;\n"
                    "  version) [ \"$2\" = -t ] && { [ \"$3\" = \"$4\" ] && echo '=' || echo '>'; }; exit 0;;\n"
                    "  *) exit 0;;\n"
                    "esac\n"
                )
                apk.chmod(0o755)
            env = os.environ.copy()
            env.update(
                RILL_MANAGER_TEST_ROOT=str(root),
                RILL_MANAGER_TESTING="1",
                TEST_INSTALLED_PACKAGE=installed_package,
                TEST_INSTALLED_PACKAGES=installed_packages,
                TEST_UPDATE_PACKAGES=update_packages,
                TEST_CURRENT_VERSION="1.5.6-r7",
                TEST_IPK_STATUS=ipk_status,
                TEST_CANDIDATE_VERSION=available_version,
                TEST_OPKG_LOG=str(root / "opkg.log"),
                TEST_OPKG_COMPARE_HELPER=str(compare_helper),
                TEST_OPKG_COMPARE_LOG=str(root / "opkg-compare.log"),
                TEST_APK_LOG=str(root / "apk.log"),
                TEST_APK_ARGS_LOG=str(root / "apk-args.log"),
                TEST_APK_LIST_INSTALLED="1" if supports_apk_list_installed else "0",
                PATH=f"{bindir}:{env['PATH']}",
            )
            if call_function:
                dispatch = '\ncase "${1:-}" in\n'
                source = BACKEND.read_text()
                self.assertEqual(source.count(dispatch), 1)
                function_backend = root / "function-backend.sh"
                function_backend.write_text(source.split(dispatch, 1)[0] + "\n")
                command = [
                    "/bin/sh",
                    "-c",
                    '. "$1"; read_platform; shift; "$@"',
                    "sh",
                    str(function_backend),
                    method,
                    *args,
                ]
            else:
                command = [str(BACKEND), method, *args]
            result = subprocess.run(
                command,
                text=True,
                capture_output=True,
                env=env,
                check=False,
            )
            parsed = {} if call_function else json.loads(result.stdout)
            opkg_log = root / "opkg.log"
            if opkg_log.exists():
                parsed["_testOpkgLog"] = opkg_log.read_text()
            compare_log = root / "opkg-compare.log"
            if compare_log.exists():
                parsed["_testOpkgCompareLog"] = compare_log.read_text()
            apk_log = root / "apk.log"
            if apk_log.exists():
                parsed["_testApkLog"] = apk_log.read_text()
            apk_args_log = root / "apk-args.log"
            if apk_args_log.exists():
                parsed["_testApkArgsLog"] = apk_args_log.read_text()
            return result, parsed, root

    def test_package_is_noarch_and_never_owns_runtime_binary(self):
        makefile = (PACKAGE / "Makefile").read_text()
        package_definition = makefile.split("define Package/rill-runtime-manager\n", 1)[1].split("endef", 1)[0]
        install = makefile.split("define Package/rill-runtime-manager/install", 1)[1]
        self.assertIn("PKGARCH:=all", package_definition)
        self.assertIn("+rpcd", package_definition)
        self.assertRegex(makefile, r"define Build/Compile\s+:\s*endef")
        self.assertNotIn("/usr/bin/rill-runtime", install)
        self.assertNotIn("/usr/bin/rill-runtime", str(PACKAGE / "files"))

    def test_postinst_reloads_rpcd_only_on_live_system(self):
        makefile = (PACKAGE / "Makefile").read_text()
        self.assertIn("define Package/rill-runtime-manager/postinst", makefile)
        postinst = makefile.split("define Package/rill-runtime-manager/postinst", 1)[1].split("endef", 1)[0]
        self.assertIn('[ -n "$${IPKG_INSTROOT}" ] || /etc/init.d/rpcd reload', postinst)

    def test_stable_preinstall_refuses_unowned_runtime_binary_and_conflicts_with_legacy(self):
        makefile = (ROOT / "package/rill-runtime/Makefile").read_text()
        self.assertIn("define Package/rill-runtime/preinst", makefile)
        self.assertIn("/usr/bin/rill-runtime", makefile)
        self.assertIn("PKG_UPGRADE", makefile)
        self.assertIn("opkg status rill-runtime", makefile)
        self.assertIn("apk info -e rill-runtime", makefile)
        self.assertIn("rill-runtime-preview", makefile)
        self.assertIn("refusing to overwrite", makefile)

    def test_status_reports_missing_configured_feed(self):
        result, payload, _ = self.invoke("status")
        self.assertEqual(result.returncode, 0)
        self.assertEqual(payload["errorCode"], "feed-not-configured")
        self.assertFalse(payload["feedReady"])
        self.assertTrue(payload["supported"])
        self.assertTrue(payload["helperAvailable"])
        self.assertFalse(payload["clientUpdateAvailable"])
        self.assertEqual(payload["runtimeUpdateAvailable"], payload["updateAvailable"])

    def test_status_exposes_pm_cfi_update_alias_contract(self):
        result, payload, _ = self.invoke(
            "status",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            installed_package="luci-app-performance-manager-all",
            update_packages="luci-app-performance-manager-all",
        )
        self.assertEqual(result.returncode, 0)
        for field in (
            "ok",
            "supported",
            "release",
            "architecture",
            "pkgtype",
            "installed",
            "channel",
            "version",
            "compatible",
            "updateAvailable",
            "runtimeUpdateAvailable",
            "clientUpdateAvailable",
            "cfiUpdateAvailable",
            "pmUpdateAvailable",
            "helperAvailable",
            "busy",
            "message",
            "errorCode",
        ):
            self.assertIn(field, payload)
        self.assertTrue(payload["helperAvailable"])
        self.assertTrue(payload["clientUpdateAvailable"])
        self.assertFalse(payload["cfiUpdateAvailable"])
        self.assertTrue(payload["pmUpdateAvailable"])
        self.assertEqual(payload["runtimeUpdateAvailable"], payload["updateAvailable"])

    def test_ipk_trust_key_uses_opkg_key_id_filename(self):
        correct, payload, _ = self.invoke(
            "status", configure_ipk_feed=True, key_filename="e58db45ab792599d"
        )
        self.assertEqual(correct.returncode, 0)
        self.assertTrue(payload["feedReady"])
        self.assertNotEqual(payload["errorCode"], "trust-key-missing")

        wrong, payload, _ = self.invoke(
            "status", configure_ipk_feed=True, key_filename="yun-openwrt-feed-usign.pub"
        )
        self.assertEqual(wrong.returncode, 0)
        self.assertFalse(payload["feedReady"])
        self.assertEqual(payload["errorCode"], "trust-key-missing")

    def test_legacy_rill_feed_blocks_unified_manager_actions(self):
        status, payload, _ = self.invoke(
            "status",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            legacy_source=True,
        )
        self.assertTrue(payload["feedReady"])
        self.assertEqual(payload["errorCode"], "legacy-feed-configured")

        action, payload, _ = self.invoke(
            "install",
            "rill-runtime",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            legacy_source=True,
        )
        self.assertNotEqual(action.returncode, 0)
        self.assertEqual(payload["errorCode"], "legacy-feed-configured")

    def test_legacy_preview_is_detected_and_never_replaced_implicitly(self):
        status, payload, _ = self.invoke(
            "status", configure_ipk_feed=True, key_filename="e58db45ab792599d",
            installed_package="rill-runtime-preview", runtime_binary_exists=True,
        )
        self.assertEqual(status.returncode, 0)
        self.assertTrue(payload["installed"])
        self.assertEqual(payload["channel"], "legacy-preview")
        self.assertEqual(payload["errorCode"], "legacy-runtime-migration-required")
        self.assertFalse(payload["updateAvailable"])

        for action in ("install", "update"):
            refused, payload, _ = self.invoke(
                action, "rill-runtime", configure_ipk_feed=True,
                key_filename="e58db45ab792599d",
                installed_package="rill-runtime-preview", runtime_binary_exists=True,
            )
            self.assertNotEqual(refused.returncode, 0)
            self.assertEqual(payload["errorCode"], "legacy-runtime-migration-required")
            self.assertNotIn("_testOpkgLog", payload)

    def test_legacy_preview_migration_state_blocks_consumer_management(self):
        result, payload, _ = self.invoke(
            "status",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            installed_packages="rill-runtime-preview luci-app-cloudflare-ip",
        )
        self.assertEqual(result.returncode, 0)
        self.assertFalse(payload["repairAvailable"])
        self.assertEqual(payload["channel"], "legacy-preview")
        self.assertEqual(payload["errorCode"], "legacy-runtime-migration-required")

    def test_apk_update_detection_uses_real_upgradable_annotation(self):
        result, payload, _ = self.invoke(
            "status",
            release="25.12.6",
            installed_package="luci-app-cloudflare-ip",
            update_packages="luci-app-cloudflare-ip",
        )
        self.assertEqual(result.returncode, 0)
        self.assertTrue(payload["feedReady"])
        self.assertTrue(payload["cfiUpdateAvailable"])
        self.assertFalse(payload["pmUpdateAvailable"])

    def test_apk3_version_is_read_from_the_installed_record(self):
        """apk 3.x prints the package description for `apk info -v`, so the
        Runtime version must come from the installed `list -I` record."""
        result, payload, _ = self.invoke(
            "status",
            release="25.12.6",
            installed_packages="rill-runtime",
            runtime_binary_exists=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["version"], "1.5.6-r7")
        self.assertNotIn("Generic test package description", payload["version"])
        apk_args = payload["_testApkArgsLog"]
        self.assertIn("list -I rill-runtime", apk_args)
        self.assertNotIn("info -v", apk_args)

    def test_apk_version_falls_back_without_list_installed_support(self):
        result, payload, _ = self.invoke(
            "status",
            release="25.12.6",
            installed_packages="rill-runtime",
            runtime_binary_exists=True,
            supports_apk_list_installed=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(payload["version"], "1.5.6-r7")
        apk_args = payload["_testApkArgsLog"]
        self.assertIn("list -I rill-runtime", apk_args)
        self.assertRegex(apk_args, r"(?m)^info rill-runtime$")
        self.assertNotIn("info -v", apk_args)

    def test_consumer_update_pins_installed_runtime_on_ipk(self):
        result, payload, _ = self.invoke(
            "update",
            "luci-app-performance-manager-all",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            installed_packages="rill-runtime luci-app-performance-manager-all",
            update_packages="rill-runtime luci-app-performance-manager-all",
            runtime_binary_exists=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "install luci-app-performance-manager-all rill-runtime=1.5.6-r7",
            payload["_testOpkgLog"],
        )
        self.assertEqual(payload["runtimeUpdateAvailable"], payload["updateAvailable"])

    def test_consumer_update_pins_installed_runtime_on_apk(self):
        result, payload, _ = self.invoke(
            "update",
            "luci-app-cloudflare-ip",
            release="25.12.6",
            installed_packages="rill-runtime luci-app-cloudflare-ip",
            update_packages="rill-runtime luci-app-cloudflare-ip",
            runtime_binary_exists=True,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(
            "upgrade luci-app-cloudflare-ip rill-runtime=1.5.6-r7",
            payload["_testApkLog"],
        )

    def test_consumer_update_without_runtime_fails_before_resolving_dependencies(self):
        result, payload, _ = self.invoke(
            "update",
            "luci-app-performance-manager-all",
            configure_ipk_feed=True,
            key_filename="e58db45ab792599d",
            installed_package="luci-app-performance-manager-all",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload["errorCode"], "runtime-not-installed")
        self.assertNotIn("_testOpkgLog", payload)

    def test_ipk_version_functions_use_supported_opkg_operators(self):
        cases = (
            ("version_gte", "1.5.6-r8", "1.5.6", ">=", 0),
            ("version_lt", "1.5.6-r8", "1.5.7", "<<", 0),
            ("version_gte", "1.5.5", "1.5.6", ">=", 1),
            ("version_lt", "1.5.7", "1.5.7", "<<", 1),
        )
        for function, candidate, other, operator, expected_rc in cases:
            with self.subTest(function=function, candidate=candidate, other=other):
                result, payload, _ = self.invoke(
                    function, candidate, other, call_function=True
                )
                self.assertEqual(result.returncode, expected_rc, result.stderr)
                self.assertEqual(
                    payload["_testOpkgCompareLog"].strip(),
                    f"{candidate} {operator} {other} rc={expected_rc}",
                )

    def test_ipk_package_installed_requires_install_status_field(self):
        cases = (
            ("deinstall user installed", False),
            ("install user installed", True),
            ("install ok installed", True),
        )
        for status, expected_installed in cases:
            with self.subTest(status=status):
                result, _, _ = self.invoke(
                    "package_installed",
                    "luci-app-performance-manager-all",
                    installed_package="luci-app-performance-manager-all",
                    ipk_status=status,
                    call_function=True,
                )
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.returncode == 0, expected_installed)

    def test_apk_package_installed_behavior_is_unchanged(self):
        for installed_package, expected_installed in (("rill-runtime", True), ("", False)):
            with self.subTest(installed_package=installed_package):
                result, _, _ = self.invoke(
                    "package_installed",
                    "rill-runtime",
                    release="25.12.6",
                    installed_package=installed_package,
                    call_function=True,
                )
                self.assertEqual(result.stderr, "")
                self.assertEqual(result.returncode == 0, expected_installed)

    def test_unknown_package_is_rejected_before_package_manager(self):
        result, payload, _ = self.invoke("install", "busybox")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(payload["errorCode"], "package-not-allowed")

    def test_runtime_is_not_supported_on_helper_only_architecture(self):
        result, payload, _ = self.invoke("status", arch="mipsel_24kc")
        self.assertFalse(payload["supported"])
        self.assertEqual(payload["errorCode"], "runtime-unsupported-architecture")


if __name__ == "__main__":
    unittest.main()
