"""Fine-tune published Laya's choice head and compare on the frozen contest holdout."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import random

from eval_laya_codeforces import (
    ALPHA, DELTA, FIELDS, GRID, MODEL, OUT, QUESTIONS, WEIGHTS_SHA, digest, dump, metrics, records, routing,
)

RUN = OUT.with_name('laya_finetuned_v1')
SEED = 42
EPOCHS = 4
BATCH = 8
LR = 3e-5
PARAMETER_PREFIXES = ('head.', 'scorer.', 'type_emb.')


def prepare():
    audit = json.loads((OUT / 'audit.json').read_text(encoding='utf-8'))
    mapping = json.loads((OUT / 'mapping.json').read_text(encoding='utf-8'))
    inputs = json.loads((OUT / 'inputs.json').read_text(encoding='utf-8'))
    labels = {r['receipt']['id']: r['label'] for r in mapping if r['label'] is not None}
    contests = sorted(audit['calibration_contests'])
    random.Random(SEED).shuffle(contests)
    training = set(contests[:30])
    calibration = set(contests[30:])
    holdout = set(audit['test_contests'])
    assert not (training & calibration or training & holdout or calibration & holdout)
    splits = {}
    for row in inputs:
        contest = row['id'].split('/')[0]
        splits[row['id']] = 'train' if contest in training else 'calibration' if contest in calibration else 'test'
        assert contest in training | calibration | holdout and set(row) == {'id', 'state'}
    assert len(splits) == len(labels) == 331 and splits.keys() == labels.keys()
    training_rows = [{**r, 'label': labels[r['id']]} for r in inputs if splits[r['id']] == 'train']
    inference_rows = [r for r in inputs if splits[r['id']] != 'train']
    dump(RUN / 'train.json', training_rows)
    dump(RUN / 'inference_inputs.json', inference_rows)
    dump(RUN / 'split.json', {'roles': splits, 'input_sha256': digest(OUT / 'inputs.json'),
         'counts': {role: Counter(str(labels[id_]) for id_, p in splits.items() if p == role)
                    for role in ('train', 'calibration', 'test')}})
    print(Counter(splits.values()), flush=True)


def prepare_fresh():
    from reconcile_codeforces import REJECTIONS
    from submit_qwen_codeforces import code_from

    data = OUT.parent
    journal = data / 'official_codeforces_v1/submission_journal.jsonl'
    rows = records(journal, 479)
    assert len(rows) == len({r['id'] for r in rows}) == 479
    old_contests = {r['id'].split('/')[0] for r in rows[:431]}
    api_path = RUN / 'api_history.json'
    api = {str(r['id']): r for r in json.loads(api_path.read_text(encoding='utf-8-sig'))['result']}
    problems_path = data / 'train_problems.jsonl'
    responses_path = data / 'qwen_answers_v1/train_responses.jsonl'
    problems, responses = [{r['id']: r for r in records(path)} for path in (problems_path, responses_path)]
    inputs, audit, labels = [], [], {}
    for row in rows[431:]:
        key = row['id']
        contest = key.split('/')[0]
        verdict = api.get(str(row.get('submission_id')))
        if row['status'] == 'not_submitted':
            reason = 'no submission'
        elif contest in old_contests:
            reason = 'contest exposed in initial 431'
        else:
            assert verdict and str(verdict['id']) == str(row['submission_id'])
            problem = verdict['problem']
            assert f"{problem['contestId']}/{problem['index']}" == key
            assert row['handle'] in {a['handle'] for a in verdict['author']['members']}
            official = verdict.get('verdict')
            if official == 'OK' or official in REJECTIONS:
                response = responses[key]
                source = code_from(response['raw']['message']['content'])
                assert source and hashlib.sha256(source.encode()).hexdigest() == row['code_sha256']
                labels[key] = int(official != 'OK')
                assert row.get('label') in (None, 'WRONG' if labels[key] else 'CORRECT')
                state = '\n\n'.join(f'{name}: {problems[key][name] if isinstance(problems[key][name], str) else json.dumps(problems[key][name], ensure_ascii=False)}'
                                    for name in FIELDS if problems[key].get(name))
                inputs.append({'id': key, 'state': state})
                audit.append({'receipt': row, 'official_api': verdict, 'label': labels[key],
                              'qwen_response': response})
                continue
            reason = 'no final binary verdict'
        audit.append({'receipt': row, 'official_api': verdict, 'excluded': reason})
    contests = sorted({r['id'].split('/')[0] for r in inputs})
    assert len(contests) == 10
    random.Random(SEED).shuffle(contests)
    roles = {c: 'train' if i < 5 else 'calibration' if i < 7 else 'test'
             for i, c in enumerate(contests)}
    splits = {r['id']: roles[r['id'].split('/')[0]] for r in inputs}
    counts = {role: Counter(str(labels[k]) for k, p in splits.items() if p == role)
              for role in ('train', 'calibration', 'test')}
    dump(RUN / 'mapping.json', audit)
    dump(RUN / 'split.json', {'roles': splits, 'counts': counts, 'contests': roles,
         'source_sha256': {str(p): digest(p) for p in (journal, api_path, problems_path, responses_path)}})
    dump(RUN / 'train.json', [{**r, 'label': labels[r['id']]} for r in inputs if splits[r['id']] == 'train'])
    dump(RUN / 'inference_inputs.json', [r for r in inputs if splits[r['id']] != 'train'])
    print(counts, roles, flush=True)


def write_predictions(agent, inputs, path, questions=QUESTIONS):
    with path.open('x', encoding='utf-8') as output:
        for start in range(0, len(inputs), BATCH):
            chunk = inputs[start:start + BATCH]
            predictions = agent.predict_batch([r['state'] for r in chunk], questions, batch_size=BATCH)
            for row, raw in zip(chunk, predictions, strict=True):
                output.write(json.dumps({'id': row['id'], 'raw': raw}) + '\n')


def prepare_200():
    fresh = OUT.with_name('laya_fresh_v1')
    old_inputs = OUT / 'inputs.json'
    old_mapping = OUT / 'mapping.json'
    fresh_train = fresh / 'train.json'
    fresh_inputs = fresh / 'inference_inputs.json'
    fresh_mapping = fresh / 'mapping.json'
    fresh_split = fresh / 'split.json'
    read = lambda path: json.loads(path.read_text(encoding='utf-8'))
    mapping = [r for path in (old_mapping, fresh_mapping) for r in read(path)
               if r.get('label') is not None]
    labels = {r['receipt']['id']: r['label'] for r in mapping}
    assert len(labels) == len(mapping) == 372
    old_roles = {r['receipt']['id']: r['split'] for r in mapping if 'split' in r}
    old = read(old_inputs)
    candidates = sorted((r for r in old if old_roles[r['id']] == 'calibration'), key=lambda r: r['id'])
    recent_train = read(fresh_train)
    assert len(candidates) == 210 and len(recent_train) == 13
    train_rows = [{**r, 'label': labels[r['id']]} for r in random.Random(SEED).sample(candidates, 187)]
    train_rows.extend(recent_train)
    old_test = [r for r in old if old_roles[r['id']] == 'test']
    recent_inputs = read(fresh_inputs)
    inference = old_test + recent_inputs
    fresh_roles = read(fresh_split)['roles']
    roles = {**{r['id']: 'train' for r in train_rows}, **{r['id']: 'test' for r in old_test},
             **{r['id']: fresh_roles[r['id']] for r in recent_inputs}}
    cohorts = {**{r['id']: 'original_holdout' for r in old_test},
               **{r['id']: 'later_holdout' for r in recent_inputs if fresh_roles[r['id']] == 'test'}}
    counts = Counter(roles.values())
    assert counts == {'train': 200, 'calibration': 14, 'test': 135}
    groups = [{k.split('/')[0] for k, role in roles.items() if role == target}
              for target in ('train', 'calibration', 'test')]
    assert sum(map(len, groups)) == len(set.union(*groups))
    dump(RUN / 'train.json', train_rows)
    dump(RUN / 'inference_inputs.json', inference)
    dump(RUN / 'mapping.json', [r for r in mapping if r['receipt']['id'] in roles])
    dump(RUN / 'split.json', {'roles': roles, 'test_cohorts': cohorts, 'counts': counts,
         'unused_development': sorted({r['id'] for r in candidates} - roles.keys()),
         'source_sha256': {str(p): digest(p) for p in
                           (old_inputs, old_mapping, fresh_train, fresh_inputs, fresh_mapping, fresh_split)}})
    print(counts, 'training labels', Counter(r['label'] for r in train_rows), flush=True)


def train(run=None, questions=QUESTIONS, *, score_base=False):
    import importlib.metadata

    import laya
    from laya.common import collate_items
    from safetensors.torch import save_file
    import torch

    run = RUN if run is None else run
    torch.manual_seed(SEED)
    torch.set_num_threads(4)
    assert torch.cuda.is_available() and digest(MODEL / 'model.safetensors') == WEIGHTS_SHA
    agent = laya.load(str(MODEL.resolve()), device='cuda')
    model = agent.model
    active = {}
    for name, param in model.named_parameters():
        trainable = name.startswith(PARAMETER_PREFIXES)
        param.requires_grad_(trainable)
        if trainable:
            active[name] = param
    assert active
    train_path = run / 'train.json'
    infer_path = run / 'inference_inputs.json'
    train_rows = json.loads(train_path.read_text(encoding='utf-8'))
    inference_rows = json.loads(infer_path.read_text(encoding='utf-8'))
    assert all(set(r) == {'id', 'state', 'label'} and r['label'] in (0, 1) for r in train_rows)
    assert all(set(r) == {'id', 'state'} for r in inference_rows)
    assert not ({r['id'] for r in train_rows} & {r['id'] for r in inference_rows})
    if score_base or run.name in ('laya_fresh_v1', 'laya_200_v1'):
        write_predictions(agent, inference_rows, run / 'zero_shot_predictions.jsonl', questions)
        torch.manual_seed(SEED)
    model.train()
    model.encoder.eval()
    qid, question = next(iter(questions.items()))
    internal = {qid: agent._to_internal(question)}
    items = [agent._encode_state(r['state'], [qid], internal) for r in train_rows]
    temp = agent.temperature_by_options['choice:2']
    optimizer = torch.optim.AdamW(active.values(), lr=LR, weight_decay=.01)
    config = {'seed': SEED, 'epochs': EPOCHS, 'batch_size': BATCH, 'learning_rate': LR,
              'choice_temperature': temp, 'trainable_parameters': sum(p.numel() for p in active.values()),
              'model_files': {str(p.relative_to(MODEL)): digest(p) for p in MODEL.rglob('*') if p.is_file()
                              and not any(s.endswith(('.part', '.archive')) for s in p.parts)},
              'script_sha256': digest(Path(__file__)), 'train_sha256': digest(train_path),
              'inference_input_sha256': digest(infer_path), 'device': torch.cuda.get_device_name(),
              'packages': {n: importlib.metadata.version(n) for n in ('laya', 'torch', 'transformers')}}
    dump(run / 'training_config.json', {**config, 'questions': questions})
    losses = []
    for epoch in range(EPOCHS):
        order = list(range(len(items)))
        random.Random(SEED + epoch).shuffle(order)
        total = 0.0
        for start in range(0, len(order), BATCH):
            batch_ids = order[start:start + BATCH]
            batch = collate_items([items[i] for i in batch_ids], agent.tok.pad_token_id)
            model_inputs = [batch[k].to(agent.device) for k in ('input_ids', 'attention_mask',
                                                               'marker_pos', 'marker_mask', 'qtype')]
            labels = torch.tensor([train_rows[i]['label'] for i in batch_ids], device=agent.device)
            optimizer.zero_grad(set_to_none=True)
            logits, _ = model(*model_inputs)
            loss = torch.nn.functional.cross_entropy(logits / temp, labels)
            assert torch.isfinite(loss)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(active.values(), 1.0, error_if_nonfinite=True)
            optimizer.step()
            total += loss.item() * len(batch_ids)
        losses.append(total / len(items))
        dump(run / 'training_progress.json', {'epoch_losses': losses})
        print(f'Epoch {epoch + 1}/{EPOCHS} loss {losses[-1]:.5f}', flush=True)
    checkpoint = run / 'choice_head.safetensors'
    temporary = checkpoint.with_suffix('.tmp')
    save_file({k: p.detach().cpu().contiguous() for k, p in active.items()}, temporary)
    temporary.replace(checkpoint)
    model.eval()
    write_predictions(agent, inference_rows, run / 'predictions.jsonl', questions)
    print(f'Scored {len(inference_rows)} calibration and test items', flush=True)


def compare():
    import numpy as np
    from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

    split_data = json.loads((RUN / 'split.json').read_text(encoding='utf-8'))
    split = split_data['roles']
    cohorts = split_data.get('test_cohorts', {})
    fresh = RUN.name in ('laya_fresh_v1', 'laya_200_v1')
    mapping = json.loads(((RUN if fresh else OUT) / 'mapping.json').read_text(encoding='utf-8'))
    labels = {r['receipt']['id']: r['label'] for r in mapping if r.get('label') is not None}
    keys = {p: [k for k, role in split.items() if role == p] for p in ('calibration', 'test')}
    scores = {}
    output = {}
    baseline = RUN / 'zero_shot_predictions.jsonl' if fresh else OUT / 'predictions.jsonl'
    for name, path in [('zero_shot', baseline), ('fine_tuned', RUN / 'predictions.jsonl')]:
        raw = records(path)
        scores[name] = {r['id']: r['raw']['answers']['qwen_fails']['probabilities']['Fail'] for r in raw}
        assert len(raw) == len(scores[name])
        assert all(0 <= p <= 1 for p in scores[name].values())
        cal, test = [[(labels[k], scores[name][k]) for k in keys[p]] for p in ('calibration', 'test')]
        curve = [routing(cal, t, DELTA / (4 * len(GRID))) for t in GRID]
        policies = {}
        for method in ('clopper_pearson', 'hoeffding'):
            eligible = [r for r in curve if r[method] is not None and r[method] <= ALPHA]
            chosen = max(eligible, key=lambda r: (r['cheap_n'], -r['threshold']), default=None)
            policies[method] = {'calibration': chosen,
                                'test': routing(test, chosen['threshold'] if chosen else -1, DELTA / 8)}
        output[name] = {'classification': metrics(test), 'calibration_curve': curve,
                        'policies': policies, 'fixed_half': routing(test, .5, DELTA),
                        'predictions_sha256': digest(path)}
        if cohorts:
            output[name]['test_cohorts'] = {}
            for cohort in sorted(set(cohorts.values())):
                rows = [(labels[k], scores[name][k]) for k, c in cohorts.items() if c == cohort]
                output[name]['test_cohorts'][cohort] = {'classification': metrics(rows),
                                                        'fixed_half': routing(rows, .5, DELTA)}
    by_contest = defaultdict(list)
    for k in keys['test']:
        by_contest[k.split('/')[0]].append(k)
    clusters = list(by_contest.values())
    rng = random.Random(SEED)
    measures = {'accuracy': lambda y, p: np.mean(np.asarray(y) == (np.asarray(p) > .5)),
                'auroc': roc_auc_score, 'average_precision': average_precision_score, 'brier': brier_score_loss}
    differences = defaultdict(list)
    for _ in range(2000):
        ks = [k for cluster in rng.choices(clusters, k=len(clusters)) for k in cluster]
        y = [labels[k] for k in ks]
        if len(set(y)) < 2:
            continue
        zero, fine = ([scores[name][k] for k in ks] for name in ('zero_shot', 'fine_tuned'))
        for name, measure in measures.items():
            differences[name].append(measure(y, fine) - measure(y, zero))
    output['paired_contest_bootstrap_delta_95'] = {
        k: {'low': float(np.quantile(values, .025)), 'high': float(np.quantile(values, .975)),
            'replicates': len(values)} for k, values in differences.items()}
    output['choice_head_sha256'] = digest(RUN / 'choice_head.safetensors')
    dump(RUN / 'results.json', output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('prepare', 'train', 'compare'))
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument('--fresh', action='store_true')
    variant.add_argument('--train200', action='store_true')
    args = parser.parse_args()
    if args.fresh:
        RUN = OUT.with_name('laya_fresh_v1')
    if args.train200:
        RUN = OUT.with_name('laya_200_v1')
    RUN.mkdir(exist_ok=True)
    preparation = prepare_200 if args.train200 else prepare_fresh if args.fresh else prepare
    {'prepare': preparation, 'train': train, 'compare': compare}[args.phase]()
