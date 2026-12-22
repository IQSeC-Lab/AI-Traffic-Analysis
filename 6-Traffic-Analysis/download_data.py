"""Download the parts of the Hugging Face dataset that the figures need.

Usage:
    python download_data.py --dataset-dir ~/AI-Traffic-Analysis-dataset

Downloads about 2.5 GB (13,000 files), then extracts raw-complete.zip.

Hugging Face limits how many requests a computer may send every five
minutes. The script sends one request per file and paces them to stay under
that limit. If the limit is reached anyway (for example because another
download runs at the same time), it pauses and continues by itself.
Files already downloaded are checked and kept, so the script can be run
again at any time to finish an interrupted download.
"""

import argparse
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from huggingface_hub import HfApi, get_token, hf_hub_url
from huggingface_hub.utils import build_hf_headers, get_session
from huggingface_hub.errors import HfHubHTTPError
from huggingface_hub.utils import logging as hf_logging

REPO = "IQSeC-Lab/AI-Traffic-Analysis"
REPO_TYPE = "dataset"
SINGLE_FILES = ["user-llm/raw/raw-complete.zip"]
FOLDERS = [
    "user-llm/raw/raw-crafted-paper",
    "user-llm/raw/raw-temp03",
    "user-llm/raw/raw-temp05",
    "user-llm/raw/raw-temp07",
    "user-llm/raw/raw-temp15",
    "user-llm/captures/captures-scalability",
    "Multi-agent",
]
FILES_PER_SECOND = 6
WORKERS = 6
PAUSE_SECONDS = 60
MAX_FAILURES_PER_FILE = 5


class Pacer:
    """Spaces requests evenly and pauses all workers after a rate-limit reply."""

    def __init__(self, per_second: float) -> None:
        self.interval = 1.0 / per_second
        self.lock = threading.Lock()
        self.next_slot = time.monotonic()
        self.paused_until = 0.0

    def wait(self) -> None:
        with self.lock:
            now = time.monotonic()
            slot = max(self.next_slot, self.paused_until, now)
            self.next_slot = slot + self.interval
        time.sleep(max(0.0, slot - time.monotonic()))

    def pause(self, seconds: float) -> None:
        with self.lock:
            until = time.monotonic() + seconds
            if until <= self.paused_until + 1:
                return
            self.paused_until = until
        print(f"Hugging Face rate limit: pausing {int(seconds)} s, then continuing "
              "(this is normal; nothing is lost).", flush=True)


def call_with_pauses(function, pacer: Pacer):
    """Run a Hugging Face API call, pausing on a rate-limit reply."""
    while True:
        try:
            return function()
        except HfHubHTTPError as error:
            if getattr(error.response, "status_code", None) != 429:
                raise
            pacer.pause(PAUSE_SECONDS)
            pacer.wait()


def list_files(api: HfApi, pacer: Pacer) -> list[tuple[str, int]]:
    files = []
    for folder in ["user-llm/raw"]:
        entries = call_with_pauses(lambda: list(api.list_repo_tree(
            REPO, path_in_repo=folder, repo_type=REPO_TYPE)), pacer)
        files += [(e.path, e.size) for e in entries if e.path in SINGLE_FILES]
    for folder in FOLDERS:
        entries = call_with_pauses(lambda: list(api.list_repo_tree(
            REPO, path_in_repo=folder, recursive=True, repo_type=REPO_TYPE)), pacer)
        files += [(e.path, e.size) for e in entries
                  if hasattr(e, "size") and not e.path.endswith(".DS_Store")]
    return files


def download_one(path: str, size: int, root: Path, token: str | None,
                 pacer: Pacer) -> bool:
    destination = root / path
    if destination.is_file() and destination.stat().st_size == size:
        return True
    destination.parent.mkdir(parents=True, exist_ok=True)
    partial = destination.with_name(destination.name + ".part")
    url = hf_hub_url(REPO, path, repo_type=REPO_TYPE)
    headers = build_hf_headers(token=token)
    session = get_session()
    reason = ""
    failures = 0
    while failures < MAX_FAILURES_PER_FILE:
        pacer.wait()
        try:
            with session.stream("GET", url, headers=headers, follow_redirects=True,
                                timeout=120) as response:
                if response.status_code == 429:
                    retry_after = response.headers.get("Retry-After", "")
                    pacer.pause(int(retry_after) if retry_after.isdigit() else PAUSE_SECONDS)
                    continue
                if response.status_code != 200:
                    raise OSError(f"HTTP {response.status_code}")
                with open(partial, "wb") as out:
                    for chunk in response.iter_bytes(1 << 20):
                        out.write(chunk)
            if partial.stat().st_size != size:
                raise OSError(f"got {partial.stat().st_size} bytes, expected {size}")
            partial.replace(destination)
            return True
        except Exception as error:  # network errors differ between systems
            reason = f"{type(error).__name__}: {error}"
            failures += 1
            time.sleep(10)
    partial.unlink(missing_ok=True)
    print(f"Could not download {path} ({reason})", flush=True)
    return False


def extract_raw_complete(root: Path) -> None:
    raw = root / "user-llm" / "raw"
    target = raw / "raw-complete"
    if target.is_dir() and sum(1 for _ in target.iterdir()) >= 60000:
        print(f"{target} is already extracted")
        return
    print("Extracting raw-complete.zip (4.4 GB once extracted) ...", flush=True)
    with zipfile.ZipFile(raw / "raw-complete.zip") as archive:
        members = [m for m in archive.namelist() if not m.startswith("__MACOSX/")]
        archive.extractall(raw, members=members)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dataset-dir", required=True, type=Path,
                        help="folder to download into, outside the repo")
    args = parser.parse_args()
    root = args.dataset_dir.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)

    hf_logging.set_verbosity_error()
    token = get_token()
    pacer = Pacer(FILES_PER_SECOND)

    print("Listing the dataset files ...", flush=True)
    files = list_files(HfApi(token=token), pacer)
    missing = [(p, s) for p, s in files
               if not ((root / p).is_file() and (root / p).stat().st_size == s)]
    total_gb = sum(s for _, s in missing) / 1e9
    print(f"{len(files)} files; {len(files) - len(missing)} already here; "
          f"downloading {len(missing)} ({total_gb:.1f} GB). "
          f"About {len(missing) / FILES_PER_SECOND / 60:.0f} minutes.", flush=True)

    done = failed = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for ok in pool.map(lambda f: download_one(*f, root, token, pacer), missing):
            done += 1
            failed += not ok
            if done % 500 == 0 or done == len(missing):
                print(f"  {done} / {len(missing)} files", flush=True)

    if failed:
        sys.exit(f"\n{failed} files could not be downloaded. Run the same command "
                 "again to download them.")
    extract_raw_complete(root)
    print("\nDone. Set the dataset folder for the figure commands with:")
    print(f"export DATASET={root}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nStopped. Run the same command again to continue the download.")
