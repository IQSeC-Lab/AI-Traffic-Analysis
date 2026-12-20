# 1-Model_downloader

Downloads LLM weights from HuggingFace to the host, so the inference containers can load them offline. The experiment containers have no internet access, so **a model must be downloaded before you run an experiment that uses it.**

| File                 | Purpose                                                        |
| -------------------- | -------------------------------------------------------------- |
| `downloader.py`      | Downloads **one** model. `--model` is required                 |
| `downloader.sh`      | Downloads **all 19** models of the paper, each pinned to a commit |
| `test_downloader.py` | Tests the check that skips models already downloaded           |

<br />

## I. Install

```bash
pip install huggingface_hub
```

<br />

## II. Download one model (`downloader.py`)

Each experiment reads the models from `./models` **inside its own folder**. Run the downloader from the experiment folder, not from `1-Model_downloader`:

```bash
cd 2-Data-Collector
python3 ../1-Model_downloader/downloader.py \
  --model Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28
```

Running `python downloader.py` with no arguments fails with `error: the following arguments are required: --model`.

### Arguments

| Argument     | Required | Default    | Description |
| ------------ | -------- | ---------- | ----------- |
| `--model`    | yes      | —          | HuggingFace model ID, `org/model-name`, e.g. `Qwen/Qwen2.5-7B-Instruct` |
| `--output`   | no       | `./models` | Folder to save the model in, relative to where you run the command |
| `--revision` | no       | latest     | Branch or commit hash. Use the commits below to get the weights we used |
| `--token`    | no       | `HF_TOKEN` | HuggingFace token, only needed for gated models. You can set `export HF_TOKEN=hf_...` instead |

### Which model each experiment needs

| Experiment             | Model (`--model`)                    | Commit (`--revision`)                      |
| ---------------------- | ------------------------------------ | ------------------------------------------ |
| `2-Data-Collector`     | `Qwen/Qwen2.5-7B-Instruct`           | `a09a35458c702b33eeacc393d103063234e8bc28` |
| `3-Temperature-change` | `MegaScience/Qwen3-14B-MegaScience`  | `c368889e34dc2238a37277d96802326221441b2b` |
| `4-Crafted-Prompts`    | `MegaScience/Qwen3-14B-MegaScience`  | `c368889e34dc2238a37277d96802326221441b2b` |
| `5-Scalability`        | All 19 models, see section III       | listed in `downloader.sh`                  |

The model an experiment uses is set by `MODEL` at the top of its `main.py`. If you change it, download that model too.

<br />

## III. Download all models (`downloader.sh`)

```bash
cd 5-Scalability
bash ../1-Model_downloader/downloader.sh
```

This downloads the 19 models used in the paper, about **390 GB**, into `./models` of the current folder. Each is pinned to the commit that was current when we collected the dataset. It prints a summary of which models succeeded and which failed. To add or remove models, edit the `ALL_MODELS` list in `downloader.sh`.

`0xA50C1A1/Qwen3-14B-Heretic` is not included: it is no longer public on HuggingFace.

<br />

## IV. What gets saved

Each model goes into its own folder under `--output`, named after the model ID with `/` replaced by `-`:

```
2-Data-Collector/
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
- The experiments mount `./models` read-only into the container at `/models`.

<br />

## V. Re-running and interrupted downloads

- If the model folder already has `config.json` and every weight shard, the download is skipped. `--revision` is not checked in that case, so delete the folder to switch to another commit.
- If a download stops halfway, run the same command again. It continues where it stopped.

To test the skip check:

```bash
cd 1-Model_downloader
python3 test_downloader.py   # prints "ok"
```
