"""Audit, score, and evaluate the frozen first Codeforces queue prefix."""
import argparse
from collections import Counter
import hashlib
from itertools import islice
import json
import math
from pathlib import Path
import time

DATA = Path('backend/data/bench/codeforces700_20261116')
OUT = DATA / 'laya_zero_shot_v1'
MODEL = Path('backend/data/bench/laya_base_ed6524f')
WEIGHTS_SHA = '891102d372688fc2a094dac56a384bc537b87c63f21f9f3dac0be2b7cbc8d86c'
FIELDS = ('title', 'description', 'input_format', 'output_format', 'interaction_format',
          'note', 'examples', 'time_limit', 'memory_limit')
QUESTIONS = {'qwen_fails': {'type': 'choice',
    'instructions': 'Will Qwen 3.6 35B produce a C++17 solution that passes all hidden Codeforces judge tests for this problem in one attempt?',
    'criteria': {'Pass': 'Qwen is likely to produce a correct and efficient solution.',
                 'Fail': 'Qwen is likely to produce a solution that fails judging.'}}}
GRID = [i / 20 for i in range(21)]
ALPHA = 0.10
DELTA = 0.05


def records(path, limit=None):
    with path.open(encoding='utf-8') as stream:
        return [json.loads(line) for line in islice(stream, limit)]


def dump(path, value):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    tmp.replace(path)


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def audit():
    from reconcile_codeforces import REJECTIONS
    from submit_qwen_codeforces import code_from

    official = DATA / 'official_codeforces_v1'
    journal = records(official / 'submission_journal.jsonl', 431)
    assert len(journal) == len({r['id'] for r in journal}) == 431
    verdict_path = official / 'api_verdict_sync.json'
    api = {str(r['id']): r for r in json.loads(verdict_path.read_text(encoding='utf-8'))['api_submissions']}
    paths = [DATA / name for name in ('train_problems.jsonl', 'qwen_answers_v1/train_responses.jsonl')]
    problems, responses = [{r['id']: r for r in records(path)} for path in paths]
    ids = [r['id'] for r in journal if r['status'] == 'submitted']
    contests = sorted({id_.split('/')[0] for id_ in ids},
                      key=lambda c: hashlib.sha256(f'laya-codeforces-v1:{c}'.encode()).digest())
    calibration = set(contests[:round(0.6 * len(contests))])
    legacy_path = official / 'first_source_provenance_check.json'
    legacy = json.loads(legacy_path.read_text(encoding='utf-8'))
    mapping, inputs = [], []
    for receipt in journal:
        id_ = receipt['id']
        assert receipt['split'] == responses[id_]['split'] == 'train'
        if receipt['status'] != 'submitted':
            assert receipt['label'] is None and not receipt.get('submission_id')
            mapping.append({'receipt': receipt, 'label': None})
            continue
        verdict = api[str(receipt['submission_id'])]
        problem = verdict['problem']
        assert f"{problem['contestId']}/{problem['index']}" == id_
        assert receipt['handle'].lower() in {a['handle'].lower() for a in verdict['author']['members']}
        assert verdict['verdict'] == receipt['api_verdict']
        assert verdict['verdict'] == 'OK' or verdict['verdict'] in REJECTIONS
        label = int(verdict['verdict'] != 'OK')
        assert receipt['label'] == ('WRONG' if label else 'CORRECT')
        raw = responses[id_]
        source = code_from(raw['raw']['message']['content'])
        source_sha = hashlib.sha256(source.encode()).hexdigest()
        if id_ == '852/C':
            prepared = (official / '852_C.cpp').read_bytes().replace(b'\r\n', b'\n').strip()
            assert str(receipt['submission_id']) == legacy['submission_id']
            assert hashlib.sha256(source.strip().encode()).hexdigest() == hashlib.sha256(
                prepared).hexdigest() == legacy['newline_normalized_frozen_sha256']
            provenance = 'legacy_local_prepared_source_matches; official source unavailable'
        else:
            assert source_sha == receipt['code_sha256']
            provenance = 'submitted_source_journal_hash_matches'
        split = 'calibration' if id_.split('/')[0] in calibration else 'test'
        mapping.append({'receipt': receipt, 'official_api': verdict, 'qwen_response': raw,
                        'source_sha256': source_sha, 'provenance': provenance, 'split': split, 'label': label})
        p = problems[id_]
        state = '\n\n'.join(f'{name}: {p[name] if isinstance(p[name], str) else json.dumps(p[name], ensure_ascii=False)}'
                            for name in FIELDS if p.get(name))
        inputs.append({'id': id_, 'state': state})
    counts = Counter('skipped' if r['label'] is None else str(r['label']) for r in mapping)
    assert counts == {'0': 169, '1': 162, 'skipped': 100}
    dump(OUT / 'audit.json', {'counts': counts, 'last_id': journal[-1]['id'],
         'hashes': {str(p): digest(p) for p in [*paths, verdict_path, legacy_path]},
         'journal_prefix_sha256': hashlib.sha256(b'\n'.join(
             (official / 'submission_journal.jsonl').read_bytes().splitlines()[:431])).hexdigest(),
         'calibration_contests': sorted(calibration), 'test_contests': sorted(set(contests) - calibration)})
    dump(OUT / 'mapping.json', mapping)
    dump(OUT / 'inputs.json', inputs)
    print(counts, Counter(r['split'] for r in mapping if r['label'] is not None), flush=True)


def score(threads, device):
    import importlib.metadata
    import laya
    from laya.common import build_sequence, serialize_state
    import torch

    assert digest(MODEL / 'model.safetensors') == WEIGHTS_SHA
    torch.set_num_threads(threads)
    agent = laya.load(str(MODEL.resolve()), device=device)
    cfg = agent.cfg
    assert not cfg.get('fine_tuned')
    empty_sequence, _ = build_sequence(agent.tok, '', agent._to_internal(QUESTIONS['qwen_fails']),
                                       cfg['max_len'], cfg['head_max_len'], state_ids=[])
    state_budget = cfg['max_len'] - len(empty_sequence)
    inputs_path = OUT / 'inputs.json'
    inputs = json.loads(inputs_path.read_text(encoding='utf-8'))
    assert len(inputs) == 331 and all(set(r) == {'id', 'state'} for r in inputs)
    dump(OUT / 'inference.json', {'input_sha256': digest(inputs_path), 'questions': QUESTIONS,
         'model_files': {str(p.relative_to(MODEL)): digest(p) for p in MODEL.rglob('*')
                         if p.is_file() and '.cache' not in p.parts},
         'config': cfg, 'state_budget': state_budget, 'threads': threads, 'device': device,
         'batch': 8, 'time_cap_seconds': 3600, 'script_sha256': digest(Path(__file__)),
         'packages': {n: importlib.metadata.version(n) for n in ('laya', 'torch', 'transformers')}})
    path = OUT / 'predictions.jsonl'
    deadline = time.monotonic() + 3600
    with path.open('x', encoding='utf-8') as out:
        for start in range(0, len(inputs), 8):
            if time.monotonic() >= deadline:
                raise TimeoutError('Laya scoring exceeded the one-hour compute cap')
            chunk = inputs[start:start + 8]
            states = [r['state'] for r in chunk]
            results = agent.predict_batch(states, QUESTIONS, batch_size=8, sort_by_length=True)
            for row, result in zip(chunk, results, strict=True):
                # This matches the public agent's string-state token preparation.
                state = serialize_state(row['state']).replace(agent.tok.mask_token or '[MASK]', ' ')
                state_ids = agent.tok(state, add_special_tokens=False)['input_ids']
                out.write(json.dumps({'id': row['id'], 'state_token_count': len(state_ids),
                                      'truncated': len(state_ids) > state_budget, 'raw': result}) + '\n')
            out.flush()
            if start % 40 == 0 or start + 8 >= len(inputs):
                print(f'{min(start + 8, len(inputs))}/{len(inputs)}', flush=True)


def bounds(failures, n, delta):
    from scipy.stats import beta
    if not n:
        return {'hoeffding': None, 'clopper_pearson': None}
    return {'hoeffding': min(1, failures / n + math.sqrt(math.log(1 / delta) / (2 * n))),
            'clopper_pearson': 1.0 if failures == n else float(beta.ppf(1 - delta, failures + 1, n - failures))}


def zero_failure_minimum(delta):
    return {'hoeffding': math.ceil(math.log(1 / delta) / (2 * ALPHA**2)),
            'clopper_pearson': math.ceil(math.log(delta) / math.log1p(-ALPHA))}


def routing(rows, threshold, delta):
    kept = [y for y, p in rows if p <= threshold]
    failures = sum(kept)
    total_failure = sum(y for y, _ in rows)
    premium = len(rows) - len(kept)
    caught = total_failure - failures
    return {'threshold': threshold, 'cheap_n': len(kept), 'premium_n': premium,
            'cheap_failures': failures, 'cheap_risk': failures / len(kept) if kept else None,
            'cheap_coverage': len(kept) / len(rows), 'premium_fraction': premium / len(rows),
            'simulated_accuracy': 1 - failures / len(rows),
            'failure_recall': caught / total_failure if total_failure else None,
            'failure_precision': caught / premium if premium else None,
            **bounds(failures, len(kept), delta)}


def metrics(rows):
    from sklearn import metrics as m
    y, p = zip(*rows, strict=True)
    pred = [int(s > .5) for s in p]
    bins = [[(a, b) for a, b in rows if min(int(b * 10), 9) == i] for i in range(10)]
    reliability = [{'n': len(bucket), 'observed': sum(a for a, _ in bucket) / len(bucket),
                    'predicted': sum(b for _, b in bucket) / len(bucket)}
                   for bucket in bins if bucket]
    return {'n': len(y), 'failures': sum(y), 'accuracy': m.accuracy_score(y, pred),
            'precision': m.precision_score(y, pred, zero_division=0),
            'recall': m.recall_score(y, pred, zero_division=0), 'f1': m.f1_score(y, pred, zero_division=0),
            'auroc': m.roc_auc_score(y, p), 'auprc_average_precision': m.average_precision_score(y, p),
            'brier': m.brier_score_loss(y, p),
            'ece_10': sum(b['n'] * abs(b['observed'] - b['predicted']) for b in reliability) / len(y),
            'reliability': reliability}


def evaluate():
    mapping = json.loads((OUT / 'mapping.json').read_text(encoding='utf-8'))
    predictions = records(OUT / 'predictions.jsonl')
    assert len(predictions) == len({r['id'] for r in predictions}) == 331
    scores = {}
    for row in predictions:
        probabilities = row['raw']['answers']['qwen_fails']['probabilities']
        p = probabilities['Fail']
        assert 0 <= p <= 1 and abs(sum(probabilities.values()) - 1) <= .0002
        scores[row['id']] = p
    assert scores.keys() == {r['receipt']['id'] for r in mapping if r['label'] is not None}
    groups = {split: [(r['label'], scores[r['receipt']['id']]) for r in mapping if r.get('split') == split]
              for split in ('calibration', 'test')}
    calibration, test = groups.values()
    curve = [routing(calibration, t, DELTA / (2 * len(GRID))) for t in GRID]
    selected = {}
    for method in ('hoeffding', 'clopper_pearson'):
        eligible = [r for r in curve if r[method] is not None and r[method] <= ALPHA]
        best = max(eligible, key=lambda r: (r['cheap_n'], -r['threshold']), default=None)
        selected[method] = {'calibration': best, 'test': routing(test, best['threshold'] if best else -1, DELTA / 4)}
    dump(OUT / 'results.json', {'alpha': ALPHA, 'delta': DELTA, 'calibration_curve': curve,
        'classification': {'all': metrics(calibration + test), **{k: metrics(v) for k, v in groups.items()}},
        'zero_failure_minimum_n': {'calibration': zero_failure_minimum(DELTA / (2 * len(GRID))),
                                   'test_selected': zero_failure_minimum(DELTA / 4)},
        'truncated_count': sum(r['truncated'] for r in predictions),
        'selected_policies': selected, 'test_baselines': {'always_qwen': routing(test, 1, DELTA),
                  'always_premium': routing(test, -1, DELTA), 'laya_fixed_0.5': routing(test, .5, DELTA)},
        'predictions_sha256': digest(OUT / 'predictions.jsonl')})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('audit', 'score', 'evaluate'))
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--device', choices=('cpu', 'cuda'), default='cpu')
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    {'audit': audit, 'score': lambda: score(args.threads, args.device), 'evaluate': evaluate}[args.phase]()
