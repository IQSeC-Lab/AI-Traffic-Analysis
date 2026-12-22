# 6-Traffic-Analysis

Regenerates the data figures of the paper (Figs. 3 and 5–9) from the [Hugging Face dataset](https://huggingface.co/datasets/IQSeC-Lab/AI-Traffic-Analysis). Each figure has its own folder. Its scripts extract the traffic features, train and test the Random Forest classifiers, and draw the figure. The code is the code that produced the paper's figures; only the input and output paths were changed.

Every figure is computed from the dataset itself: the multi-agent and scalability PCAPs, and the packet lists of the user–LLM PCAPs (one `.txt` per PCAP, with the time, size and direction of each packet). No saved result is read; the paper's results in each `reference_results/` folder are used only by `--plot-only`, to redraw a figure without computing it.

Figs. 1, 2 and 4 are diagrams and have no code.

<br />

## I. Figures

| Paper figure | Folder | Data it reads | Time (Apple M5 Pro) |
| --- | --- | --- | --- |
| Fig. 3: user–LLM traffic properties | `fig3_traffic_characteristics/` | `raw-complete` | under 1 min |
| Fig. 5: t-SNE of models and prompt categories | `fig5_tsne/` | feature tables from step III | about 3 min |
| Fig. 6: response-side leakage, Fano bound and RF accuracy | `fig6_leakage_fano/` | feature tables from step III | about 2 min |
| Fig. 7: multi-agent task-fingerprinting features | `fig7_marble_task_features/` | `Multi-agent` | about 3 min |
| Fig. 8: topology transfer and agent visibility | `fig8_marble_topology_visibility/` | `Multi-agent` | about 5 min |
| Fig. 9: countermeasures and scalability | `fig9_scalability_robustness/` | `raw-complete`, `raw-crafted-paper`, `raw-temp*`, `captures-scalability` | about 10 min |

Each figure is written to `output/` in its folder, as PDF and PNG. Intermediate files go to `work/` in the same folder.

<br />

## II. Setup

**1.** From the repo root, get the latest version of the repo, go to this folder, and create a virtual environment with the pinned packages (Python 3.10 or newer; tested with 3.11 and 3.14):

```bash
git pull
cd 6-Traffic-Analysis
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

In every new terminal, run `source .venv/bin/activate` again from this folder.

**2.** Download the parts of the dataset the figures need (about 2.5 GB, 13,000 files) into a folder outside the repo. The script also extracts `raw-complete.zip`, the packet lists of all 60,000 user–LLM traces (4.4 GB once extracted):

```bash
python download_data.py --dataset-dir ~/AI-Traffic-Analysis-dataset
```

This takes about 40 minutes. Hugging Face limits how many requests a computer may send every five minutes, so the script downloads about six files per second to stay under the limit. If the limit is reached anyway, for example because another download runs at the same time, it prints `Hugging Face rate limit: pausing 60 s, then continuing` and goes on by itself. If the script is stopped, run the same command again: files already downloaded are kept. The whole dataset, with all PCAP files, is about 11 GB.

**3.** Check that the download is complete. The command prints `raw-complete`, `raw-crafted-paper` and the four `raw-temp` folders:

```bash
ls ~/AI-Traffic-Analysis-dataset/user-llm/raw
```

**4.** Tell the shell where the dataset is. The commands below use this variable:

```bash
export DATASET=~/AI-Traffic-Analysis-dataset
```

<br />

## III. Feature tables for Figs. 5 and 6

Figs. 5 and 6 read the 168-feature tables of the user–LLM traces. Build them once, from inside `6-Traffic-Analysis` (about 10 minutes):

```bash
python common/extract_user_llm_features.py --raw-dir "$DATASET/user-llm/raw/raw-complete"
```

This writes to `features/`:

| File | Contents |
| --- | --- |
| `cleaned_traffic_features.csv` | Base features of all 60,000 traces |
| `user_llm_engineered_features.csv` | 168 features, 10 traces per model–prompt pair (6,000 traces); used by Fig. 6 |
| `user_llm_engineered_features_r100.csv` | 168 features of all traces; used by Fig. 5 |

<br />

## IV. Regenerate each figure

All commands run from inside `6-Traffic-Analysis`, with the virtual environment active.

### Fig. 3: user–LLM traffic properties

```bash
python fig3_traffic_characteristics/run.py --raw-dir "$DATASET/user-llm/raw/raw-complete"
```

Output: `fig3_traffic_characteristics/output/user_llm_traffic_characteristics_combined.pdf`. (a) Response-packet gaps of model M1 for each prompt category; (b) response packets per second of the ten models for prompt P51.

### Fig. 5: t-SNE of models and prompt categories

Needs the feature tables from step III.

```bash
python fig5_tsne/plot_tsne_feature_selection_comparison.py
```

Output: `fig5_tsne/output/user_llm_tsne_feature_selection_comparison.pdf`. (a) The ten models on prompt P51 (category C6), with all 168 features; (b) the six prompt categories of model M1, with the 22 response features. t-SNE seed 42. The order of the features is read from `model_feature_order.csv` and `category_response_feature_order.csv`, the order used for the paper.

### Fig. 6: response-side leakage, Fano bound and RF accuracy

Needs the feature tables from step III.

```bash
python fig6_leakage_fano/run_fano_accuracy_connection.py --response-only
```

Output: `fig6_leakage_fano/output/user_llm_response_only_leakage_fano_accuracy.pdf`. For each response-feature family: the WeFDE leakage estimate, the Fano bound on accuracy, and the accuracy of a Random Forest on held-out prompts, over five prompt-grouped folds. The ordering family is computed (see `work/fano_response_only_results/fano_family_summary.csv`) but, as in the paper, not drawn. To redraw from the saved results of a run without computing again, add `--plot-only`.

### Fig. 7: multi-agent task-fingerprinting features

```bash
python fig7_marble_task_features/run.py --dataset-dir "$DATASET/Multi-agent"
```

Output: `fig7_marble_task_features/output/marble_top10_rf_feature_importance.pdf`. Extracts the 247 features of the multi-agent captures (one repetition per task: 300 executions), ranks and tunes the Random Forest per topology over five task-grouped folds, and draws (a) the importance of the ten top-ranked features and (b) a t-SNE of the 100 top-ranked workflow features.

### Fig. 8: topology transfer and agent visibility

```bash
python fig8_marble_topology_visibility/run.py --dataset-dir "$DATASET/Multi-agent"
```

Output: `fig8_marble_topology_visibility/output/marble_topology_transfer_agent_visibility.pdf`. (a) Within- and cross-topology accuracy for feature sets of 3, 6, 10, 50, 100 and all 247 features (20 random subsets each); (b) accuracy when only the traffic of up to k agents is visible (ten agent orderings per execution).

### Fig. 9: countermeasures and scalability

Three steps. Steps 1 and 2 compute the results of panel (a) and draw nothing; step 3 computes panel (b) and draws the whole figure. Panel (a) first:

**1.** Features of the matched normal and crafted-prompt traces (logic puzzles P41–P48 of the main experiment, and the same puzzles with LLMmap-style trigger text):

```bash
python fig9_scalability_robustness/crafted_features.py --normal-raw-dir "$DATASET/user-llm/raw/raw-complete" --crafted-raw-dir "$DATASET/user-llm/raw/raw-crafted-paper"
```

**2.** Train a Random Forest on normal prompts and test it on held-out prompts: normal, crafted, and at temperatures 0.3, 0.5, 0.7 and 1.5 (four prompt-grouped folds):

```bash
python fig9_scalability_robustness/robustness.py --raw-root "$DATASET/user-llm/raw"
```

**3.** Panel (b), then the figure. This parses the 2,000 scalability PCAPs, extracts the 168 and the 35 baseline features, and tests 5, 10, 15 and 20 candidate models (20 random model sets each, five prompt-grouped folds):

```bash
python fig9_scalability_robustness/run.py --scalability-pcap-dir "$DATASET/user-llm/captures/captures-scalability"
```

Output: `fig9_scalability_robustness/output/user_llm_scalability_robustness.pdf`. Step 3 reads the result of step 2, so run them in this order.

<br />

## V. How close the results are to the paper

| Figure | Result of a rerun |
| --- | --- |
| Fig. 3 | Identical |
| Fig. 5 | Identical: every t-SNE point equals the paper's |
| Fig. 6 | Identical: leakage, Fano bound and RF accuracy of every family |
| Fig. 7 | (a) matches the paper closely; workflow-only accuracy 52.7% (graph) and 56.7% (star) against 54.0% and 58.7% in the paper. The t-SNE in (b) shows the same structure in a different layout |
| Fig. 8 | Within 1–2 points: for example, all features 84.7% within and 53.0% across topologies (paper: 83.0% and 52.0%); one visible agent 67.5% (graph) and 77.5% (star) (paper: 66.5% and 78.0%) |
| Fig. 9 | (b) identical for the 168 features (98.5, 96.8, 94.2, 92.2%) and within 0.2 points for the 35 features. (a) within 2 points: for example reformulation −25.8 pp (paper: −23.8 pp) |

The feature tables extracted from the dataset are identical to the ones the paper used. The small differences in Figs. 7, 8 and 9(a) come from the training step: the paper's numbers come from an earlier run of the same scripts. Reruns of the current scripts give the same numbers each time, with scikit-learn 1.9.0 and 1.9.1.

<br />

## VI. Troubleshooting

| Error | Cause and fix |
| --- | --- |
| `ModuleNotFoundError: No module named 'huggingface_hub'` (or `'pandas'`, `'sklearn'`), or a traceback that shows `/Library/Frameworks/Python.framework/...` or another Python outside `.venv` | The virtual environment is not active in this terminal. Run `source .venv/bin/activate` in `6-Traffic-Analysis` (and `pip install -r requirements.txt` if it is new), then run the command again |
| `429 Client Error: Too Many Requests` or `you hit the quota of 1000 api requests` | Hugging Face's request limit, reached by `hf download` or another download tool. Use `download_data.py`, which keeps under the limit and pauses when needed |
| `Could not download ... (reason)` and `N files could not be downloaded` | A network problem; the reason is printed in brackets. Run the same command again; it downloads only the missing files. If every file fails with the same reason, check the internet connection, VPN or proxy |
| `... is not a folder. Extract raw-complete.zip first` or `FileNotFoundError` for a `raw-...` folder | The download did not finish, or `DATASET` points to the wrong folder. Run steps 2 to 4 of the setup again; check with `ls "$DATASET/user-llm/raw"` |
| `FileNotFoundError` for `features/user_llm_engineered_features...csv` | Figs. 5 and 6 need the feature tables: run step III first |
| `work/robustness/robustness_paper_table.csv is missing` | Fig. 9 step 3 needs the result of steps 1 and 2: run them first |
| `missing 3 matched traces` in Fig. 9 step 1 | `--crafted-raw-dir` points to `raw-crafted` instead of `raw-crafted-paper`. `raw-crafted` is a later collection of crafted prompts; the paper's Fig. 9(a) used `raw-crafted-paper` |
| `DATASET` is empty in a new terminal | Run `export DATASET=~/AI-Traffic-Analysis-dataset` again |

<br />

## VII. Files

| Path | Purpose |
| --- | --- |
| `common/extract_user_llm_features.py` | Step III: builds the user–LLM feature tables |
| `common/base_features.py`, `common/extract_features.py`, `common/extract_repetition_pool.py` | The paper's user–LLM feature definitions, used by Figs. 5, 6 and 9 |
| `common/run_wefde_llm.py` | WeFDE leakage estimation, used by Fig. 6 |
| `common/feature_catalog.csv`, `common/ten_family_feature_mapping.csv` | The 168 feature names, and the family of each feature |
| `fig*/reference_results/` | The paper's saved results, to compare a rerun with |
| `download_data.py` | Downloads the parts of the dataset the figures need and extracts `raw-complete.zip` |
| `requirements.txt` | Python packages, pinned to the tested versions |
