# 1-Model Downloader

Scripts to download LLM models from HuggingFace to a local flat directory.

## Prerequisites

```bash
pip install huggingface_hub
```

## Usage

### Download a single model

```bash
python downloader.py --model Qwen/Qwen2.5-7B-Instruct
```

Output goes to `./models/Qwen-Qwen2.5-7B-Instruct/` in the current folder by default. Each experiment reads `./models` in its own folder, so run `python ../1-Model_downloader/downloader.py ...` from there, or pass `--output`.

### Download to a custom directory

```bash
python downloader.py --model Qwen/Qwen2.5-7B-Instruct --output /path/to/models
```

### Download a specific revision (branch/commit)

```bash
python downloader.py --model Qwen/Qwen2.5-7B-Instruct --revision a09a35458c702b33eeacc393d103063234e8bc28
```

### Authentication (gated models)

```bash
# Via flag
python downloader.py --model meta-llama/Llama-3.1-8B --token hf_YOUR_TOKEN

# Via environment variable
export HF_TOKEN=hf_YOUR_TOKEN
python downloader.py --model meta-llama/Llama-3.1-8B
```

### Download all models at once

Run it from the experiment that needs the models, because each experiment reads `./models` in its own folder:

```bash
cd ../5-Scalability
bash ../1-Model_downloader/downloader.sh
```

This downloads the 19 models listed in `downloader.sh` (about 390 GB), each pinned to the commit that was current when the dataset was published. To add or remove models, edit the `ALL_MODELS` array in that file.

## How it works

- Uses `huggingface_hub.snapshot_download()` with flat copies (no symlinks).
- Skips non-PyTorch files (`.msgpack`, `.h5`, flax/tf weights).
- Skips re-download if the target directory already has `config.json` and every weight file. `--revision` is ignored in that case.
- Safe to re-run — resumes interrupted downloads automatically.
