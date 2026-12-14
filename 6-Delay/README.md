# 6-Delay

Tests how well traffic fingerprints survive **network delay and jitter**. It runs the same capture as `2-Data-Collector`, but first adds artificial delay to the inference container's outgoing traffic with Linux `tc netem`.

## Project Files

| File                  | Purpose                                                                  |
| --------------------- | ------------------------------------------------------------------------ |
| `main.py`             | Orchestrator: same as 2-Data-Collector, plus the `--net-*` flags         |
| `inference_server.py` | FastAPI streaming server (temperature 0.7)                               |
| `client.py`           | SSE stream consumer with per-chunk timing                                |
| `r1.py`               | Batch runner: prompts 1–10, 10 repeats each, 500 ms delay, 50 ms jitter  |
| `Dockerfile.llmtool`  | Written by `main.py` on each run; builds the `llm-toolbox-delay` image   |

## Prerequisites

- NVIDIA GPU with drivers (about 30 GB of memory for the default model)
- Docker with GPU access (`nvidia-container-toolkit`)
- Linux host whose kernel has the `sch_netem` module
- Python 3.10+ and `pip install huggingface_hub` on the host

## Setup

Download the default model into `./models`:

```bash
python3 ../1-Model_downloader/downloader.py --model Qwen/Qwen3-14B-Base \
  --revision 0b0bd3732e2c374d483664439ea334928b65f304
```

## Usage

```bash
# All 10 prompts, 500 ms delay with 50 ms jitter
python3 main.py --net-delay 500 --net-jitter 50

# One prompt, 100 times
python3 main.py --prompt 1 --repeat 100 --net-delay 500 --net-jitter 50

# All 10 prompts, 10 times each, with the settings at the top of r1.py
python3 r1.py
```

| Flag                 | Default  | Description                                                             |
| -------------------- | -------- | ----------------------------------------------------------------------- |
| `--net-delay`        | `0`      | Base delay in ms. `0` turns off both delay and jitter                   |
| `--net-jitter`       | `0`      | Jitter in ms                                                            |
| `--net-distribution` | `normal` | Jitter distribution: `normal`, `pareto` or `paretonormal`. Needs jitter |

## Configuration

Edit the top of `main.py`:

| Variable         | Default               | Description                    |
| ---------------- | --------------------- | ------------------------------ |
| `MODEL`          | `Qwen/Qwen3-14B-Base` | HuggingFace model ID           |
| `DOCKER_NETWORK` | `llm-net-delay`       | Isolated Docker bridge network |
| `GPU_DEVICE`     | `device=0`            | GPU device for Docker          |
| `MAX_TOKENS`     | `2048`                | Max generated tokens           |

## Prompts

The 10 logical reasoning puzzles that are prompts 41–50 in `2-Data-Collector`.

## Output

```
captures/    # PCAP files per prompt (all eth0 traffic)
logs/        # Prompt text, model response, server logs, per-chunk timing
models/      # Pre-downloaded model weights (read-only mount)
```

Delay and jitter are not in the file names, so `main.py` refuses to run if it would overwrite existing captures. Move the results away before changing the settings:

```bash
mv captures captures-delay500-jitter50
mv logs logs-delay500-jitter50
```
