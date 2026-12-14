#!/usr/bin/env bash
# Downloads every model of the paper into ./models of the CURRENT folder.
# Each experiment reads ./models in its own folder, so run it from there:
#   cd 5-Scalability && bash ../1-Model_downloader/downloader.sh

set -euo pipefail

# "<HuggingFace id> <commit>". The commits are the latest ones on each model's main
# branch when the Zenodo dataset was published (2026-07-27).
# 0xA50C1A1/Qwen3-14B-Heretic is left out: it is not publicly available (2026-12).
ALL_MODELS=(
    # ~3B
    "HaolunLi/LLaMA-3.2-3B-SRL d72c55f6ae630c719f2f7c63356cd82ace5dae2d"
    "Xtra-Computing/XtraGPT-3B b1dcd9d6741b6605ae411057d9a1e2842f365b5d"
    "LaaLM/LaaLM-exp-v1 9a297a55ea91a220fcc580f18013173686a332a0"
    "OpceanAI/Yuuki-NxG b0667a092de6706022cf2f06a650a330548dd28f"
    # ~4B
    "unsloth/Phi-4-mini-reasoning d4c0397bd1c84666d2758e22d72a43afb86d58a3"
    "PatronusAI/glider 5639434e21faee47a8d3a092cd3105ab051c8b01"
    "sail/Sailor-4B d3e2641e12ead65d4ba3373ad9c222ea800825a6"
    "Qwen/Qwen1.5-4B-Chat a7a4d4945d28bac955554c9abd2f74a71ebbf22f"
    # ~7B
    "nvidia/AceReason-Nemotron-1.1-7B 2be9ed2fe532f39332ee47fd21899cab5fd6ec15"
    "Qwen/Qwen2.5-7B-Instruct a09a35458c702b33eeacc393d103063234e8bc28"
    "Intel/neural-chat-7b-v3-3 7506dfc5fb325a8a8e0c4f9a6a001671833e5b8e"
    "mistralai/Mistral-7B-Instruct-v0.2 63a8b081895390a26e140280378bc85ec8bce07a"
    # ~8B
    "typhoon-ai/llama3.1-typhoon2-8b-instruct 30e8c65ac39307c9a4e3fb46a444db5745214516"
    "rfrancu/LLMTwin-Llama-3.1-8B 6eca823c06fbea396f7232e3e6c1598725355a68"
    "allenai/Llama-3.1-Tulu-3-8B 666943798adbde0b1aff34626007e26986a3c107"
    "dphn/dolphin-2.9-llama3-8b d94261ccf9597b04b60b0dd5d15c76e9da2bb6f1"
    # ~14B
    "Qwen/Qwen3-14B-Base 0b0bd3732e2c374d483664439ea334928b65f304"
    "MegaScience/Qwen3-14B-MegaScience c368889e34dc2238a37277d96802326221441b2b"
    "TeichAI/Qwen3-14B-Gemini-3-Pro-Preview-High-Reasoning-Distill 20a55f4df2ee70d7af5b8efabd5bd1d8b1aea44d"
)

TOTAL=${#ALL_MODELS[@]}
SUCCESS=0
FAILED=()

echo "========================================="
echo " Model Downloader — $TOTAL models queued"
echo "========================================="

for i in "${!ALL_MODELS[@]}"; do
    read -r MODEL REVISION <<< "${ALL_MODELS[$i]}"
    echo ""
    echo "[$(( i + 1 ))/$TOTAL] Downloading: $MODEL"
    echo "-----------------------------------------"

    if python3 "$(dirname "$0")/downloader.py" --model "$MODEL" --revision "$REVISION"; then
        echo "✅  Done: $MODEL"
        (( SUCCESS++ )) || true
    else
        echo "❌  FAILED: $MODEL"
        FAILED+=("$MODEL")
    fi
done

echo ""
echo "========================================="
echo " Summary: $SUCCESS/$TOTAL succeeded"
if [[ ${#FAILED[@]} -gt 0 ]]; then
    echo " Failed models:"
    for m in "${FAILED[@]}"; do
        echo "   - $m"
    done
fi
echo "========================================="
