#!/usr/bin/env python3
"""
Pre-download a HuggingFace model to a local flat directory on the HOST.
Run this once before starting the experiment.

Saves to <repo>/models/<org>-<name>, which every experiment reads,
no matter which folder you run it from.

Usage:
    python downloader.py --model Qwen/Qwen2.5-7B-Instruct
    python downloader.py --model Qwen/Qwen2.5-7B-Instruct --output /data/models
"""

import argparse
import re
import sys
from collections import Counter
from pathlib import Path

# <repo>/models: the folder every experiment reads its models from
DEFAULT_OUTPUT = Path(__file__).resolve().parent.parent / "models"


def parse_args():
    ap = argparse.ArgumentParser(description="HuggingFace model downloader")
    ap.add_argument("--model",    required=True,         help="HF repo id, e.g. org/model-name")
    ap.add_argument("--output",   default=str(DEFAULT_OUTPUT), help=f"Root dir to store models (default: {DEFAULT_OUTPUT})")
    ap.add_argument("--revision", default=None,          help="Branch / commit hash (default: main)") 
    # HERE YOU CAN ADD YOUR TOKEN OR JUST PASS IT AS A FLAG
    ap.add_argument("--token",    default="",          help="HF token (or set HF_TOKEN env var)")
    return ap.parse_args()


def model_dir(output_root: str, model_name: str) -> Path:
    safe = model_name.replace("/", "-").replace(":", "-")
    return Path(output_root) / safe


def already_downloaded(target: Path) -> bool:
    """
    A model directory is complete when it has a config.json, every weight shard,
    and no partial files left behind by an interrupted download.
    """
    weights = [*target.glob("*.safetensors"), *target.glob("*.bin")]
    if not weights or not (target / "config.json").exists():
        return False
    if any(target.glob(".cache/huggingface/download/**/*.incomplete")):
        return False
    # model-00001-of-00004.safetensors: the name says how many shards to expect
    shard_sets = Counter(re.sub(r"\d+-of-", "-of-", w.name) for w in weights)
    return all(
        found == int(total[1])
        for name, found in shard_sets.items()
        if (total := re.search(r"-of-(\d+)\.", name))
    )


def download(model_name: str, target: Path, revision: str, token: str):
    try:
        from huggingface_hub import snapshot_download
    except ImportError:
        print("[downloader] huggingface_hub is not installed. From the repo root, run: pip install -r requirements.txt")
        sys.exit(1)

    target.mkdir(parents=True, exist_ok=True)
    print(f"[downloader] Downloading '{model_name}' → {target}")
    snapshot_download(
        repo_id=model_name,
        local_dir=str(target),
        local_dir_use_symlinks=False,   # flat copy — no symlink tree
        revision=revision,
        token=token,
        resume_download=True,           # safe to re-run if interrupted
        ignore_patterns=["*.msgpack", "*.h5", "flax_model*", "tf_model*"],  # skip non-PyTorch weights
    )
    print(f"[downloader] ✓ Download complete → {target}")


def main():
    args   = args_parsed = parse_args()
    import os
    token  = args.token or os.environ.get("HF_TOKEN") or None
    target = model_dir(args.output, args.model)

    print(f"[downloader] Model  : {args.model}")
    print(f"[downloader] Target : {target}")

    if already_downloaded(target):
        print(f"[downloader] ✓ Already downloaded — skipping. Delete '{target}' to force re-download.")
        sys.exit(0)

    download(args.model, target, args.revision, token)


if __name__ == "__main__":
    main()
