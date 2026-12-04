# Hinglish compression research

Primary goal: a defensible research paper on Roman-script Hinglish context
compression. A language-conditional model router and web gateway form a separate
supporting track. Research results, prototype behavior and historical pilots are
not interchangeable.

## Read the project explanation

The current report explains the datasets, baselines, implementation, training,
results, failures, limitations and conclusions in plain English:

- [Project report (PDF)](output/pdf/Hinglish-Compressor-Explained.pdf)
- [Editable report (Markdown)](outputs/01a1bfe0-4611-7052-8d83-ed5711b41950/Hinglish-Compressor-Explained.md)

The implementation and fixed AI-only study are complete. The original goal of
establishing a better, faster compressor was not achieved. Raw run data, model
patches and internal evidence ZIPs are retained locally; they are not included
in this repository push. Their checksums remain in the research receipts.

## Current continuation — 16 November 2026

**AI-only delivery finalized:** the owner has chosen to proceed without human
review. No manual review or file editing is required for this delivery.
See the [final report](docs/research/COMPRESSOR_AI_ONLY_FINAL.md) and
[machine-readable closeout](docs/research/COMPRESSOR_AI_ONLY_FINAL.json).
The completed experiments do not establish a student-quality or speed advantage.

The 500-row GPU-assisted AI review is complete:
[current AI labels](docs/annotation/belebele_cm_ai_reviewed.csv),
[corrected workbook](outputs/01a1bfe0-4611-7052-8d83-ed5711b41950/belebele_ai_review_corrected.xlsx),
and the final report above.
Human-review fields remain distinct from AI judgments.

Native-token Mistral development evaluation, XProvence/LLMLingua-2 baselines,
negative controls, and a fixed neural distillation run are complete. Both tested
students underperform their baselines; no end-to-end speedup or fresh-test
superiority is established. The original serving defaults are unchanged.
See [complete results and task ledger](docs/research/COMPRESSOR_STATUS_20261116.md)
for counts, confidence intervals, timing limits, failures, and remaining gates.

## Historical full-pool evidence — 7 November 2026

The strongest completed compressor is an **opt-in Qwen3.6-35B evidence ranker**:
question + numbered source spans -> ranked span IDs -> original-text packing.
The ranker never receives the answer options or gold answer. Implementation:
[`qwen_evidence.py`](backend/src/gateway/modules/m2_compressor/qwen_evidence.py).

The completed development campaign contains **900 questions / 488 source
passages**, 21 conditions and four Qwen answer models: **75,600 answer records**
(including exact-prompt reuse). At the primary 0.50 retained-context target:

| Answer model | Original accuracy | Strict BM25 | LLMLingua-2 large | 35B span ranker |
|---|---:|---:|---:|---:|
| Qwen3.5 4B | 69.11% | 58.67% | 60.44% | 63.44% |
| Qwen3.6 35B | 79.56% | 65.78% | 71.22% | 71.78% |
| Qwen3.8 27B | 83.11% | 68.89% | 72.67% | 75.00% |
| Qwen3.5 9B | 74.22% | 60.78% | 62.22% | 68.11% |

Source: [`verified_review.json`](backend/data/bench/hinglish_scaleup_full_20261029/verified_review.json),
regenerated and checked against raw hashes, scores and token counts on 7 November.
The [full results](backend/data/bench/hinglish_scaleup_full_20261029/RESULTS.md)
retain all budgets, uncertainty and failures. These are **exploratory results**:

- Every QA item has historical evaluation exposure. The 666 questions outside
  the latest selection sources are not a fresh test set.
- All four answer models are Qwen-family; the ranker is from that family too.
- Caps use the Qwen2.5 reference tokenizer. Other models receive fixed-text
  transfer, not their own matched native-token budgets.
- At target 0.50, actual context retention averages 44.8%; full-prompt retention
  is 68.8% for the first answer model. Context savings are not total-system savings.
- The ranker beats strict BM25 and the same-packing lexical control, but its
  advantage over LLMLingua-2 large is less consistent. Paired passage-bootstrap
  intervals are exploratory and unadjusted for multiple comparisons.
- Ranker overhead exceeds measured generation savings. Quality remains below
  uncompressed input; there is no established lossless or end-to-end speedup claim.
- The separate 10,000-text COMI-LINGUA stress study has no QA gold. It exposes
  dropped negations/numbers, clipping and punctuation-only output. Its original
  Roman texts and derived romanizations are separate strata.

The 500-row Belebele annotation sheet and 3,491-row router verification sheet
have no completed human-verification fields in the saved copies. Recover any
external annotations before treating either corpus as human-validated.

## Future research beyond the closed AI-only delivery

1. Build the annotation protocol and fresh source-family-disjoint data; reserve
   a sealed test before further selection. Start a small development annotation
   pilot and determine final test size by passage-clustered power simulation.
2. Reuse the completed GPU evidence and shared-lock tooling. The 32 GB RTX 5000
   Ada continuation is complete; do not duplicate finished campaigns.
3. Interpret the completed native-token Mistral/strong-baseline comparison
   conservatively. It is exposed development and does not replace sealed
   confirmation; the Gemma download was unavailable at the proxy.
4. Repair evidence-unit selection and prefix fallback; test retrieval versus
   relational-span preservation separately. Evaluate a cheap student ranker
   against the existing 35B teacher, strong baselines and identical packing.
5. Freeze one candidate, primary budget, hypotheses, failure policy and analysis;
   evaluate once on the fresh human-validated test. Measure full prompts, outputs,
   compression + inference time, and a practical quality/efficiency tradeoff.

This is a prospective plan, not a new preregistration. The working contribution
is code-mixed evidence preservation under spelling variation, negation and
relational dependencies. Generic multilingual pruning or distillation alone is
not an established novelty claim; see the [literature review](docs/research/HINGLISH_LITERATURE_2026-10-29.md).

## Router track

The gateway, learned scorer and per-language certification implementation exist.
Historical paired-GSM8K results and train-only v2 improvements are supporting
evidence, not compressor validation. The selected pair-2 GBM candidate is
uncertified; the pair-1 artifact currently routes all its calibration examples
cheap at alpha 0.10. Preserve the 30/10/60 scorer_train/pilot/cert split and opt-in
v2 policy. Audit model bindings and repeated daily certification before any new
serving claim. See [paired router results](backend/data/bench/router_baselines_table_paired_gsm8k.md).

### Experimental Laya router

To run the same mixed-domain Laya checkpoint as the local demo, run these commands from the project root in an activated Python environment.

```sh
python -m pip install -e "./backend[laya]"
python backend/scripts/setup_laya.py
```

The setup command downloads the pinned public Laya base from Hugging Face and the fine-tuned head from the [GitHub release](https://github.com/tusharsaharan/Research/releases/tag/laya-router-v1). It writes the files to the gateway's default paths and verifies their SHA-256 checksums. The first download takes about 950 MB, plus the Python dependencies. If interrupted, run the same command again to reuse the Hugging Face cache and any verified files. Add `--variant both` to install the [Codeforces-only head](docs/research/laya-codeforces/README.md) too. Add `--check` to verify the requested variant's existing files. Laya uses CPU by default. Set `GATEWAY_LAYA_DEVICE=cuda` on a CUDA-capable host with the appropriate PyTorch build.

For the mixed-domain demo on Windows PowerShell, start the backend from the project root with:

```powershell
$env:GATEWAY_LAYA_MODE = "dry_run"
$env:GATEWAY_LAYA_VARIANT = "general"
$env:GATEWAY_DRY_RUN = "true"
$env:GATEWAY_CHEAP__MODEL = "qwen3.6:35b"
$env:GATEWAY_CHEAP__BASE_URL = "http://localhost:11434/v1"
cd backend
python -m uvicorn gateway.modules.m5_gateway.main:app --host 127.0.0.1 --port 8000
```

The mock demo runs Laya locally and can start without Ollama, Qwen weights, or API keys. In a second terminal at the project root, run `npm install` once and then `npm run dev:frontend`. Open [the demo](http://localhost:8080/demo) and select **Arithmetic** to see the Laya score and chosen tier.

- `GATEWAY_LAYA_MODE=off` is the default.
- `GATEWAY_LAYA_MODE=shadow` shows the experimental recommendation and failure score in
  `x_gateway.laya_routing` and the demo UI. The existing cascade dispatches each request.
- `GATEWAY_LAYA_MODE=dry_run` uses Laya to choose which mock model answers. Set
  `GATEWAY_DRY_RUN=true`, `GATEWAY_CHEAP__MODEL=qwen3.6:35b`, and
  `GATEWAY_CHEAP__BASE_URL=http://localhost:11434/v1` for the nested model configuration.
  The demo uses mock clients and reports a cutoff of 0.50.

The scorer uses the original user text. For comparison with the Codeforces benchmark, send
the problem-only text with the saved input format. Laya estimates failure for
`qwen3.6:35b`; the experiment did not establish a live serving threshold. The gateway
verifies the base checkpoint and head hashes before first use. Set `GATEWAY_LAYA_BASE_PATH`
and `GATEWAY_LAYA_HEAD_PATH` if your copies of the artifacts live outside the default
`backend/data/bench/` paths.

Set `GATEWAY_LAYA_VARIANT=general` to use the mixed-domain pilot in either experimental
mode. It uses the same published base and a separately pinned head trained on judged
Codeforces, scored GSM8K, and weakly labeled routine writing and Hinglish conversation
prompts. Override its local artifact path with `GATEWAY_LAYA_GENERAL_HEAD_PATH`.
Its manifest and results are under `backend/data/bench/codeforces700_20261116/laya_general_v1/`.

## Reproduction and project entry points

- [Raw evidence snapshot and checksum manifest](https://github.com/tusharsaharan/Research/releases/tag/evidence-2026-11-07)
  preserve benchmark and legacy router-track data; credentials, runtime/test
  caches and runtime logs are excluded. Dataset licenses remain applicable.
- Download the release's 14 ZIP parts, parts manifest and restore helper; run
  `python restore-research-evidence.py` to verify and join them. Extract the
  resulting ZIP into the repository root, then run
  `python backend/scripts/bench/review_hinglish_scaleup.py --data backend/data/bench/hinglish_scaleup_full_20261029`.
  This verifies saved evidence without model inference.
- [Backend setup](backend/README.md), [benchmark scripts](backend/scripts/bench/README.md),
  [roadmap](docs/progress/ROADMAP.md), [preregistration history](docs/research/PREREG.md),
  [handoff log](docs/progress/AGENT_LOG.md).
- Frontend: `npm run dev:frontend`; targeted tests: `npm run test -- src/lib/__tests__/hinglish.test.ts`.

Older slides, thesis material and study plans describe earlier tasks and stages.
Use the dated evidence above for the current compressor direction.
