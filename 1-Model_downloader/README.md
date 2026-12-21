# 1-Model_downloader

Downloads LLM weights from HuggingFace into the shared `models/` folder at the repo root. The experiment containers have no internet access, so **a model must be downloaded before you run an experiment that uses it.** All experiments read from the same `models/` folder, so each model is downloaded only once.

| File                 | Purpose                                                        |
| -------------------- | -------------------------------------------------------------- |
| `downloader.py`      | Downloads **one** model. `--model` is required                 |
| `downloader.sh`      | Downloads **all 19** models of the paper, each pinned to a commit |
| `test_downloader.py` | Tests the check that skips models already downloaded           |

<br />

## I. Install

Python 3.10 or newer is needed. From the repo root:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Without it, the downloader stops with `huggingface_hub is not installed`.

<br />

## II. Download one model (`downloader.py`)

```bash
cd 1-Model_downloader
python3 downloader.py \
  --model Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28
```

You can run it from any folder; the model always goes to `models/` at the repo root.

Running `python downloader.py` with no arguments fails with `error: the following arguments are required: --model`.

### Arguments

| Argument     | Required | Default    | Description |
| ------------ | -------- | ---------- | ----------- |
| `--model`    | yes      | —          | HuggingFace model ID, `org/model-name`, e.g. `Qwen/Qwen2.5-7B-Instruct` |
| `--output`   | no       | `<repo>/models` | Folder to save the model in. Change it only if you also change `MODELS_DIR` in the experiments' `main.py` |
| `--revision` | no       | latest     | Branch or commit hash. Use the commits below to get the weights we used |
| `--token`    | no       | `HF_TOKEN` | HuggingFace token, only needed for gated models. You can set `export HF_TOKEN=hf_...` instead |

### Which model each experiment needs

| Experiment             | Model (`--model`)                    | Commit (`--revision`)                      |
| ---------------------- | ------------------------------------ | ------------------------------------------ |
| `2-Data-Collector`     | `Qwen/Qwen2.5-7B-Instruct`           | `a09a35458c702b33eeacc393d103063234e8bc28` |
| `3-Temperature-change` | `MegaScience/Qwen3-14B-MegaScience`  | `c368889e34dc2238a37277d96802326221441b2b` |
| `4-Crafted-Prompts`    | `MegaScience/Qwen3-14B-MegaScience`  | `c368889e34dc2238a37277d96802326221441b2b` |
| Scalability ([main README](../README.md#scalability-accuracy-as-more-models-are-added)) | All 19 models, see section III | listed in `downloader.sh`                  |

These are the models each experiment uses by default. To run an experiment with another model, pass `--model <ID>` to its `main.py`, and download that model first.

<br />

## III. Download all models (`downloader.sh`)

```bash
bash 1-Model_downloader/downloader.sh
```

This downloads the 19 models used in the paper, about **390 GB**, into `models/` at the repo root. Each is pinned to the commit that was current when we collected the dataset. It prints a summary of which models succeeded and which failed. To add or remove models, edit the `ALL_MODELS` list in `downloader.sh`.

`0xA50C1A1/Qwen3-14B-Heretic` is not included: it is no longer public on HuggingFace.

<br />

## IV. What gets saved

Each model goes into its own folder under `models/`, named after the model ID with `/` replaced by `-`:

```
AI-Traffic-Analysis/
└── models/
    └── Qwen-Qwen2.5-7B-Instruct/
        ├── config.json
        ├── generation_config.json
        ├── model-00001-of-00004.safetensors
        ├── ...
        ├── model-00004-of-00004.safetensors
        ├── tokenizer.json
        └── tokenizer_config.json
```

- Files are real copies, not links into the HuggingFace cache, so the folder can be mounted into Docker as is.
- Only PyTorch weights are downloaded. TensorFlow and Flax files (`*.h5`, `*.msgpack`, `tf_model*`, `flax_model*`) are skipped.
- Every experiment mounts this `models/` folder read-only into its container at `/models`.

<br />

## V. How the experiments find the model

You never set a path. The link between the downloader and an experiment is the **model ID**: give the experiment the same `--model` you downloaded, and both turn it into the same folder name (`/` becomes `-`).

```
1-Model_downloader/downloader.py --model Qwen/Qwen2.5-0.5B-Instruct
        │  saves to
        ▼
<repo>/models/Qwen-Qwen2.5-0.5B-Instruct/
        ▲
        │  main.py --model Qwen/Qwen2.5-0.5B-Instruct looks for this folder,
        │  mounts <repo>/models into the model container as /models (read-only),
        │  and starts the model server with --model-path /models/Qwen-Qwen2.5-0.5B-Instruct
        ▼
model container: inference_server.py loads the model from /models, offline,
                 on the GPU (or the CPU with --cpu), and serves it on port 8000
```

- If you run an experiment without `--model`, it uses its default model (for example `Qwen/Qwen2.5-7B-Instruct` in 2-Data-Collector). That model must be downloaded too.
- If the folder is missing, the experiment stops with `Model directory not found` and prints the download command.
- The model containers have no internet access, so an experiment never downloads a model itself.

<br />

## VI. Re-running and interrupted downloads

- If the model folder already has `config.json` and every weight shard, the download is skipped. `--revision` is not checked in that case, so delete the folder to switch to another commit.
- If a download stops halfway, run the same command again. It continues where it stopped.

To test the skip check:

```bash
cd 1-Model_downloader
```

Prints "ok":

```bash
python3 test_downloader.py
```
