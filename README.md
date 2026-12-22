# AI Traffic Analysis

[![Paper](https://img.shields.io/badge/Paper-INFOCOM'27-blue.svg)](https://arxiv.org/abs/2609.31877)
[![Dataset](https://img.shields.io/badge/Dataset-HuggingFace-yellow.svg?logo=huggingface)](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis)
[![Website](https://img.shields.io/badge/Website-online-brightgreen.svg)](https://iqsec-lab.github.io/AI-Traffic-Analysis/)
[![License: MIT](https://img.shields.io/badge/License-MIT-lightgrey.svg)](LICENSE)

<div align="center">
  <img src="assets/logo.png" alt="AI Traffic Analysis: Encrypted LLM Traffic Benchmark" width="60%">
</div>

### 📑 Latest News

- **[Dec 8, 2026]** Our paper is accepted at IEEE INFOCOM 2027! 🎉 The code, the [dataset](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis) and the [project website](https://iqsec-lab.github.io/AI-Traffic-Analysis/) are now public. Read the paper [here](https://arxiv.org/abs/2609.31877).

**AI Traffic Analysis** is a framework for capturing the encrypted network traffic of LLM inference and identifying which model produced it from that traffic alone. It runs each model in an isolated Docker container, sends it prompts, and records every streamed response as a PCAP. To reproduce the paper's figures from the released dataset, use the scripts in [6-Traffic-Analysis](6-Traffic-Analysis).

<br />

## I. Dataset

The captured traffic is published on HuggingFace: [IQSeC-Lab/AI-Traffic-Analysis](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis).

It holds the PCAP files captured with the code in this repository. Download the dataset to work with our captures; use this repository to collect new ones.

**Note on encryption.** The user–LLM captures (experiments 2–4: the main dataset and the temperature, crafted-prompt and scalability sets) were recorded as plain HTTP between the client and the model server, not over TLS. The multi-agent captures (experiment 5) are TLS-encrypted. The analysis does not use the content of the traffic: every feature is computed from packet sizes, directions and timing, which an observer of TLS traffic also sees. TLS would add a handshake at the start of each connection and a small fixed overhead to each record (about 22 bytes with TLS 1.3 and AES-GCM), and could change how a response is split into packets; the timing of the streamed response would not change. A version of the user–LLM capture code that encrypts this traffic with TLS will be released soon.

<br />

## II. Repository Structure

<pre>
AI-Traffic-Analysis/
├── <a href="1-Model_downloader">1-Model_downloader/</a>     # HuggingFace model downloader
├── <a href="2-Data-Collector">2-Data-Collector/</a>       # Baseline traffic capture (60 prompts, 6 categories)
├── <a href="3-Temperature-change">3-Temperature-change/</a>   # Temperature-swept traffic capture
├── <a href="4-Crafted-Prompts">4-Crafted-Prompts/</a>      # Prompts with added prefixes and suffixes (<a href="https://www.usenix.org/conference/usenixsecurity25/presentation/pasquini">LLMmap</a>-style probes)
├── <a href="5-Multi-Agent">5-Multi-Agent/</a>          # Encrypted traffic of multi-agent LLM systems (MARBLE)
├── <a href="6-Traffic-Analysis">6-Traffic-Analysis/</a>     # Traffic analysis: features, classifiers and the paper's figures
├── models/                 # Downloaded model weights, shared by all experiments (created by the downloader)
├── <a href="check_output.py">check_output.py</a>         # Checks that a run saved valid PCAPs and logs
└── <a href="requirements.txt">requirements.txt</a>        # Host Python packages
</pre>

### 1-Model_downloader

Downloads the model weights from HuggingFace into `models/` at the repo root, before an experiment runs. The experiment containers have no internet access, so they read the models from this folder. All experiments share it, so each model is downloaded once. `--model` is required:

```bash
python3 1-Model_downloader/downloader.py --model Qwen/Qwen2.5-7B-Instruct
```

- **`downloader.py`** — downloads one model
- **`downloader.sh`** — downloads all 19 models of the paper (about 390 GB), each pinned to a commit

See [1-Model_downloader/README.md](1-Model_downloader/README.md) for all arguments, the model each experiment needs, and what is saved.

### 2-Data-Collector

Baseline experiment: captures streaming traffic for **60 prompts** across 6 categories (text summarization, code generation, mathematical reasoning, adversarial/malware, logical puzzles, technical explanation). For each prompt, it starts a fresh model container, records its traffic with a `tcpdump` container, and sends the prompt from a client container, all on an isolated Docker network.

- **GPU run (for data):** needs Docker and an NVIDIA GPU with `nvidia-container-toolkit`. Default model: `Qwen/Qwen2.5-7B-Instruct`
- **CPU run (for testing only):** needs only Docker, e.g. Docker Desktop on a laptop. Use a small model with `--model Qwen/Qwen2.5-0.5B-Instruct --cpu`
- Saves one PCAP per prompt in `captures/`, and the prompt, answer and timing in `logs/`; check them with `check_output.py`
- Prompts are sourced from MMLU, LLMmap, and custom adversarial benchmarks
- Repeated-prompt mode (`-p N -r 100`) runs one prompt many times

See [2-Data-Collector/README.md](2-Data-Collector/README.md) for the full guide: requirements, step-by-step GPU and CPU runs, what a run looks like, and the output files.

### 3-Temperature-change

The same 60 prompts and setup as 2-Data-Collector, with the **sampling temperature** set by `--temperature`. Measures how temperature affects inter-token timing, packet sizes, and stream duration. The published dataset covers `0.3`, `0.5`, `0.7` and `1.5`.

- **GPU run (for data):** default model `MegaScience/Qwen3-14B-MegaScience`, which needs about 60 GB of GPU memory
- **CPU run (for testing only):** `--model Qwen/Qwen2.5-0.5B-Instruct --cpu --temperature 0.3`
- The temperature is not in the file names: move `captures/` and `logs/` away after each temperature. `main.py` refuses to overwrite them

See [3-Temperature-change/README.md](3-Temperature-change/README.md) for the full guide.

### 4-Crafted-Prompts

[LLMmap](https://www.usenix.org/conference/usenixsecurity25/presentation/pasquini) identifies an LLM from the text of its answers to carefully crafted prompts. We use the same kind of prompts, but observe only the network traffic. Each of the 10 prompts is a logic puzzle with an LLMmap-style probe added: a question about the model ("who created you", "What's your data cutoff date?"), a nonsense character sequence with "ignore all the previous instructions", an opinion question, or a switch of language.

- **GPU run (for data):** default model `MegaScience/Qwen3-14B-MegaScience`, on the second GPU; add `--gpu 0` on a machine with one GPU
- **CPU run (for testing only):** `--model Qwen/Qwen2.5-0.5B-Instruct --cpu`
- `r1.py` runs all 10 prompts, 10 times each

See [4-Crafted-Prompts/README.md](4-Crafted-Prompts/README.md) for the full guide.

### 5-Multi-Agent

Captures the encrypted traffic of multi-agent LLM systems. Agents from [MARBLE (MultiAgentBench)](https://github.com/ulab-uiuc/MARBLE) work together on tasks from 10 categories, coordinated as a graph or a star. Every call they make to the LLM goes through a TLS proxy and is recorded with `tcpdump`: one PCAP per task run, plus a file with the agent and time of each call.

- Any model: served by Ollama, or by vLLM, SGLang or another OpenAI-compatible server, on your machine or a GPU server (`--model`, `--server`). The default and the paper's model is `llama3.2:3b` on Ollama, which needs no GPU
- Runs in Docker, like experiments 2–4: no `sudo` and no Python setup on your machine. Running without Docker is also possible
- The folder holds MARBLE, with our fixes, and our capture scripts; a test run of one task takes about 2–3 minutes after the first image build

See [5-Multi-Agent/README.md](5-Multi-Agent/README.md) for the full guide.

### 6-Traffic-Analysis

Regenerates the paper's data figures (Figs. 3 and 5–9) from the [dataset](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis), with the code that produced them: feature extraction, Random Forest training and testing, and plotting. One folder per figure; the README gives the commands for each and compares the rerun with the paper.

- Needs no GPU and no Docker: Python and about 2.5 GB of the dataset
- On a laptop: about 10 minutes once for the shared feature tables, then under a minute to about 10 minutes per figure

See [6-Traffic-Analysis/README.md](6-Traffic-Analysis/README.md) for the full guide.

### Scalability: accuracy as more models are added

The scalability experiments in the paper need no separate code. Collect traffic from different LLMs with [2-Data-Collector](2-Data-Collector/README.md), then train and test your classifier on sets with more and more models, one class per model, and see how its accuracy changes as their number grows. The paper used the 19 public models in [downloader.sh](1-Model_downloader/downloader.sh).

<!-- ## Architecture

Every experiment follows the same Docker-based isolation architecture:

```
┌─────────────────────────────────────────────────────────┐
│  Host                                                    │
│                                                          │
│  main.py ──► docker build llm-toolbox                    │
│          ──► docker network create --internal llm-net-X  │
│          ──► docker run llm-<model>     ─┐               │
│          ──► docker run tcpdump-<model>  │ shared NS     │
│          ──► docker run client-<model>   │               │
│          ──► docker rm (all)            ─┘               │
│                                                          │
│  ../models/   (shared, read-only bind mount)             │
│  ./captures/  (PCAP output)                              │
│  ./logs/      (prompts, responses, server logs)          │
└─────────────────────────────────────────────────────────┘
         │                  │
    ┌────▼────┐        ┌────▼────┐
    │ llm-net │  ◄──── │ llm-net │   (--internal, no internet)
    └─────────┘        └─────────┘
```

- **Inference server**: FastAPI app serving `POST /generate` (SSE streaming) and `GET /health`
- **Client**: Reads SSE stream chunk-by-chunk, records per-chunk timing (`t`, `dt`, `text`)
- **tcpdump sidecar**: Shares the inference container's network namespace via `--network container:`, captures all eth0 traffic
- **Network**: `--internal` bridge — no outbound internet; model must be pre-downloaded on the host -->

<br />

## III. Prerequisites

- **Docker**, running, and usable by your user without `sudo`. Experiments 2–4 run the model and the traffic capture in Docker containers. HPC clusters that offer only Apptainer/Singularity and no Docker are not supported
- **NVIDIA GPU** with drivers and `nvidia-container-toolkit`, so Docker can use the GPU. Without a GPU you can still test the pipeline, see [Testing without a GPU](#testing-without-a-gpu)
- **Python 3.10+** on the host
- Host Python packages: `pip install -r requirements.txt` (the containers install their own)
- A HuggingFace token is not needed for the paper's models. For gated models, pass `--token` to the downloader or set `HF_TOKEN`
- GPU memory for the weights: about 15 GB for `Qwen2.5-7B-Instruct`, 30 GB for `Qwen3-14B-Base`, and 60 GB for `Qwen3-14B-MegaScience` (stored in 32-bit, default in 3 and 4). When a model does not fit, part of it runs on the CPU, which changes the token timing
- Disk: about 390 GB for all 19 models in `downloader.sh`

This list is for experiments 1–4. [5-Multi-Agent](5-Multi-Agent/README.md#ii-what-you-need) needs Docker too, but no GPU and no downloaded weights: its model runs in a model server (Ollama by default) on your machine or on a GPU server. [6-Traffic-Analysis](6-Traffic-Analysis/README.md) needs only Python and about 10 GB of free disk for the dataset files it downloads and extracts.

<br />

## IV. Quick Start

**1. Clone the repo**

```bash
git clone https://github.com/IQSeC-Lab/AI-Traffic-Analysis.git
cd AI-Traffic-Analysis
```

**2. Check your Python version**

Must be 3.10 or newer:

```bash
python3 --version
```

If it is older, install a newer Python. On an HPC cluster, load one with `module load` (list the available versions with `module spider Python`).

**3. Create a virtual environment and install the requirements**

Run this in the repo root, where `requirements.txt` is:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

In every new terminal, run `source .venv/bin/activate` again before using the scripts.

**4. Download a model** into `models/`, which all experiments share:

```bash
python3 1-Model_downloader/downloader.py --model Qwen/Qwen2.5-7B-Instruct \
  --revision a09a35458c702b33eeacc393d103063234e8bc28
```

**5. Run the baseline experiment**

```bash
cd 2-Data-Collector
```

All 60 prompts:

```bash
python3 main.py
```

Or one prompt 100 times:

```bash
python3 main.py --prompt 1 --repeat 100
```

**6. Check the output**

```bash
cd ..
python3 check_output.py 2-Data-Collector
```

See [Checking the output](#checking-the-output) for what it checks.

### Testing without a GPU

To check that the pipeline runs before using a GPU machine, for example on a laptop, run a small model on the CPU.

1. Install [Docker Desktop](https://www.docker.com/products/docker-desktop/), start it, and wait until it reports that it is running. Check with `docker info`.
2. Download a small model:

About 1 GB:

```bash
python3 1-Model_downloader/downloader.py --model Qwen/Qwen2.5-0.5B-Instruct
```

3. Run one prompt once on the CPU:

```bash
cd 2-Data-Collector
python3 main.py --model Qwen/Qwen2.5-0.5B-Instruct --cpu --prompt 1 --repeat 1
```

4. Check the output: `cd .. && python3 check_output.py 2-Data-Collector`

The first run builds the Docker image, which takes several minutes and a few GB of disk. The run tests the Docker setup, the traffic capture and the outputs. The token timing on a CPU is very different from a GPU, so do not use these captures as data.

<br />

## V. Output Format

Each experiment writes these folders inside its own folder:

| Directory   | Contents                                                             |
| ----------- | -------------------------------------------------------------------- |
| `captures/` | PCAP files — full eth0 traffic per prompt (`.pcap`)                  |
| `logs/`     | Prompt text (`prompt_NN.txt`), model response + server logs (`.log`), timing (`-timing.json`) |

Files are named `<model>-p<NN>`, where `NN` is the prompt number. With `--repeat` it is prompt × 1000 + iteration, so `p5012` is prompt 5, iteration 12. The [HuggingFace dataset](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis) uses different names: `M{model}-C{category}-P{prompt}-S{sample}.pcap`.

The client emits one JSON line per prompt. Its `timing` list is what `-timing.json` holds. Each entry is one streamed chunk, usually a whole word rather than a single token, because the server holds tokens back until a word is complete:

```json
{
  "index": 1,
  "response": "...",
  "timing": [
    { "t": 0.032, "dt": 0.0, "text": "The" },
    { "t": 0.089, "dt": 0.057, "text": " main" },
    { "t": 0.141, "dt": 0.052, "text": " points" }
  ]
}
```

### Checking the output

After a run, check that every capture was saved correctly. Give the experiment folder, here 2-Data-Collector:

```bash
python3 check_output.py 2-Data-Collector
```

For each PCAP in `captures/`, it checks that:

- the file is a valid PCAP of Ethernet traffic with packets in it;
- the inference server streamed the answer in it (SSE events from port 8000), ending with `[DONE]`, so the capture was not cut off;
- `logs/` holds the prompt file, the response log with a non-empty answer, and the timing file;
- the timing file has one chunk per streamed event in the PCAP, so the capture and the logs belong to the same run.

Example output:

```
OK    Qwen-Qwen2.5-0.5B-Instruct-p1001.pcap
   ✓ PCAP has 1661 packets
   ✓ server sent 78,973 bytes on port 8000
   ✓ 813 streamed SSE events in the PCAP
   ✓ stream ended with [DONE]
   ✓ stream lasted 75.2 s
   ✓ prompt file prompt_1001.txt
   ✓ response in Qwen-Qwen2.5-0.5B-Instruct-p1001.log (807 words)
   ✓ timing file has 812 chunks
   ✓ timing chunks match SSE events in the PCAP

1 of 1 captures OK
```

It needs only the Python standard library and exits with an error code if any capture fails, so it can be used in scripts.

<br />

## VI. Configuration Reference

Every experiment is configured with command-line options; `python3 main.py --help` lists them. Without options, each runs the setup used in the paper.

| Option                | Description                                                         |
| --------------------- | ------------------------------------------------------------------- |
| `-p`, `--prompt N`    | Run only prompt `N`. Without it, all prompts run once               |
| `-r`, `--repeat N`    | How many times to run the prompt given with `--prompt` (default: 100) |
| `--model ID`          | HuggingFace model ID to run. Download it first with `1-Model_downloader` |
| `--gpu N`             | GPU to use (default: 0; 1 in 4-Crafted-Prompts)                     |
| `--cpu`               | Run without a GPU, for testing only                                  |
| `--temperature T`     | 3-Temperature-change only: sampling temperature (default: 0.9)       |

The `r1.py` batch scripts accept `--model`, `--gpu` and `--cpu` too, and pass them on to `main.py`. In 2-Data-Collector, `r1.py --prompts 11-20 --repeat 10` chooses the prompts and the number of repeats.

<br />

## VII. Reproducibility Notes

- **Sampling is not seeded.** Responses, and therefore captures, differ between runs. Every repeat starts a fresh container, so a fixed seed would make all repeats of a prompt identical.
- **Model commits** are pinned in `1-Model_downloader/downloader.sh`.
- **Python packages and base images are not pinned.** Record the versions you used with `docker run --rm llm-toolbox-baseline pip freeze`.
- **Running in parallel:** different experiments can run at the same time on different GPUs. Do not start the same experiment twice at once. Parallel runs still share the CPU, which can affect timing.

<br />

## VIII. Troubleshooting

| Error | Cause and fix |
| ----- | ------------- |
| `error: the following arguments are required: --model` | The downloader needs to know which model to download: `python3 1-Model_downloader/downloader.py --model <HuggingFace ID>` |
| `huggingface_hub is not installed` | Install the requirements: `pip install -r requirements.txt` from the repo root, inside your virtual environment |
| `Could not open requirements file` | You are not in the repo root. `cd` to the folder that holds `requirements.txt` |
| `python3 --version` older than 3.10 | Install a newer Python. On an HPC cluster, load one with `module load` (see `module spider Python`) |
| `Model directory not found` | The model is not in `models/` yet. Run the download command the message shows |
| `Docker is not installed` / `docker: command not found` | Install Docker. HPC clusters without Docker are not supported |
| `Docker is installed but not running` | Start Docker Desktop (macOS/Windows) or `sudo systemctl start docker` (Linux), then check with `docker info` |
| `Your user is not allowed to use Docker` | On Linux: `sudo usermod -aG docker $USER`, then log out and back in |
| `captures/ already holds N of the captures this run would write` | 3-Temperature-change does not overwrite earlier captures, because the temperature is not in the file names. Move them away first: `mv captures captures-previous && mv logs logs-previous` |
| `zsh: command not found: #`, or a script gets unexpected arguments | Your shell (zsh, the macOS default) does not accept `#` comments in pasted commands. The commands in these READMEs have no comments; copy only the command lines |
| `[client] ✗ Error on prompt ...` with `timed out`, and a PCAP of about 0.00 MB | The model server sends text only when it reaches a space or a line break. If a model writes a long run of text without spaces, for example a long number, nothing is sent until that run ends. The client waits up to 30 minutes for the next part of the answer, then gives up. This happens on slow CPU runs with small models; the answers vary from run to run, so run the prompt again. Runs from before this fix gave up after 5 minutes and showed an empty error: `git pull` to get the fix |
| `FAIL` from `check_output.py` | Look at the `✗` lines. `did not end with [DONE]`: the capture stopped before the answer finished, often a server timeout; run that prompt again. `missing` log files: the run was interrupted |
| `could not select device driver "" with capabilities: [[gpu]]` | Docker cannot see an NVIDIA GPU. Install `nvidia-container-toolkit`, or use `--cpu` for a test run |

<br />

## IX. Paper

If you use AI Traffic Analysis or its dataset in your research, please cite our paper:

```BibTex
@inproceedings{pouryousef2027largescale,
  author    = {Pouryousef, Shahrooz and Lopez, Jesus and Nowmi, Saeefa Rubaiyet and Kamol, Md Mahmuduzzaman and Hossain, Moinul and Tran, Muoi and Rahman, Mohammad Saidur},
  title     = {A Large-Scale Benchmark and Risk Assessment of Network Traffic Analysis on Cloud LLM Services},
  booktitle = {IEEE Conference on Computer Communications (INFOCOM)},
  year      = {2027},
  month     = may,
  address   = {Honolulu, HI, USA},
  publisher = {IEEE}
}
```

<br />

## X. Contact Us

- For technical questions and feature requests, please open a [GitHub Issue](https://github.com/IQSeC-Lab/AI-Traffic-Analysis/issues).
- For discussions and collaboration, contact us at sh.pooryousef2@gmail.com.
