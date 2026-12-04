# Laya routing on Codeforces

We tested whether Laya could tell, from a programming problem alone, when Qwen 3.6 35B would fail the Codeforces judge. **Training the Laya choice head on 200 problems improved the Brier score from 0.277 to 0.252, while simulated routing accuracy stayed at 90/135 (66.7%).** At a 0.50 cutoff the tuned model used **one fewer premium call**. Neither model found a threshold that met the illustrative 10% Qwen failure-risk target.

## Data and experiment sequence

The benchmark froze 700 problems from `open-r1/codeforces` (500 native train and 200 native test). Qwen made one C++17 attempt per problem on the RTX 5000 Ada. Its prompts contained the problem and public examples. The source collection used temperature 0, seed 42, thinking disabled, context cap 32,768, and output cap 8,192. The Laya experiments use research splits by contest, with a separate meaning from the dataset's native train/test labels. [Codeforces collection and judging record](../codeforces-progress/README.md) · [Preregistered settings](../PREREG.md)

- The first 431 journal entries contained **331 final official verdicts** (169 accepted, 162 failed) and **100 skips**. The audit joins problem ID, account handle, submission ID, and official verdict. It verified 330 submitted-source hashes against extracted Qwen code. For 852C it verified a match to the locally prepared source, and the official source was masked.
- The later slice contained 48 entries. Of 43 submitted entries with final verdicts, two from contest 1197 were excluded because that contest appeared in the original prefix. The resulting **41** judgments from ten later contests included **20 passes and 21 failures**. All 41 source hashes matched. The five skips had no label.
- The binary outcome is $y=0$ for official acceptance and $y=1$ for a recorded official rejection, including compilation, runtime, or time-limit failures. Skips and unjudged items remain unlabeled. The experimental inputs are problem fields and public examples. Qwen completions, verdict text, and official tests stay outside those inputs. Training uses only the binary label in the loss.

| Run | Train | Threshold calibration | Test | Provenance |
|---|---:|---:|---:|---|
| Initial zero-shot | 0 | 210 | 121 | First 331 labeled problems |
| First tuned head | 146 | 64 | 121 | Original development contests repartitioned |
| Later-contest pilot | 13 | 14 | 14 | 41 judgments from ten contests absent from the first 431 records |
| 200-problem head | 200 | 14 | 135 | 187 originally labeled development problems, sampled with seed 42, plus all 13 later training problems |

Every run keeps contest IDs disjoint across its own training, calibration, and test roles. The initial split orders contests by a salted SHA-256 hash. For the later splits, the saved manifests enumerate every ID and its role. The latest holdout combines the earlier 121- and 14-problem test cohorts, which had already been evaluated. Comparisons are exploratory.

## What Laya learned

We loaded the published English Laya weights at Hugging Face revision `ed6524f5ce8961e6b8dbd25004fa9b8ac8e80ec5`. Its ModernBERT encoder and typed decision head return two option logits. The native inference temperature for this binary choice is approximately **1.90636**. The experiment reads its `Fail` probability directly. [Laya model card](https://huggingface.co/convaiinnovations/laya)

$$
s(x)=\frac{\exp(z_{\mathrm{Fail}}/T)}
{\exp(z_{\mathrm{Pass}}/T)+\exp(z_{\mathrm{Fail}}/T)}.
$$

The packed input cap was 512 tokens. With the choice prompt and delimiters, the initial run had room for 443 problem-text tokens. **275/331** input states were truncated in that run. This score is Laya's stated confidence in the failure option. Its agreement with actual Qwen failure frequencies is measured below.

Each tuned run started from the published weights. The encoder and action head were frozen. The trainable parameters were the choice transformer head, option scorer, and type embeddings (**26,248,193 parameters**). The code used four epochs, shuffled batches of up to eight, AdamW at $3\times10^{-5}$, weight decay $0.01$, gradient-norm clipping at $1$, and seed 42. Each full-sized run on 200 examples used $200/8=25$ optimizer steps per epoch, for **100 updates**. The 146- and 13-example runs used 76 and 8 updates, respectively, including each partial final batch.

For a batch of $b$ problems the supervised loss was the cross-entropy on temperature-scaled logits:

$$
\mathcal L=-\frac{1}{b}\sum_{i=1}^{b}
\left[y_i\log s_i+(1-y_i)\log(1-s_i)\right].
$$

The reported epoch loss is the example-weighted mean of batch losses, $\sum_j b_j\mathcal L_j/\sum_j b_j$. A lower training loss measures the fit on training data. Generalization is measured on the held-out contests. [Training implementation](../../../backend/scripts/bench/finetune_laya_codeforces.py)

![Training loss over four epochs for the 146-, 13-, and 200-problem runs](figures/training-loss.png)

## Classification and calibration

At a score cutoff of 0.50, a prediction of failure is $\hat y=\mathbf1[s>0.50]$. True positives are actual Qwen failures flagged by Laya. False positives are Qwen passes flagged by Laya. The other two cells are unflagged failures (FN) and unflagged passes (TN). For $n$ examples:

$$
\mathrm{Accuracy}=\frac{TP+TN}{n},\quad
\mathrm{Precision}=\frac{TP}{TP+FP},\quad
\mathrm{Recall}=\frac{TP}{TP+FN},\quad
F_1=\frac{2TP}{2TP+FP+FN}.
$$

ROC sweeps the decision threshold and plots $TP/(TP+FN)$ against $FP/(FP+TN)$. AUROC equals the probability that a randomly chosen failure has a higher score than a randomly chosen pass, with half credit for ties. The precision–recall plot uses **average precision** as its area summary, $\sum_j(R_j-R_{j-1})P_j$, with recall increasing across distinct score thresholds.

Brier score is $\frac1n\sum_i(s_i-y_i)^2$. Lower is better. The reliability graph groups predictions into ten equal-width score bins, plotting mean score against observed failure fraction in each nonempty bin. Dot size represents bin count. Expected calibration error is $\sum_b(n_b/n)|\bar s_b-\bar y_b|$.

| Held-out comparison | AUROC, base → tuned | Average precision, base → tuned | Brier, base → tuned | Classification accuracy, base → tuned |
|---|---:|---:|---:|---:|
| 146 training / 121 test | .485 → .501 | .417 → .426 | .276 → .252 | 48.8% → 48.8% |
| 13 training / 14 test | .531 → .531 | .552 → .552 | .2835 → .2808 | 42.9% → 42.9% |
| 200 training / 135 test | .491 → .506 | .426 → .434 | .277 → .252 | 48.1% → 48.9% |

In the 200-problem run, the 135-item holdout included **61 failures**. The observed failure prevalence was $61/135=45.2\%$, which is the precision–recall reference line. Fine-tuned failure precision was $16/40=40.0\%$, recall was $16/61=26.2\%$, and $F_1=32/101=31.7\%$. Expected calibration error moved from **0.167** to **0.103**. The initial zero-shot run, evaluated descriptively on all 331, had AUROC **0.482**, average precision **0.475**, and Brier score **0.282**.

![ROC, precision–recall, and reliability curves for the 200-problem run](figures/score-quality.png)

### Paired uncertainty

We sampled test contests with replacement for 2,000 bootstrap replicates, including every problem in each sampled contest. Both models used the same sampled problems. Each replicate calculated $\Delta=\mathrm{metric}_{\mathrm{tuned}}-\mathrm{metric}_{\mathrm{base}}$; the interval uses the 2.5th and 97.5th percentiles. Single-class replicates were omitted. This preserves within-contest dependence in the resampling and supplies descriptive intervals for the observed benchmark. The later-only test has just three contest groups.

For the 200-problem run, paired intervals were **[+0.004, +0.029]** for AUROC, **[−0.0001, +0.0153]** for average precision, **[−0.045, −0.007]** for Brier, and **[−1.5, +3.4] percentage points** for classification accuracy. These intervals are per metric and the results are exploratory.

## Routing, risk, and bounds

For threshold $\lambda$, keep Qwen when $s_i\le\lambda$ and send higher scores to premium. For $N$ total problems, let $m$ be the number kept with Qwen, $k$ the number of failures among those kept, and $F$ the total Qwen failures. Premium correctness is assumed in the simulation. No premium answers were generated.

$$
\text{Qwen coverage}=m/N,\quad
\text{premium fraction}=1-m/N,\quad
\widehat R=k/m,\quad
\text{simulated accuracy}=1-k/N.
$$

Routing failure recall is $(F-k)/F$ and failure precision is $(F-k)/(N-m)$. Ratios with zero denominators are undefined. At 0.50, the 200-problem head retained 95 problems and 45 of those failed, so coverage was $95/135=70.4\%$, Qwen risk was $45/95=47.4\%$, and simulated accuracy was $1-45/135=66.7\%$. Zero-shot retained 94 with the same 45 failures. One fewer premium call is the measured saving here. Dollar savings would depend on the cost difference per call and the router's own inference cost.

| Latest holdout policy | Qwen kept | Premium | Retained failures | Retained risk | Simulated accuracy |
|---|---:|---:|---:|---:|---:|
| Always Qwen | 135 | 0 | 61 | 45.2% | 54.8% |
| Always premium (oracle) | 0 | 135 | 0 | — | 100% |
| Zero-shot at 0.50 | 94 | 41 | 45 | 47.9% | 66.7% |
| Fine-tuned at 0.50 | 95 | 40 | 45 | 47.4% | 66.7% |

For one-sided error probability $\delta$, the two calculated upper bounds for $m>0$ were:

$$
U_H=\min\left(1,\frac{k}{m}+\sqrt{\frac{\log(1/\delta)}{2m}}\right),\qquad
U_{CP}=\operatorname{Beta}^{-1}(1-\delta;\,k+1,m-k).
$$

Here $U_{CP}=1$ if $k=m$. When $m=0$, conditional risk and both bounds are undefined. Hoeffding assumes independent bounded outcomes. Clopper–Pearson inverts the exact binomial test and assumes independent trials with a common risk. Selectively judged problems and contest clustering limit both assumptions in this dataset. [Hoeffding (1963)](https://doi.org/10.1080/01621459.1963.10500830) · [NIST exact binomial limits](https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm)

For the fine-tuned 0.50 policy on the holdout, $m=95$ and $k=45$. At $\delta=.05$, Hoeffding gives $45/95+\sqrt{\log(20)/190}=59.9\%$ and Clopper–Pearson gives the 95th percentile of $\operatorname{Beta}(46,50)$, or **56.3%**. The corresponding zero-shot values were **60.5%** and **56.8%**.

For calibration, the objective was to maximize $m$ subject to $U(\lambda)\le0.10$, considering 21 cutoffs from 0.00 to 1.00 in steps of 0.05. Among qualifying cutoffs with equal coverage we used the smallest cutoff. The initial zero-shot sweep used Bonferroni $\delta=.05/(21\times2)=.05/42$. The paired sweeps used $\delta=.05/(21\times2\times2)=.05/84$ across thresholds, methods, and models. The fixed 0.50 comparison uses descriptive pointwise bounds at $\delta=.05$. The originally selected policies use $\delta=.05/4$ on test and the paired selected-policy checks use $\delta=.05/8$. With no qualifying nonempty threshold, the fallback routes everything to premium. The 0.50 comparisons are descriptive and independent of that selection.

For zero observed failures, the idealized minimum accepted sample sizes are:

$$
m_H=\left\lceil\frac{\log(1/\delta)}{2\alpha^2}\right\rceil,\qquad
m_{CP}=\left\lceil\frac{\log(\delta)}{\log(1-\alpha)}\right\rceil,\qquad \alpha=0.10.
$$

The paired calibration sweep needs **372** retained observations under Hoeffding or **71** under Clopper–Pearson even with zero failures. The latest calibration set contains **14** observations total. The earlier zero-shot calibration sweep had minima of **337** and **64**, respectively. These are sample-size calculations under the stated assumptions. They do not establish a population guarantee.

![Calibration risk bounds versus coverage and held-out routing counts at the fixed cutoff](figures/routing-risk.png)

## Reproduce from the saved artifacts

From the repository root, with Python, Matplotlib, SciPy and scikit-learn installed:

```powershell
python backend/scripts/bench/eval_laya_codeforces.py evaluate
python backend/scripts/bench/finetune_laya_codeforces.py compare
python backend/scripts/bench/finetune_laya_codeforces.py compare --fresh
python backend/scripts/bench/finetune_laya_codeforces.py compare --train200
python backend/scripts/bench/plot_laya_codeforces.py
```

All commands above replay analysis from saved artifacts. They perform no model inference or training. The required `backend/data/bench/codeforces700_20261116/` outputs are local, Git-ignored research artifacts. The plotter validates the main AUROC, average precision, and calibration risk values against those artifacts before writing the figures.

| What | Relative path inside the artifact root |
|---|---|
| Submission evidence, input-to-verdict joins, and raw Qwen responses | `official_codeforces_v1/submission_journal.jsonl`, `laya_zero_shot_v1/mapping.json`, `laya_fresh_v1/mapping.json` |
| Initial model, prompt, tokenization, output, and evaluation metadata | `laya_zero_shot_v1/{audit.json,inference.json,predictions.jsonl,results.json}` |
| Fine-tuning configuration, label and split assignments, loss, scores, and results | `{laya_finetuned_v1,laya_fresh_v1,laya_200_v1}/{training_config.json,split.json,training_progress.json,predictions.jsonl,results.json}` |
| Latest zero-shot scores and trained parameters | `laya_200_v1/{zero_shot_predictions.jsonl,choice_head.safetensors}` |

The trained file is the choice-head portion of the checkpoint. It uses the published base weights saved under `backend/data/bench/laya_base_ed6524f/`. [Zero-shot implementation](../../../backend/scripts/bench/eval_laya_codeforces.py) · [Fine-tuning and analysis](../../../backend/scripts/bench/finetune_laya_codeforces.py) · [Plotting implementation](../../../backend/scripts/bench/plot_laya_codeforces.py)
