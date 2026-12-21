# 3-Temperature-change

The same experiment as [2-Data-Collector](../2-Data-Collector/README.md), with the model's **sampling temperature** as a setting. It sends the same **60 prompts**, one at a time, and records the network traffic of each streamed answer as a PCAP file. Running it at several temperatures shows how temperature changes the traffic: inter-token timing, packet sizes and stream duration.

The published dataset covers temperatures `0.3`, `0.5` and `0.7`.

<br />

## I. How it works

Exactly as in 2-Data-Collector: for each prompt, a fresh **model container**, a **`tcpdump` container** that records its traffic, and a **client container** that sends the prompt, all on an isolated Docker network (`llm-net-temp`, no internet access). `main.py` passes `--temperature` to the model server, which samples every token at that temperature.

The model is found the same way as in 2-Data-Collector (see [Where the model comes from](../2-Data-Collector/README.md#where-the-model-comes-from)): download it with [1-Model_downloader](../1-Model_downloader/README.md), then run `main.py` with the same `--model`. Without `--model`, it uses `MegaScience/Qwen3-14B-MegaScience`, so that model must be downloaded.

<br />

## II. What you need

| | GPU run (for data) | CPU run (for testing only) |
| --- | --- | --- |
| **Docker** | Installed, running, usable without `sudo` | Same. On macOS/Windows: Docker Desktop, started |
| **GPU** | NVIDIA GPU, drivers, and `nvidia-container-toolkit` so Docker can use it | None |
| **Model** | `MegaScience/Qwen3-14B-MegaScience` (59 GB download; stored in 32-bit, so about 60 GB GPU memory) | `Qwen/Qwen2.5-0.5B-Instruct` (1 GB) |
| **Disk** | Model + a few GB for the Docker images | Same |
| **Time per prompt** | Seconds to a few minutes | About 1–3 minutes with the 0.5B model; up to about 7 when the answer is long |

Plus, on the host: Python 3.10+ and the packages in `requirements.txt` (see [Quick Start](../README.md#iv-quick-start) in the main README).

If the model does not fit in GPU memory, part of it runs on the CPU, which changes the token timing. **Use the CPU run only to check that everything works**; its timing is not comparable with the paper's data. HPC clusters that have no Docker (only Apptainer/Singularity) are not supported.

<br />

## III. Run on a GPU

From the repo root, with your virtual environment active:

**1.** Download the model (once):

```bash
python3 1-Model_downloader/downloader.py --model MegaScience/Qwen3-14B-MegaScience \
  --revision c368889e34dc2238a37277d96802326221441b2b
```

**2.** Check that Docker can see the GPU; this should print your GPU:

```bash
docker run --rm --gpus all ubuntu nvidia-smi
```

**3.** Run the experiment at one temperature, from inside this folder:

```bash
cd 3-Temperature-change
```

All 60 prompts once:

```bash
python3 main.py --temperature 0.3
```

Prompt 1, 100 times:

```bash
python3 main.py --temperature 0.3 --prompt 1 --repeat 100
```

### Several temperatures

The temperature is **not** in the output file names, so each temperature must go to its own folders. `main.py` refuses to start if it would overwrite captures that are already there. Move the results away after each temperature:

```bash
python3 main.py --temperature 0.3
mv captures captures-temp0.3 && mv logs logs-temp0.3

python3 main.py --temperature 0.5
mv captures captures-temp0.5 && mv logs logs-temp0.5

python3 main.py --temperature 0.7
mv captures captures-temp0.7 && mv logs logs-temp0.7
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

**3.** Run one prompt once at temperature 0.3, from inside this folder:

```bash
cd 3-Temperature-change
python3 main.py --model Qwen/Qwen2.5-0.5B-Instruct --cpu --temperature 0.3 --prompt 1 --repeat 1
```

<br />

## V. What a run looks like

The **first run** builds the `llm-toolbox-temperature` Docker image (Python, PyTorch, HuggingFace libraries) and downloads the `nicolaka/netshoot` image that provides `tcpdump`. This takes several minutes and a few GB of disk; Docker's build progress is shown. Later runs reuse the images. This image is separate from 2-Data-Collector's, so it is built again even if you ran that first.

The header of a run shows the temperature:

```
Model   : Qwen/Qwen2.5-0.5B-Instruct
Network : llm-net-temp  (--internal bridge, no internet routing)
GPU     : none (CPU only)
Temp    : 0.3
```

The rest looks like a [2-Data-Collector run](../2-Data-Collector/README.md#v-what-a-run-looks-like). See [Troubleshooting](../README.md#viii-troubleshooting) in the main README for every error and its fix.

### Checking that the temperature is applied

**1. The server got the value.** The model server writes its temperature into the log of every run:

```bash
grep "Temperature" logs/*.log
```

It should print `[server] Temperature: 0.3`, or the value you passed.

**2. The value changes the answers.** Each repeat starts a fresh model container. At temperature `0`, the model always picks the most likely word, so two runs of a prompt give **identical** answers. At a high temperature, they give **different** answers. Start with empty `captures/` and `logs/` folders, because `main.py` will not overwrite earlier captures.

Temperature 0, two runs of prompt 1, then compare the answers:

```bash
python3 main.py --model Qwen/Qwen2.5-0.5B-Instruct --cpu --temperature 0 -p 1 -r 2
diff <(sed -n '/^OUTPUT:/,/^SERVER LOGS:/p' logs/*-p1001.log) <(sed -n '/^OUTPUT:/,/^SERVER LOGS:/p' logs/*-p1002.log) && echo IDENTICAL
mv captures captures-t0 && mv logs logs-t0
```

Temperature 1.5, the same:

```bash
python3 main.py --model Qwen/Qwen2.5-0.5B-Instruct --cpu --temperature 1.5 -p 1 -r 2
diff <(sed -n '/^OUTPUT:/,/^SERVER LOGS:/p' logs/*-p1001.log) <(sed -n '/^OUTPUT:/,/^SERVER LOGS:/p' logs/*-p1002.log) > /dev/null || echo DIFFERENT
mv captures captures-t1.5 && mv logs logs-t1.5
```

Expected: `IDENTICAL`, then `DIFFERENT`. On the CPU, the four runs take about 5–12 minutes.

<br />

## VI. Output

Written inside this folder, with the same names as in 2-Data-Collector:

| Path | Contents |
| ---- | -------- |
| `captures/<model>-p<NN>.pcap` | All traffic of the model container while it answered prompt `NN` |
| `logs/prompt_<NN>.txt` | The prompt that was sent |
| `logs/<model>-p<NN>.log` | Prompt, answer, and the model server's log, which includes the line `[server] Temperature: 0.3` |
| `logs/<model>-p<NN>-timing.json` | Time of every streamed chunk (`t`, `dt`, `text`) |

`NN` is the prompt number. With `--repeat`, it is prompt × 1000 + iteration: `p1001` is prompt 1, iteration 1.

Check that everything was saved correctly, from the repo root:

```bash
python3 check_output.py 3-Temperature-change
```

<br />

## VII. Options

`python3 main.py --help` lists them all.

| Option | Description |
| ------ | ----------- |
| `--temperature T` | Sampling temperature, e.g. `0.3`, `0.5`, `0.7`; `0` = greedy (default: `0.9`) |
| `-p`, `--prompt N` | Run only prompt `N` (1–60). Without it, all 60 prompts run once |
| `-r`, `--repeat N` | How many times to run that prompt (default: 100) |
| `--model ID` | HuggingFace model to run (default: `MegaScience/Qwen3-14B-MegaScience`) |
| `--gpu N` | GPU to use (default: `0`) |
| `--cpu` | Run without a GPU, for testing only |

### Temperature values

| Temperature | Behavior                                    |
| ----------- | ------------------------------------------- |
| `0.0`       | Greedy: always picks the most likely token  |
| `0.3`       | Low diversity, near-deterministic           |
| `0.7`       | Balanced (default in most APIs)             |
| `0.9`       | Higher diversity, more creative             |
| `1.0`       | Samples from the model's unchanged distribution |
| `>1.0`      | Very high randomness, may produce incoherent text |

<br />

## VIII. Files

| File                  | Purpose                                                                   |
| --------------------- | ------------------------------------------------------------------------- |
| `main.py`             | Runs the experiment: builds the image, creates the network, starts the containers, saves the outputs |
| `inference_server.py` | Model server: loads the model and streams the answer at the given temperature |
| `client.py`           | Sends the prompt and records when each chunk of the answer arrives (same as 2-Data-Collector) |
| `Dockerfile.llmtool`  | Written by `main.py` on each run; builds the `llm-toolbox-temperature` image |

The prompts are the same 60 as in [2-Data-Collector](../2-Data-Collector/README.md#viii-prompts).
