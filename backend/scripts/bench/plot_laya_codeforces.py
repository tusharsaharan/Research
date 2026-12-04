"""Regenerate the plots in docs/research/laya-codeforces from saved results."""
import json
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import PercentFormatter
from sklearn.metrics import average_precision_score, precision_recall_curve, roc_auc_score, roc_curve

from eval_laya_codeforces import OUT, records

FIGURES = Path('docs/research/laya-codeforces/figures')
RUNS = {'laya_finetuned_v1': '146 training problems',
        'laya_fresh_v1': '13 later training problems',
        'laya_200_v1': '200 training problems'}
COLORS = {'zero_shot': '#24618a', 'fine_tuned': '#a33f19'}
NAMES = {'zero_shot': 'Zero-shot', 'fine_tuned': 'Fine-tuned'}


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def save(fig, name):
    fig.savefig(FIGURES / name, dpi=180, facecolor='white')
    plt.close(fig)


def training_losses():
    fig, ax = plt.subplots(figsize=(7.2, 4), layout='constrained')
    for key, name in RUNS.items():
        losses = read(OUT.with_name(key) / 'training_progress.json')['epoch_losses']
        ax.plot(range(1, len(losses) + 1), losses, marker='o', label=name)
    ax.set(title='Training loss for each Laya fine-tune', xlabel='Epoch',
           ylabel='Mean training cross-entropy', xticks=[1, 2, 3, 4])
    ax.legend()
    save(fig, 'training-loss.png')


def score_quality(run, results):
    roles = read(run / 'split.json')['roles']
    labels = {r['receipt']['id']: r['label'] for r in read(run / 'mapping.json')}
    ids = [k for k, role in roles.items() if role == 'test']
    y = [labels[k] for k in ids]
    fig, (roc, pr, rel) = plt.subplots(1, 3, figsize=(13, 4.2), layout='constrained')
    for key, path in [('zero_shot', 'zero_shot_predictions.jsonl'), ('fine_tuned', 'predictions.jsonl')]:
        scores = {r['id']: r['raw']['answers']['qwen_fails']['probabilities']['Fail']
                  for r in records(run / path)}
        p = [scores[k] for k in ids]
        saved = results[key]['classification']
        auc, ap = roc_auc_score(y, p), average_precision_score(y, p)
        assert abs(auc - saved['auroc']) < 1e-10 and abs(ap - saved['auprc_average_precision']) < 1e-10
        fpr, tpr, _ = roc_curve(y, p)
        precision, recall, _ = precision_recall_curve(y, p)
        color, name = COLORS[key], NAMES[key]
        roc.plot(fpr, tpr, label=f'{name} ({auc:.3f})', color=color)
        pr.step(recall, precision, where='post', label=f'{name} ({ap:.3f})', color=color)
        bins = saved['reliability']
        rel.scatter([b['predicted'] for b in bins], [b['observed'] for b in bins],
                    s=[20 + 2 * b['n'] for b in bins], color=color, alpha=.8, label=name)
    roc.plot([0, 1], [0, 1], '--', color='gray', label='Chance')
    pr.axhline(sum(y) / len(y), ls='--', color='gray', label='Failure prevalence')
    rel.plot([0, 1], [0, 1], '--', color='gray', label='Perfect calibration')
    for ax, title, x, ylabel in [(roc, 'ROC', 'False positive rate', 'True positive rate'),
                                 (pr, 'Precision–recall', 'Failure recall', 'Failure precision'),
                                 (rel, 'Reliability', 'Mean predicted failure', 'Observed failure fraction')]:
        ax.set(title=title, xlabel=x, ylabel=ylabel, xlim=(-.02, 1.02), ylim=(-.02, 1.04))
        ax.legend(fontsize=8)
    fig.suptitle('Laya trained on 200 problems · 135 held-out problems')
    save(fig, 'score-quality.png')


def routing_tradeoff(results):
    fig, axs = plt.subplots(1, 3, figsize=(13, 4.4), layout='constrained')
    for ax, (key, color) in zip(axs, COLORS.items()):
        rows = [r for r in results[key]['calibration_curve'] if r['cheap_n']]
        assert all(r['cheap_risk'] == r['cheap_failures'] / r['cheap_n'] for r in rows)
        coverage = [r['cheap_coverage'] for r in rows]
        for field, style, label in [('cheap_risk', 'o-', 'Observed risk'),
                                    ('clopper_pearson', 's--', 'Clopper–Pearson upper bound'),
                                    ('hoeffding', '^:', 'Hoeffding upper bound')]:
            ax.plot(coverage, [r[field] for r in rows], style, label=label, color=color, markersize=3)
        ax.axhline(.10, color='gray', ls='--', label='10% target')
        ax.set(title=NAMES[key] + ' threshold sweep', xlabel='Calibration coverage',
               ylabel='Qwen failure risk', xlim=(-.02, 1.03), ylim=(-.02, 1.04))
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.legend(fontsize=7, loc='lower right')
    ax = axs[2]
    for i, key in enumerate(COLORS):
        row = results[key]['fixed_half']
        counts = [row['cheap_n'] - row['cheap_failures'], row['cheap_failures'], row['premium_n']]
        left = 0
        for count, color, label in zip(counts, ('#37795b', '#b24437', '#657a92'),
                                       ('Qwen pass', 'Qwen fail', 'Premium route')):
            ax.barh(i, count, left=left, color=color, label=label if i == 0 else None)
            ax.text(left + count / 2, i, str(count), ha='center', va='center', color='white')
            left += count
    ax.set(title='Holdout routing at 0.50', xlabel='Number of problems',
           yticks=[0, 1], yticklabels=list(NAMES.values()))
    ax.invert_yaxis()
    ax.legend(fontsize=8, loc='lower center', bbox_to_anchor=(.5, -.30), ncols=3)
    fig.suptitle('Routing after training on 200 problems · 14 calibration problems')
    save(fig, 'routing-risk.png')


if __name__ == '__main__':
    FIGURES.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({'axes.spines.top': False, 'axes.spines.right': False,
                         'axes.grid': True, 'grid.alpha': .22, 'axes.axisbelow': True})
    run = OUT.with_name('laya_200_v1')
    results = read(run / 'results.json')
    training_losses()
    score_quality(run, results)
    routing_tradeoff(results)
