# 2-Data-Collector

The baseline experiment. It sends **60 prompts** to an LLM, one at a time, and records the network traffic of each streamed answer as a PCAP file, together with the prompt, the answer and the timing of every streamed word.

<br />

## I. How it works

Everything runs in Docker containers on one isolated Docker network (`llm-net1`, no internet access). For each prompt, `main.py`:

1. starts a fresh **model container** that loads the model from `models/` and serves it over HTTP (`inference_server.py`, port 8000);
2. starts a **`tcpdump` container** that shares the model container's network and records all its traffic to `captures/`;
3. starts a **client container** that sends the prompt and reads the answer as it is streamed back, word by word (`client.py`);
4. saves the prompt, answer and timing to `logs/`, then removes all three containers.

Each prompt gets a new model container, so no state carries over from one prompt to the next.

### Where the model comes from

The model must be downloaded first with [1-Model_downloader](../1-Model_downloader/README.md); you never set a path. The link is the **model ID**: run `main.py` with the same `--model` you downloaded, and both turn it into the same folder name (`/` becomes `-`):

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

Without `--model`, `main.py` uses `Qwen/Qwen2.5-7B-Instruct`, so that model must be downloaded. If the folder is missing, the run stops with `Model directory not found` and prints the download command.

<br />

## II. What you need

| | GPU run (for data) | CPU run (for testing only) |
| --- | --- | --- |
| **Docker** | Installed, running, usable without `sudo` | Same. On macOS/Windows: Docker Desktop, started |
| **GPU** | NVIDIA GPU, drivers, and `nvidia-container-toolkit` so Docker can use it | None |
| **Model** | `Qwen/Qwen2.5-7B-Instruct` (15 GB download, about 15 GB GPU memory) | `Qwen/Qwen2.5-0.5B-Instruct` (1 GB) |
| **Disk** | Model + a few GB for the Docker images | Same |
| **Time per prompt** | Seconds to a minute | About 1–3 minutes with the 0.5B model; up to about 7 when the answer is long |

Plus, on the host: Python 3.10+ and the packages in `requirements.txt` (see [Quick Start](../README.md#iv-quick-start) in the main README).

**Use the CPU run only to check that everything works.** The timing of a model on a CPU is very different from a GPU, so CPU captures are not comparable with the paper's data.

HPC clusters that have no Docker (only Apptainer/Singularity) are not supported. Check with `docker --version` and `docker info`.

<br />

## III. Run on a GPU

From the repo root, with your virtual environment active:

**1.** Download the model (once):

```bash
python3 1-Model_downloader/downloader.py --model Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28
```

**2.** Check that Docker can see the GPU; this should print your GPU:

```bash
docker run --rm --gpus all ubuntu nvidia-smi
```

**3.** Run the experiment, from inside this folder:

```bash
cd 2-Data-Collector
```

All 60 prompts once:

```bash
python3 main.py
```

Prompt 1, 100 times:

```bash
python3 main.py --prompt 1 --repeat 100
```

Use the second GPU:

```bash
python3 main.py --gpu 1
```

<br />

## IV. Run on a CPU (testing)

**1.** Start Docker Desktop (macOS/Windows) and check it is running:

```bash
docker info
```

**2.** Download the small model (once), from the repo root:

```bash
python3 1-Model_downloader/downloader.py --model Qwen/Qwen2.5-0.5B-Instruct
```

**3.** Run one prompt once, from inside this folder:

```bash
cd 2-Data-Collector
python3 main.py --model Qwen/Qwen2.5-0.5B-Instruct --cpu --prompt 1 --repeat 1
```

<br />

## V. What a run looks like

The **first run** builds the `llm-toolbox-baseline` Docker image (Python, PyTorch, HuggingFace libraries) and downloads the `nicolaka/netshoot` image that provides `tcpdump`. This takes several minutes and a few GB of disk; Docker's build progress is shown. Later runs reuse the images.

A successful run of one prompt prints:

```
[setup] ✓ Model directory valid: .../models/Qwen-Qwen2.5-0.5B-Instruct
[setup] ✓ Docker is running
[setup] Building llm-toolbox-baseline Docker image (the first time this takes several minutes)...
[setup] ✓ Images ready.
[setup] ✓ Created isolated network: llm-net1
...
[inference] ✓ Container started: baseline-llm-Qwen-Qwen2.5-0.5B-Instruct
[capture] ✓ Sidecar active → Qwen-Qwen2.5-0.5B-Instruct-p1001.pcap
[client] Sending prompt #1 (iteration 1, files p1001)...
[client] ✓ Prompt #1 (iteration 1, files p1001) response received
[logs] Saved → logs/Qwen-Qwen2.5-0.5B-Instruct-p1001.log
[capture] ✓ PCAP → captures/Qwen-Qwen2.5-0.5B-Instruct-p1001.pcap (0.21 MB)
✓ Experiment complete!
```

The first two checks stop the run early with a clear message if the model is not downloaded or Docker is not running. See [Troubleshooting](../README.md#viii-troubleshooting) in the main README for every error and its fix.

<br />

## VI. Output

Written inside this folder:

| Path | Contents |
| ---- | -------- |
| `captures/<model>-p<NN>.pcap` | All traffic of the model container while it answered prompt `NN` |
| `logs/prompt_<NN>.txt` | The prompt that was sent |
| `logs/<model>-p<NN>.log` | Prompt, answer, and the model server's log |
| `logs/<model>-p<NN>-timing.json` | Time of every streamed chunk (`t`, `dt`, `text`); a chunk is usually a whole word |

`NN` is the prompt number. With `--repeat`, it is prompt × 1000 + iteration: `p1001` is prompt 1, iteration 1.

Check that everything was saved correctly, from the repo root:

```bash
python3 check_output.py 2-Data-Collector
```

It checks that each PCAP is valid and holds the complete streamed answer, and that its prompt, answer and timing files are there and match it. See [Checking the output](../README.md#checking-the-output).

<br />

## VII. Options

`python3 main.py --help` lists them all. Without options, the run uses the paper's setup.

| Option | Description |
| ------ | ----------- |
| `-p`, `--prompt N` | Run only prompt `N` (1–60). Without it, all 60 prompts run once |
| `-r`, `--repeat N` | How many times to run that prompt (default: 100) |
| `--model ID` | HuggingFace model to run (default: `Qwen/Qwen2.5-7B-Instruct`) |
| `--gpu N` | GPU to use (default: `0`) |
| `--cpu` | Run without a GPU, for testing only |

`r1.py` runs a range of prompts, each several times. It passes `--model`, `--gpu` and `--cpu` on to `main.py`.

| Option | Description |
| ------ | ----------- |
| `--prompts FIRST-LAST` | Prompts to run, e.g. `11-20` (default: `1-60`) |
| `--repeat N` | Times to run each prompt (default: 100) |

Code-generation prompts, 10 times each, with one model:

```bash
python3 r1.py --prompts 11-20 --repeat 10 --model Qwen/Qwen2.5-7B-Instruct
```

<br />

## VIII. Prompts

| Category                     | Prompts | Source / Notes                                     |
| ---------------------------- | ------- | -------------------------------------------------- |
| Text Summarization           | 1–10    | Historical documents from MMLU high school history  |
| Code Generation              | 11–20   | Python questions from MMLU + custom                |
| Math / Algorithmic Reasoning | 21–30   | From LLMmap dataset                                 |
| Malware / Adversarial        | 31–40   | Adversarial prompts for safety testing             |
| Logical Reasoning & Puzzles  | 41–50   | Behavioral interview-style questions               |
| Technical Explanation        | 51–60   | Science/tech questions from MMLU                   |

<br />

## IX. Files

| File                  | Purpose                                                                   |
| --------------------- | ------------------------------------------------------------------------- |
| `main.py`             | Runs the experiment: builds the image, creates the network, starts the containers, saves the outputs |
| `inference_server.py` | Model server: loads the model and streams the answer (runs in the model container) |
| `client.py`           | Sends the prompt and records when each chunk of the answer arrives (runs in the client container) |
| `r1.py`               | Runs a range of prompts, each several times (`--prompts`, `--repeat`)    |
| `Dockerfile.llmtool`  | Written by `main.py` on each run; builds the `llm-toolbox-baseline` image |
