"""Train the Laya choice head on judged code, scored math, and routine conversation."""
import argparse
from collections import Counter
from decimal import Decimal
import json
from pathlib import Path
import random
import re

from eval_laya_codeforces import OUT, digest, dump, metrics, records
from finetune_laya_codeforces import train

RUN = OUT.with_name('laya_general_v1')
QUESTIONS = {'qwen_fails': {'type': 'choice',
    'instructions': ('Can Qwen 3.6 35B answer this user request correctly in one attempt? For a programming '
                     'problem, require a working C++17 solution. For a math question, require the correct '
                     'answer. For ordinary conversation, require a useful, on-topic response.'),
    'criteria': {'Pass': 'Qwen is likely to meet the request correctly without a premium model.',
                 'Fail': 'Qwen is likely to give an incorrect, incomplete, or unusable answer.'}}}
NUMERIC = re.compile(r'####\s*([+-]?[\d,]+(?:\.\d+)?)\s*[.!]?\s*(?:\*\*)?\s*$')
ROUTINE = re.compile(r'^(write|draft|suggest|list|name|give me|brainstorm|make up|create)\b', re.I)
EXCLUDE = re.compile(r'\b(violence|kill|suicide|rape|weapon|diagnos\w*|medical|lawyer|lawsuit|'
                     r'investment|stocks?|prescription|drugs?|politic\w*|attack|sex\w*|hacking|'
                     r'sanction\w*|poison|gambl\w*)\b', re.I)
HINGLISH = (
    'Yaar, dost ko kal milne ke liye ek short sa message likh do.',
    'Aaj baarish ho rahi hai. Ghar pe time pass karne ke teen ideas do.',
    'Meri classmate ka birthday hai. Ek friendly wish likh do.',
    'Yeh line thodi polite bana do: mujhe abhi answer chahiye.',
    'Kal ke picnic group ke liye kuch funny names suggest karo.',
    'Mummy ko bataana hai ki main dinner se pehle aa jaunga. Short message likho.',
    'Mujhe room saaf karna shuru karna hai. Ek simple checklist de do.',
    'Mere chhote bhai ko good luck bolne ke liye ek line likho.',
    'Office se late ho jaunga. Ghar ke group ke liye ek message bana do.',
    'Ek friendly reply do jab koi bole ki aaj mil nahi sakta.',
    'Sunday ko friends ke saath karne layak teen boring-free activities batao.',
    'Bus stop par wait kar raha hoon. Dost ko ek casual update likho.',
    'Shaam ko padosi se cheeni udhaar maangni hai. Ek polite line likho.',
    'Mere friend ne coffee pilayi. Thank you bolne ke liye do lines do.',
    'Apni team ko lunch break ke baad wapas aane ka short reminder likho.',
    'Didi ko new plant ke saath dene ke liye ek cute note bana do.',
    'Aaj chhutti hai. Family ke saath ghar par teen games suggest karo.',
    'Teacher ko kal ke session ke liye thanks bolne ka short message likho.',
    'Ek catchy naam batao meri sketchbook ke liye.',
    'Group ko batao ki shaam ka plan ek ghanta postpone ho gaya hai.',
)


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def sample(items, size, seed):
    return random.Random(seed).sample(sorted(items, key=lambda r: r['id']), size)


def normalize(text):
    return ' '.join(text.casefold().split())


def row(id_, state, label, domain):
    return dict(id=id_, state=state, label=label, domain=domain)


def numeric(text):
    match = NUMERIC.search(text.strip())
    return Decimal(match[1].replace(',', '')) if match else None


def gsm_rows(split):
    import pyarrow.parquet as pq

    source = RUN / f'gsm_{split}.parquet'
    generated = OUT.parent.parent / 'gsm8k_20261116' / f'{split}_responses.jsonl'
    questions = pq.read_table(source).to_pylist()
    output, counters = [], Counter()
    for i, (reference, attempt) in enumerate(zip(questions, records(generated), strict=True)):
        assert attempt['id'] == f'{split}-{i:05d}'
        assert normalize(attempt['question']) == normalize(reference['question'])
        if not 1 <= reference['answer'].count('<<') <= 3:
            continue
        raw = attempt['raw']
        assert raw['model'] == 'qwen3.6:35b'
        gold = numeric(reference['answer'])
        actual = numeric(raw['message']['content'])
        assert gold is not None
        if actual is None:
            counters['unparseable'] += 1
            continue
        counters['parseable'] += 1
        output.append(row(f'gsm8k:{attempt["id"]}', attempt['question'], int(actual != gold), 'gsm8k'))
    return output, counters, [source, generated]


def prepare():
    code_run = OUT.with_name('laya_200_v1')
    paths = [code_run / name for name in ('train.json', 'inference_inputs.json', 'mapping.json', 'split.json')]
    code_train, code_inputs, code_mapping, code_split = map(read, paths)
    code_labels = {r['receipt']['id']: r['label'] for r in code_mapping}
    roles = code_split['roles']
    training = [row(f'codeforces:{r["id"]}', r['state'], r['label'], 'codeforces') for r in code_train]
    test = [row(f'codeforces:{r["id"]}', r['state'], code_labels[r['id']], 'codeforces')
            for r in code_inputs if roles[r['id']] == 'test']

    gsm_train, gsm_train_counters, train_sources = gsm_rows('train')
    gsm_test, gsm_test_counters, test_sources = gsm_rows('test')
    training.extend(sample([r for r in gsm_train if r['label'] == 0], 120, 42))
    training.extend(sample([r for r in gsm_train if r['label'] == 1], 40, 43))
    gsm_exposed = {normalize(r['state']) for r in gsm_train}
    test.extend(sample([r for r in gsm_test if normalize(r['state']) not in gsm_exposed], 100, 44))

    dolly_path = RUN / 'dolly.jsonl'
    routine = {}
    for i, entry in enumerate(records(dolly_path)):
        text = entry['instruction'].strip()
        if (entry['category'] in ('creative_writing', 'brainstorming') and not entry['context'].strip()
                and 24 <= len(text) <= 180 and ROUTINE.search(text) and not EXCLUDE.search(text)):
            routine.setdefault(normalize(text), row(f'dolly:{i}', text, 0, 'routine_dolly'))
    chosen = sample(list(routine.values()), 140, 45)
    training.extend(chosen[:100])
    test.extend(chosen[100:])

    conversation = [row(f'hinglish:{i}', prompt, 0, 'routine_hinglish') for i, prompt in enumerate(HINGLISH)]
    training.extend(conversation[:12])
    test.extend(conversation[12:])
    assert len(training) == 472 and len(test) == 283
    assert len({r['id'] for r in training + test}) == len(training + test)
    assert not ({normalize(r['state']) for r in training} & {normalize(r['state']) for r in test})
    dump(RUN / 'train.json', [{k: r[k] for k in ('id', 'state', 'label')} for r in training])
    dump(RUN / 'inference_inputs.json', [{k: r[k] for k in ('id', 'state')} for r in test])
    dump(RUN / 'evaluation_labels.json', [{k: r[k] for k in ('id', 'domain', 'label')} for r in test])
    counts = {split: {domain: Counter(str(r['label']) for r in rows if r['domain'] == domain)
                      for domain in sorted({r['domain'] for r in rows})}
              for split, rows in [('train', training), ('test', test)]}
    dump(RUN / 'manifest.json', {'counts': counts, 'questions': QUESTIONS, 'threshold': .5,
         'gsm_basic_parse': {'train': gsm_train_counters, 'test': gsm_test_counters},
         'sources': {str(p): digest(p) for p in [*paths, *train_sources, *test_sources, dolly_path]},
         'revisions': read(RUN / 'revisions.json'),
         'weak_labels': ['routine_dolly', 'routine_hinglish']})
    print(counts)


def compare():
    evaluation = read(RUN / 'evaluation_labels.json')
    results = {}
    for name, path in [('base', 'zero_shot_predictions.jsonl'), ('tuned', 'predictions.jsonl')]:
        raw = records(RUN / path)
        scores = {r['id']: r['raw']['answers']['qwen_fails']['probabilities']['Fail'] for r in raw}
        assert len(raw) == len(scores) == len(evaluation) == 283
        assert scores.keys() == {r['id'] for r in evaluation}
        by_domain = {}
        for domain in sorted({r['domain'] for r in evaluation}):
            split = [(r['label'], scores[r['id']]) for r in evaluation if r['domain'] == domain]
            assert all(0 <= p <= 1 for _, p in split)
            cheap = [y for y, p in split if p <= .5]
            n, failures = len(split), sum(y for y, _ in split)
            counts = {'n': n, 'cheap': len(cheap), 'failures': failures, 'cheap_failures': sum(cheap),
                      'cheap_rate': len(cheap) / n}
            if domain in ('codeforces', 'gsm8k'):
                counts['classification'] = metrics(split)
            by_domain[domain] = counts
        results[name] = by_domain
    results['choice_head_sha256'] = digest(RUN / 'choice_head.safetensors')
    dump(RUN / 'results.json', results)
    for variant in ('base', 'tuned'):
        print(variant, {k: {n: x[n] for n in ('n', 'cheap', 'failures', 'cheap_failures')}
                        for k, x in results[variant].items()})


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('phase', choices=('prepare', 'train', 'compare'))
    RUN.mkdir(exist_ok=True)
    action = parser.parse_args().phase
    {'prepare': prepare, 'train': lambda: train(RUN, QUESTIONS, score_base=True), 'compare': compare}[action]()
