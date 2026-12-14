"""Run: python3 test_downloader.py"""
import tempfile
from pathlib import Path

from downloader import already_downloaded


def complete(*files: str) -> bool:
    with tempfile.TemporaryDirectory() as d:
        for name in files:
            f = Path(d) / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.touch()
        return already_downloaded(Path(d))


SHARDS = ["model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"]

assert complete("config.json", "model.safetensors")
assert complete("config.json", *SHARDS)
assert complete("config.json", "pytorch_model.bin", *SHARDS)
assert not complete("config.json")
assert not complete(*SHARDS)
assert not complete("config.json", SHARDS[0])
assert not complete("config.json", *SHARDS, ".cache/huggingface/download/tokenizer.json.abc.incomplete")
assert not already_downloaded(Path("no-such-directory"))
print("ok")
