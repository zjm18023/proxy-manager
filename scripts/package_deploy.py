"""将指定版本的 Linux Docker 镜像打包为宝塔离线上传包。"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def version_number(value: str) -> str:
    if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2,3}", value):
        raise argparse.ArgumentTypeError("版本号必须采用三段或四段数字，例如 1.0.1 或 1.0.0.1")
    return value


def checksum(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(version: str, image: Path) -> Path:
    version_number(version)
    output = ROOT / "dist" / version
    if output.exists():
        raise FileExistsError(f"版本 {version} 的产物已存在，请指定新的版本号：{output}")
    with tarfile.open(image) as archive:
        manifests = json.load(archive.extractfile("manifest.json"))
        if len(manifests) != 1:
            raise ValueError("请提供只包含本项目一个版本的 Docker 镜像 TAR 文件")
        manifest = manifests[0]
        expected = f"proxy-manager:{version}"
        accepted = {expected, f"docker.io/library/{expected}", f"index.docker.io/library/{expected}"}
        if not accepted.intersection(manifest.get("RepoTags") or []):
            raise ValueError(f"镜像标签必须为 {expected}，不能通过改包名代替重新制作镜像")
        config_bytes = archive.extractfile(manifest["Config"]).read()
        config = json.loads(config_bytes)
        architecture = config.get("architecture")
        if config.get("os") != "linux" or architecture not in ("amd64", "arm64"):
            raise ValueError("请提供 Linux amd64 或 arm64 镜像")
        if not manifest.get("Layers"):
            raise ValueError("镜像没有文件层")
        for layer in manifest["Layers"]:
            if not archive.getmember(layer).isfile():
                raise ValueError(f"镜像文件层不完整：{layer}")

    source_files = [(ROOT / name, name) for name in (
        "Dockerfile", ".dockerignore", "requirements.txt", "run.py",
        "THIRD_PARTY_NOTICES.md", "DEPLOY.md", "scripts/package_deploy.py",
        "deploy/compose.yaml", "deploy/deploy.env.example",
    )]
    for directory in ("proxy_manager", "static", "third_party"):
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
                source_files.append((path, path.relative_to(ROOT).as_posix()))
    for path, _ in source_files:
        if not path.is_file():
            raise FileNotFoundError(f"缺少打包文件：{path}")

    output.parent.mkdir(parents=True, exist_ok=True)
    name = f"proxy-manager-{version}-linux-{architecture}"
    with tempfile.TemporaryDirectory(prefix="package-", dir=output.parent) as temporary:
        staging = Path(temporary)
        bundle = staging / "bundle"
        bundle.mkdir()
        image_name = f"{name}.tar"
        shutil.copyfile(image, bundle / image_name)
        for source, target in (
            (ROOT / "deploy" / "compose.yaml", "compose.yaml"),
            (ROOT / "deploy" / "deploy.env.example", ".env.example"),
            (ROOT / "DEPLOY.md", "DEPLOY.md"),
            (ROOT / "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
        ):
            text = source.read_text(encoding="utf-8").replace("APP_VERSION=\n", f"APP_VERSION={version}\n")
            (bundle / target).write_text(text, encoding="utf-8", newline="\n")
        (bundle / "VERSION").write_text(version + "\n", encoding="utf-8", newline="\n")
        with zipfile.ZipFile(bundle / "source.zip", "w", zipfile.ZIP_DEFLATED) as source_zip:
            for source, target in source_files:
                source_zip.write(source, target)
        information = {
            "version": version, "image": expected, "platform": f"linux/{architecture}",
            "image_id": "sha256:" + hashlib.sha256(config_bytes).hexdigest(),
            "image_sha256": checksum(bundle / image_name),
            "created_utc": datetime.now(timezone.utc).isoformat(),
            "source_files": {target: checksum(source) for source, target in source_files},
        }
        (bundle / "BUILD_INFO.json").write_text(
            json.dumps(information, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n",
        )
        (bundle / "SHA256SUMS").write_text(
            "".join(f"{checksum(path)}  {path.name}\n" for path in sorted(bundle.iterdir())),
            encoding="utf-8", newline="\n",
        )
        zip_path = staging / f"{name}.zip"
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as archive:
            for path in sorted(bundle.iterdir()):
                archive.write(path, path.name)
        with zipfile.ZipFile(zip_path) as archive:
            invalid = archive.testzip()
            if invalid:
                raise ValueError(f"压缩包校验失败：{invalid}")
        digest = checksum(zip_path)
        output.mkdir()
        target = output / zip_path.name
        shutil.move(str(zip_path), target)
        target.with_suffix(".zip.sha256").write_text(
            f"{digest}  {target.name}\n", encoding="utf-8", newline="\n",
        )
    return target


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True, type=version_number, help="本次发布版本，例如 1.0.1")
    parser.add_argument("--image", required=True, type=Path, help="已制作并校验的完整 Docker 镜像 TAR 文件")
    args = parser.parse_args()
    try:
        target = package(args.version, args.image)
    except (OSError, ValueError, KeyError, tarfile.TarError) as error:
        parser.exit(1, f"打包失败：{error}\n")
    print(f"版本：{args.version}")
    print(f"上传包：{target}")
    print(f"校验文件：{target.with_suffix('.zip.sha256')}")


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    main()
