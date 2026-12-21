# 5-Multi-Agent

Captures the encrypted traffic of **multi-agent LLM systems**. Several agents work together on a task from [MARBLE (MultiAgentBench)](https://github.com/ulab-uiuc/MARBLE), and every call they make to the LLM is recorded as TLS traffic. The result is one PCAP per task run, plus a file that says which agent made each call and when.

This folder holds everything needed: MARBLE, with fixes that let all task categories and the star coordination mode run, and our capture scripts in `scripts/`. All commands below run from inside this folder.

<br />

## I. How it works

```text
Docker container
  MARBLE agents  --HTTPS-->  TLS proxy :11443  --HTTP-->  model server on your machine or a GPU server
               ^                                            (default: Ollama :11434, llama3.2:3b)
               tcpdump on the container's loopback, TCP port 11443 only
```

- **The agents** run in one Python process, coordinated as a **graph** or a **star**. These are MARBLE's coordination modes, not network layouts.
- **The model** is any model you serve with [Ollama](https://ollama.com) or with an OpenAI-compatible server such as [vLLM](https://docs.vllm.ai) or [SGLang](https://docs.sglang.ai), on your machine or on a GPU server. All agents use it. The default, and the model used in the paper, is `llama3.2:3b` on Ollama; see [Use another model](#vii-use-another-model). The model server runs outside Docker, so it keeps your GPU.
- **The TLS proxy** sits between the agents and the model server, so the agent-to-model traffic is encrypted, as it is with a cloud LLM service. It uses a self-signed certificate, made on the first run in `certs/`.
- **`tcpdump`** records the encrypted leg only. The plain HTTP leg from the proxy to the model server, and the agents' coordination inside the process, are not captured.
- **The collector** runs one `tcpdump` per batch and cuts it into one PCAP per task run, using the start and end time of each run. Packets and timestamps are kept as recorded.
- **Docker**: the agents, the proxy and `tcpdump` run in one container, `marble-capture-<proxy port>`. `tcpdump` is root there, so nothing needs `sudo`, and stopping the run stops everything. This folder is mounted into the container, so the results are written straight to your disk. To run without Docker, see [Run without Docker](#viii-run-without-docker).

<br />

## II. What you need

| | |
| --- | --- |
| **OS** | macOS or Linux |
| **Docker** | Docker Desktop (macOS) or Docker Engine (Linux), running. The image is built on the first run: about 2–5 minutes and 2.4 GB |
| **Model server** | For the default setup: [Ollama](https://ollama.com/download) running on your machine at `127.0.0.1:11434`, with `llama3.2:3b` (about 2 GB). For other models: see [Use another model](#vii-use-another-model) |
| **Internet** | To build the image and download the model; the runs themselves stay on your machine |

The default model needs no GPU: Ollama uses the GPU if there is one, and the CPU otherwise (on Apple Silicon it uses the built-in GPU). Larger models need a GPU machine; the agents and the capture can still run on your own machine.

<br />

## III. Install

These steps set up the default model, `llama3.2:3b` on Ollama.

**1.** Start the Ollama app, or run `ollama serve` in another terminal. Then download the model and check that Ollama lists it:

```bash
ollama pull llama3.2:3b
ollama list
```

**2.** Go to this folder, from the repo root:

```bash
cd 5-Multi-Agent
```

Nothing else to install: the collector's image is built on the first run.

<br />

## IV. Test run: one graph run and one star run

From inside `5-Multi-Agent`. This runs task 6 of the `bargaining` category once in each coordination mode. It takes about 2–3 minutes, plus the image build on the first run.

**1.** Run the collector in Docker. `scripts/docker_collect.sh` takes the collector's options. The test uses port 11444, so it cannot mix with a collection running on the default port 11443:

```bash
bash scripts/docker_collect.sh --out-root captures_marble_smoke --proxy-port 11444 \
  --categories bargaining --task-ids 6 --topologies graph star --reps 1
```

It ends with:

```
running bargaining/graph/task_6/rep0...
  OK (89.5s)
  saved (1/2 total done)
running bargaining/star/task_6/rep0...
  OK (37.7s)
  saved (2/2 total done)

all combos processed: 2/2 done
```

**2.** Check the result. The index should have two rows, one `graph` and one `star`, each with a positive `llm_packets`:

```bash
cut -d, -f1-5,7 captures_marble_smoke/dataset_index.csv
```

Example:

```
category,task_id,repetition_id,model,topology,llm_packets
bargaining,6,0,ollama/llama3.2:3b,graph,298
bargaining,6,0,ollama/llama3.2:3b,star,178
```

The packet counts change from run to run. Then look at the first packets of each PCAP; they should be TLS traffic on port 11444:

```bash
for pcap in captures_marble_smoke/captures_llm/*.pcap; do tcpdump -nn -r "$pcap" -c 5 'tcp port 11444'; done
```

This test was run on an Apple Silicon Mac with Docker Desktop (Docker 29.6) and Ollama 0.40.23 (model ID `a80c4f17acd5`).

<br />

## V. Output

Written to the folder given with `--out-root`:

| Path | Contents |
| ---- | -------- |
| `dataset_index.csv` | One row per run: `category`, `task_id`, `repetition_id`, `model`, `topology`, `llm_pcap`, `llm_packets`, `agent_calls_json` |
| `captures_llm/<category>_<topology>_<model>_<task>_rep<N>.pcap` (e.g. `bargaining_graph_ollama-llama3.2-3b_006_rep0.pcap`) | The encrypted agent-to-model traffic of one run |
| `captures_llm/<same name>.agent_calls.json` | Each LLM call of that run: `agent_id`, `call_start`, `call_end` (Unix time) |
| `progress.jsonl` | Every attempt, including failed ones |
| `continuous_raw.pcap` | The whole batch capture, which the per-run PCAPs are cut from |

To share results, keep the per-run PCAPs, their `.agent_calls.json` files and `dataset_index.csv`. The paths in the index are absolute; make them relative to its folder before sharing.

<br />

## VI. Collect more runs

The same command, with other options. `bash scripts/docker_collect.sh --help` lists them all.

| Option | Description |
| ------ | ----------- |
| `--categories ...` | Task categories (default: all 10): `bargaining`, `research`, `coding`, `database`, `bugfix`, `swe_bench`, `deep_research`, `medical_diagnosis`, `legal_review`, `debate` |
| `--task-ids ...` | Tasks within each category (default: `1` to `15`) |
| `--topologies ...` | Coordination modes (default: `graph star`) |
| `--reps N` | Repetitions to add in this run (default: 3) |
| `--rep-offset N` | First repetition number of this run (default: 0). Use it to add more repetitions to the same output folder |
| `--out-root DIR` | Output folder (default: `captures_marble_incremental`) |
| `--proxy-port N` | Port of the TLS proxy (default: 11443) |
| `--model NAME` | Model all agents use: `ollama/<name>` or `openai/<name>` (default: `ollama/llama3.2:3b`) |
| `--server HOST:PORT` | Model server the proxy forwards to (default: `127.0.0.1:11434`, Ollama) |

For example, all categories, tasks and modes, repetitions 0–5:

```bash
bash scripts/docker_collect.sh --out-root captures_marble_incremental --rep-offset 0 --reps 6
```

Then repetitions 6–8 into the same folder:

```bash
bash scripts/docker_collect.sh --out-root captures_marble_incremental --rep-offset 6 --reps 3
```

- The collector saves after every run. To stop it, press Ctrl-C. To continue, run the same command again: runs already in the index with a positive packet count are skipped.
- The `database` category starts PostgreSQL, Prometheus and two exporters with Docker Compose, and leaves them running after the run. Stop them with `docker compose -p db_env_docker down -v`.
- Do not run two collections into the same output folder at the same time.
- On a laptop, keep the machine awake during long collections: a sleeping machine pauses the run. On macOS, run `caffeinate -di` in another terminal.
- The paper's collection covers 10 categories, 15 tasks each, graph and star, and up to 15 repetitions: **3,970 valid captures**. It takes many hours.
- Packet counts and timing depend on the model, the hardware, the model server and its version, and what else the machine is doing. Write these down with your captures, together with the collector commit and the options you used.

<br />

## VII. Use another model

All agents use the model given with `--model`; the task files are not edited. Two kinds of server work:

| Server | `--model` | `--server` |
| ------ | --------- | ---------- |
| [Ollama](https://ollama.com) | `ollama/<name>`, e.g. `ollama/qwen2.5:7b` | `127.0.0.1:11434` (default) |
| OpenAI-compatible: [vLLM](https://docs.vllm.ai), [SGLang](https://docs.sglang.ai), LM Studio, ... | `openai/<name as the server lists it>`, e.g. `openai/Qwen/Qwen2.5-7B-Instruct` | `host:port` of the server |

The agents and `tcpdump` always run on your machine, and the capture is always the encrypted leg between the agents and the TLS proxy. Only the model server can be elsewhere. Give `--server` as seen from your machine: inside Docker on macOS, `127.0.0.1` is reached as `host.docker.internal` automatically.

### Another Ollama model

```bash
ollama pull qwen2.5:7b
bash scripts/docker_collect.sh --model ollama/qwen2.5:7b --out-root captures_marble_qwen2.5-7b \
  --categories bargaining --task-ids 6 --topologies graph star --reps 1
```

### A model on a GPU server, with vLLM

**1.** On the GPU server, install vLLM and serve the model (any HuggingFace model that vLLM supports):

```bash
pip install vllm
vllm serve Qwen/Qwen2.5-7B-Instruct --port 8000
```

**2.** On your machine, forward port 8000 to the GPU server over SSH, so the model server looks local. Leave this running in its own terminal:

```bash
ssh -N -L 8000:127.0.0.1:8000 <user>@<gpu-server>
```

**3.** On your machine, check that the model is listed, then run the collector against it:

```bash
curl -s http://127.0.0.1:8000/v1/models
bash scripts/docker_collect.sh --model openai/Qwen/Qwen2.5-7B-Instruct --server 127.0.0.1:8000 \
  --out-root captures_marble_qwen2.5-7b-instruct \
  --categories bargaining --task-ids 6 --topologies graph star --reps 1
```

If the GPU server is also the machine you capture on, skip step 2. If the server needs an API key, set it with `MARBLE_LLM_API_KEY=<key>` in front of the command.

- Use a separate `--out-root` for each model. The index also records the model, so a run never skips work done with a different model.
- File names include the model, e.g. `bargaining_graph_openai-Qwen-Qwen2.5-7B-Instruct_006_rep0.pcap`.
- MARBLE's tasks need a model that follows instructions well. With a weak model, more runs fail; failed runs are listed in `progress.jsonl` and get no PCAP.

<br />

## VIII. Run without Docker

The collector also runs directly on macOS or Linux. Then it needs Python 3.11, `tcpdump` with `sudo`, and Docker only for the `database` category. Keep one way of running per dataset: the loopback interface differs between your machine and the container (for example its MTU), so packet sizes can differ too.

**1.** From inside `5-Multi-Agent`, create its own virtual environment, separate from the repo root's `.venv`, and install MARBLE and its packages into it. This needs Python 3.11: from [python.org](https://www.python.org/downloads/), with Homebrew (`brew install python@3.11`), or with uv (`uv python install 3.11`):

```bash
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -e .
```

**2.** Only root can capture packets, so the collector starts `tcpdump` with `sudo -n`, which never asks for a password. Let `sudo` remember your password first (for about 5 minutes), and check that `tcpdump` works:

```bash
sudo -v
sudo -n tcpdump -D
```

**3.** Run the collector with the same options as in Docker:

```bash
LITELLM_LOCAL_MODEL_COST_MAP=True .venv/bin/python scripts/capture_marble_incremental.py \
  --out-root captures_marble_smoke --proxy-port 11444 \
  --categories bargaining --task-ids 6 --topologies graph star --reps 1
```

At the end, the collector stops `tcpdump` with `sudo -n kill`. On runs longer than about 5 minutes, `sudo` has forgotten the password by then; the collector then prints the PID of the `tcpdump` still running, and you stop it with `sudo kill <PID>`.

<br />

## IX. Troubleshooting

| Error | Cause and fix |
| ----- | ------------- |
| `Docker is not installed` or `Docker is not running` | Install and start Docker Desktop (macOS) or Docker Engine (Linux). Check with `docker info`. On Linux, if `docker info` says permission denied: `sudo usermod -aG docker $USER`, then log out and back in |
| `docker build failed` | Run the build with its full output, from `5-Multi-Agent`: `docker build -t marble-capture -f docker/Dockerfile .` Most often the network was down, or the disk is full (the image needs 2.4 GB) |
| `Conflict. The container name "/marble-capture-11443" is already in use` | A collection on the same `--proxy-port` is still running, maybe from a terminal that was closed. List it with `docker ps`. Wait for it, stop it with `docker rm -f marble-capture-11443`, or use another `--proxy-port` |
| `Cannot reach the model server at ...` | The model server is not running, or `--server` points to the wrong place. For Ollama, start the app or `ollama serve`, and check with `ollama list`. For vLLM, check `curl -s http://<host>:<port>/v1/models` |
| `--model must start with ollama/ or openai/` | Write the model as `ollama/<name>` for Ollama, or `openai/<name>` for vLLM, SGLang and other OpenAI-compatible servers |
| No rows, or rows with `llm_packets` 0, in `dataset_index.csv` | Look at `progress.jsonl` in the output folder for the error. Check that the model server is running and has the model (for Ollama: `ollama list`) |
| `The TLS proxy stopped right after starting` | See the error it shows, and `proxy.log` in the output folder. `Address already in use` means another collector is using the port: use another `--proxy-port` |
| `database` runs fail | Look at `progress.jsonl`. The category starts PostgreSQL, Prometheus and two exporters with Docker Compose and needs ports 5432, 9090, 9100 and 9187 free. Stop leftovers from an earlier run with `docker compose -p db_env_docker down -v` |
| Without Docker: `python3.11: command not found` | Install Python 3.11 as in [Run without Docker](#viii-run-without-docker). A Python installed by uv is not on the `PATH` as `python3.11`; use `uv venv --seed --python 3.11 .venv` instead of `python3.11 -m venv .venv`, then continue with the `pip install` line |
| Without Docker: `sudo: a password is required` | The collector calls `sudo -n tcpdump`, which cannot ask for a password. Run `sudo -v` in the same terminal right before the collector |
| Without Docker: `tcpdump (pid <PID>) is still running` at the end | `sudo` no longer remembered your password, so the collector could not stop `tcpdump`. Stop it with `sudo kill <PID>`. A leftover `tcpdump` keeps writing to `continuous_raw.pcap` and spoils the next run into the same folder |
| Without Docker: the terminal was closed or the run was killed | The collector had no chance to stop its TLS proxy and its `tcpdump`. List what is left with `ps aux \| grep -E "tcpdump\|tls_ollama_proxy" \| grep -v grep`. The `-w` path shows which output folder each `tcpdump` writes to. Stop the proxy with `kill <PID>` and `tcpdump` with `sudo kill <PID>`, delete the partial output folder, and run again |
| Without Docker: the output moves right on every line (a staircase), and the terminal stays like that | `sudo` changed the terminal's settings. Fixed in the collector; to repair a terminal that is already affected, type `stty sane` and press Enter |
| Without Docker: `-addext` error when the certificate is made | Your OpenSSL is too old. Install a current OpenSSL or LibreSSL |

<br />

## X. Files

| Path | Purpose |
| ---- | ------- |
| `scripts/docker_collect.sh` | Builds the `marble-capture` image if needed and runs the collector in it, with the options you pass |
| `docker/Dockerfile`, `docker/entrypoint.sh` | The image: Python 3.11 with MARBLE's packages, `tcpdump`, and the Docker CLI for the `database` category |
| `scripts/capture_marble_incremental.py` | The collector: starts the TLS proxy and `tcpdump`, runs the tasks, cuts one PCAP per run, and writes the index. Resumes where it stopped |
| `scripts/capture_marble_dataset.py` | Runs one MARBLE task with the agent-call log; used by the collector |
| `scripts/tls_ollama_proxy.py` | The TLS proxy in front of the model server (Ollama or any HTTP server) |
| `scripts/generate_certs.sh` | Makes the proxy's self-signed certificate in `certs/`; the collector runs it when there is none |
| `run_full_dataset.sh` | Without Docker: runs all categories, tasks and modes, repetitions 0–5, into `captures_marble_incremental/` |
| `scripts/repetition_chain.sh` | Without Docker: keeps adding batches of repetitions, one after another |
| `setup.sh` | Without Docker: installs everything on a Linux machine with `sudo` (apt, Docker, Ollama, Python environment) |
| `marble/` | MARBLE: agents, coordination, environments and evaluator |
| `multiagentbench/` | The task definitions. `output_yaml_<category>_local/` are the graph-mode tasks, `output_yaml_<category>_star/` the star-mode tasks |
| `LICENSE` | MARBLE's MIT license |

## XI. Credit

`marble/` and `multiagentbench/` come from [MARBLE (MultiAgentBench)](https://github.com/ulab-uiuc/MARBLE) by Zhu et al., [MultiAgentBench: Evaluating the Collaboration and Competition of LLM agents](https://arxiv.org/abs/2503.01935), under the MIT license in `LICENSE`. We fixed bugs that kept the star mode and the `database` category from running (evaluator prompt templates, a missing `AgentGraph` method, hard-coded Windows paths and `sudo` in the Docker environment, plan parsing), added task categories built from other public benchmarks (`bugfix`, `swe_bench`, `deep_research`, `medical_diagnosis`, `legal_review`, `debate`), and added the capture scripts.
