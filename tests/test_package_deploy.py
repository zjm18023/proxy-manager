import argparse
import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

from scripts import package_deploy


def image_file(path: Path, tag="proxy-manager:1.2.3", system="linux", architecture="amd64"):
    config = json.dumps({"os": system, "architecture": architecture}).encode()
    manifest = [{"Config": "config.json", "RepoTags": [tag], "Layers": ["layer.tar"]}]
    with tarfile.open(path, "w") as archive:
        for name, data in (
            ("manifest.json", json.dumps(manifest).encode()),
            ("config.json", config), ("layer.tar", b"test-layer"),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return path


class PackageDeployTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.project = Path(temporary.name)
        for name in (
            "Dockerfile", ".dockerignore", "requirements.txt", "run.py", "THIRD_PARTY_NOTICES.md",
            "DEPLOY.md", "scripts/package_deploy.py", "proxy_manager/app.py", "static/index.html",
            "third_party/Mihomo-LICENSE.txt", "deploy/compose.yaml", "deploy/deploy.env.example",
        ):
            source = package_deploy.ROOT / name
            target = self.project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
        for name in (".env", "data/state.json", "deploy/.env", "bin/mihomo.exe"):
            target = self.project / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("private", encoding="utf-8")
        replacement = patch.object(package_deploy, "ROOT", self.project)
        replacement.start()
        self.addCleanup(replacement.stop)

    def test_version_must_be_explicit_release_number(self):
        for version in ("", "latest", "local", "../1.0.0", "1.0", "01.0.0", "1.0.0.01", "1.0.0.1.2"):
            with self.subTest(version=version), self.assertRaises(argparse.ArgumentTypeError):
                package_deploy.version_number(version)

    def test_four_part_release_version(self):
        self.assertEqual(package_deploy.version_number("1.0.0.1"), "1.0.0.1")
        image = image_file(self.project / "image.tar", tag="proxy-manager:1.0.0.1")
        target = package_deploy.package("1.0.0.1", image)
        self.assertEqual(target.name, "proxy-manager-1.0.0.1-linux-amd64.zip")
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(archive.read("VERSION"), b"1.0.0.1\n")
            self.assertIn(b"APP_VERSION=1.0.0.1\n", archive.read(".env.example"))
            self.assertEqual(json.loads(archive.read("BUILD_INFO.json"))["image"], "proxy-manager:1.0.0.1")

    def test_cli_requires_version(self):
        result = subprocess.run(
            [sys.executable, str(self.project / "scripts" / "package_deploy.py")],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 2)
        self.assertIn("--version", result.stderr)
        self.assertFalse((self.project / "dist").exists())

    def test_image_cannot_be_renamed_to_another_version(self):
        image = image_file(self.project / "renamed-1.2.4.tar")
        with self.assertRaisesRegex(ValueError, "proxy-manager:1.2.4"):
            package_deploy.package("1.2.4", image)
        self.assertFalse((self.project / "dist" / "1.2.4").exists())

    def test_windows_image_is_rejected(self):
        image = image_file(self.project / "windows.tar", system="windows")
        with self.assertRaisesRegex(ValueError, "Linux"):
            package_deploy.package("1.2.3", image)

    def test_release_versions_checksums_privacy_and_duplicate_protection(self):
        image = image_file(self.project / "image.tar")
        target = package_deploy.package("1.2.3", image)
        self.assertEqual(target.name, "proxy-manager-1.2.3-linux-amd64.zip")
        self.assertEqual(target.parent.name, "1.2.3")
        self.assertEqual(target.with_suffix(".zip.sha256").read_text().split()[0], package_deploy.checksum(target))
        with zipfile.ZipFile(target) as archive:
            self.assertEqual(archive.read("VERSION"), b"1.2.3\n")
            self.assertIn(b"APP_VERSION=1.2.3\n", archive.read(".env.example"))
            self.assertIn(b"${APP_VERSION:?", archive.read("compose.yaml"))
            self.assertNotIn(b"build:", archive.read("compose.yaml"))
            self.assertEqual(json.loads(archive.read("BUILD_INFO.json"))["image"], "proxy-manager:1.2.3")
            for line in archive.read("SHA256SUMS").decode().splitlines():
                digest, name = line.split("  ", 1)
                self.assertEqual(hashlib.sha256(archive.read(name)).hexdigest(), digest)
            for name in ("VERSION", ".env.example", "compose.yaml", "BUILD_INFO.json", "DEPLOY.md"):
                self.assertFalse(archive.read(name).startswith(b"\xef\xbb\xbf"))
                archive.read(name).decode("utf-8")
            with zipfile.ZipFile(io.BytesIO(archive.read("source.zip"))) as source:
                self.assertIn("static/index.html", source.namelist())
                for name in (".env", "data/state.json", "deploy/.env", "bin/mihomo.exe"):
                    self.assertNotIn(name, source.namelist())
        original = target.read_bytes()
        with self.assertRaises(FileExistsError):
            package_deploy.package("1.2.3", image)
        self.assertEqual(target.read_bytes(), original)


if __name__ == "__main__":
    unittest.main()
