"""Download the exact Laya checkpoints used by the experimental gateway."""

import argparse
from functools import partial
from hashlib import file_digest
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from urllib import request

from gateway.config import Settings
from gateway.modules.m4_router.laya import BASE_HASHES, GENERAL_HEAD_HASH, HEAD_HASH


BACKEND = Path(__file__).resolve().parents[1]
BASE_REPO = "convaiinnovations/laya"
BASE_REVISION = "ed6524f5ce8961e6b8dbd25004fa9b8ac8e80ec5"
RELEASE_URL = "https://github.com/tusharsaharan/Research/releases/download/laya-router-v1"
HEADS = {
    "general": ("laya_general_head_path", "laya-general-choice-head.safetensors", GENERAL_HEAD_HASH),
    "codeforces": ("laya_head_path", "laya-codeforces-choice-head.safetensors", HEAD_HASH),
}


def artifact_path(setting: str) -> Path:
    return BACKEND / Settings.model_fields[setting].default


def matches(path: Path, checksum: str) -> bool:
    if not path.is_file():
        return False
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest() == checksum


def open_base(name: str, proxies: dict[str, str]):
    from huggingface_hub import hf_hub_download

    cached = hf_hub_download(
        repo_id=BASE_REPO, revision=BASE_REVISION, filename=name,
        proxies={scheme: proxy for scheme, proxy in proxies.items() if scheme in {"http", "https"}},
    )
    return Path(cached).open("rb")


def install(open_source, path: Path, checksum: str, check_only: bool) -> None:
    relative = path.relative_to(BACKEND)
    if matches(path, checksum):
        print(f"Verified {relative}", flush=True)
        return
    if check_only:
        raise ValueError(f"Missing or invalid checkpoint file: {relative}")

    print(f"Downloading {relative}", flush=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, prefix=f".{path.name}.", suffix=".part", delete=False) as file:
        partial = Path(file.name)
        try:
            with open_source() as response:
                copyfileobj(response, file, length=1024 * 1024)
            file.close()
            if not matches(partial, checksum):
                raise ValueError(f"SHA-256 mismatch for {relative}")
            partial.replace(path)
        finally:
            file.close()
            partial.unlink(missing_ok=True)
    print(f"Verified {relative}", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=(*HEADS, "both"), default="general")
    parser.add_argument("--check", action="store_true", help="Verify existing files without downloading")
    args = parser.parse_args()

    proxies = request.getproxies()
    if not proxies.keys() & {"http", "https"} and hasattr(request, "getproxies_registry"):
        proxies = {**request.getproxies_registry(), **proxies}
    opener = request.build_opener(request.ProxyHandler(proxies))
    base = artifact_path("laya_base_path")
    variants = HEADS if args.variant == "both" else (args.variant,)
    try:
        for name, checksum in BASE_HASHES.items():
            install(partial(open_base, name, proxies), base / name, checksum, args.check)
        for variant in variants:
            setting, name, checksum = HEADS[variant]
            install(partial(opener.open, f"{RELEASE_URL}/{name}", timeout=90),
                    artifact_path(setting), checksum, args.check)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"Laya setup failed: {exc}\n")


if __name__ == "__main__":
    main()
