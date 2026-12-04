"""Typeset Section 4.7 with the supplied thesis class and integrate it into Chapter 4."""
from pathlib import Path
import os
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import fitz

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[1]
ORIGINAL = ROOT / 'IIIT_B_Tech_Thesis_Results.pdf'
ARCHIVE = ROOT / 'IIITA_B_Tech_Thesis_Token_Optimization.zip'
OUTPUT = ROOT / 'IIIT_B_Tech_Thesis_Results_Integrated.pdf'
FIGURES = ROOT / 'docs/research/laya-codeforces/figures'
INSERT_AT = 41
SECTION_TITLE = 'Router training and evaluation on programming tasks'
REFERENCES = (
    ('[27] Open R1. Codeforces dataset. Hugging Face, default configuration.',
     'https://huggingface.co/datasets/open-r1/codeforces/tree/fbe3f6e903ee854eec2e69e9d96d0306cde59baf'),
    ('[28] Codeforces. API documentation. Problem and Submission objects and user.status.',
     'https://codeforces.com/apiHelp'),
    ('[29] ConvAI Innovations. Laya. Published English checkpoint and model card.',
     'https://huggingface.co/convaiinnovations/laya'),
    ('[30] W. Hoeffding. Probability inequalities for sums of bounded random variables. JASA, 1963.',
     'https://doi.org/10.1080/01621459.1963.10500830'),
    ('[31] NIST. Exact binomial confidence limits. Dataplot Reference Manual.',
     'https://itl.nist.gov/div898/software/dataplot/refman2/auxillar/exacbino.htm'),
)


def compile_section(work):
    with ZipFile(ARCHIVE) as archive:
        source = archive.read('Thesis.cls').decode('utf-8')
        # Section 4.7 is in English. The front matter already embeds its Hindi font.
        source = '\n'.join(line for line in source.splitlines()
                           if not line.startswith((r'\setotherlanguages{hindi}', r'\newfontfamily\devanagarifont')))
        (work / 'Thesis.cls').write_text(source + '\n', encoding='utf-8')
    shutil.copy(SOURCE / 'section.tex', work)
    shutil.copy(SOURCE / 'difficulty_rows.tex', work)
    for name in ('training-loss.png', 'score-quality.png', 'routing-risk.png'):
        shutil.copy(FIGURES / name, work)
    tectonic = os.environ.get('THESIS_TECTONIC')
    command = ([tectonic, '--keep-logs', 'section.tex'] if tectonic else
               ['xelatex', '--disable-installer', '-halt-on-error', '-interaction=nonstopmode', 'section.tex'])
    for _ in range(1 if tectonic else 2):
        result = subprocess.run(
            command, cwd=work, capture_output=True, encoding='utf-8', errors='replace', timeout=480,
        )
        if result.returncode:
            raise RuntimeError('\n'.join(result.stdout.splitlines()[-35:]) + result.stderr)
    log = (work / 'section.log').read_text(encoding='utf-8', errors='replace')
    if 'Overfull \\hbox' in log or 'Overfull \\vbox' in log:
        raise RuntimeError('\n'.join(line for line in log.splitlines() if 'Overfull' in line))
    return work / 'section.pdf'


def spans(page):
    return [span for block in page.get_text('dict')['blocks'] for line in block.get('lines', [])
            for span in line['spans']]


def link(page, rect, destination):
    page.insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(rect),
                      'page': destination, 'to': fitz.Point(0, 0)})


def replace_spans(page, replacements, font_buffer):
    for span, _, _ in replacements:
        page.add_redact_annot(fitz.Rect(span['bbox']), fill=False, cross_out=False)
    page.apply_redactions(images=0, graphics=0)
    page.insert_font(fontname='ThesisRoman', fontbuffer=font_buffer)
    font = fitz.Font(fontbuffer=font_buffer)
    for span, value, align in replacements:
        x0, _, x1, _ = span['bbox']
        width = font.text_length(value, fontsize=span['size'])
        x = x1 - width if align == 'right' else (x0 + x1 - width) / 2
        page.insert_text((x, span['origin'][1]), value, fontname='ThesisRoman', fontsize=span['size'])


def print_words(page, value, x, y, size, font_buffer, right=540, leading=15.5):
    page.insert_font(fontname='ThesisRoman', fontbuffer=font_buffer)
    font = fitz.Font(fontbuffer=font_buffer)
    cursor = x
    space = size * .27
    for word in value.split():
        width = font.text_length(word, fontsize=size)
        if cursor + width > right and cursor > x:
            cursor, y = x, y + leading
        page.insert_text((cursor, y), word, fontname='ThesisRoman', fontsize=size)
        cursor += width + space
    return y


def list_entry(page, y, number, title, target, font_buffer):
    print_words(page, number, 71, y, 10.91, font_buffer, right=111)
    print_words(page, title, 113, y, 10.91, font_buffer, right=519)
    label = str(target - 9)
    x = 538.6 - fitz.Font(fontbuffer=font_buffer).text_length(label, fontsize=10.91)
    print_words(page, label, x, y, 10.91, font_buffer)
    link(page, (70, y - 10, 539, y + 2), target)


def integrate(section_path):
    with fitz.open(ORIGINAL) as thesis, fitz.open(section_path) as section:
        original_pages = len(thesis)
        toc = thesis.get_toc()
        labels = thesis.get_page_labels()
        assert original_pages == 51 and thesis[INSERT_AT].get_label() == '32'
        font_xref = next(font[0] for font in thesis[5].get_fonts() if 'PalladioL-Roma' in font[3])
        font_buffer = thesis.extract_font(font_xref)[3]
        added = len(section)
        for index in (5, 6, 7):
            page = thesis[index]
            references = [(s, str(int(s['text']) + added), 'right') for s in spans(page)
                          if s['bbox'][0] > 510 and s['text'].isdigit() and int(s['text']) >= 32]
            if references:
                replace_spans(page, references, font_buffer)
        for index in range(INSERT_AT, original_pages):
            page = thesis[index]
            footer = next(s for s in spans(page) if s['bbox'][1] > 770 and re.fullmatch(r'\[\d+\]', s['text']))
            new_label = str(int(page.get_label()) + added)
            replace_spans(page, [(footer, f'[{new_label}]', 'center')], font_buffer)

        thesis.insert_pdf(section, start_at=INSERT_AT)
        new_outline = [[level, title, page + (added if page > INSERT_AT else 0)] for level, title, page in toc]
        at = next(i for i, row in enumerate(new_outline) if row[1] == 'Conclusion')
        new_outline[at:at] = [[level + 1, title, INSERT_AT + page]
                              for level, title, page in section.get_toc()]
        thesis.set_toc(new_outline)
        thesis.set_page_labels(labels)

        captions = {}
        for index, added_page in enumerate(section):
            for kind, number in re.findall(r'(?m)^(FIGURE|TABLE) (4\.\d+):', added_page.get_text()):
                captions[kind, number] = index + INSERT_AT
        figures = thesis[6]
        for i, (number, title) in enumerate([
            ('4.16', 'Training cross-entropy for the three Laya fine-tuning runs'),
            ('4.17', 'Laya ROC, precision-recall, and reliability on the holdout'),
            ('4.18', 'Calibration risk bounds and fixed-cutoff routing'),
        ]):
            list_entry(figures, 455 + 14.45 * i, number, title, captions['FIGURE', number], font_buffer)
        tables = thesis[7]
        tail = fitz.Rect(68, 350, 540, 405)
        tail_links = sorted((item for item in tables.get_links() if tail.contains(item['from'])),
                            key=lambda item: item['from'].y0)
        assert len(tail_links) == 2
        for item in tail_links:
            tables.delete_link(item)
        tables.add_redact_annot(tail, fill=False, cross_out=False)
        tables.apply_redactions(images=0, graphics=0)
        table_rows = [(number, title, captions['TABLE', number]) for number, title in [
            ('4.3', 'Main-queue receipts and skips by Codeforces account'),
            ('4.4', 'Problem counts by evaluation role'),
            ('4.5', 'Observed Qwen failure by Codeforces difficulty band'),
            ('4.6', 'Predictive quality of zero-shot and fine-tuned Laya'),
            ('4.7', 'Routing under the perfect-premium assumption'),
        ]]
        table_rows.extend([
            ('5.1', 'Generation savings and selection overhead', tail_links[0]['page']),
            ('A.1', 'Classification and evidence index for the completed project work', tail_links[1]['page']),
        ])
        for i, (number, title, target) in enumerate(table_rows):
            list_entry(tables, 361 + 15 * i, number, title, target, font_buffer)

        contents = thesis[5]
        contents.insert_font(fontname='ThesisRoman', fontbuffer=font_buffer)
        for x, value in [(87.2, '4.7'), (112.3, SECTION_TITLE),
                         (527.7, '32')]:
            print_words(contents, value, x, 632, 10.91, font_buffer)
        link(contents, (87, 622.9, 539, 635), INSERT_AT)

        abstract = thesis[3]
        abstract.insert_font(fontname='ThesisRoman', fontbuffer=font_buffer)
        summary = (
            'A programming benchmark used official Codeforces verdicts to train and evaluate '
            'a router. Qwen failure rose with task rating. Fine-tuning improved calibration, '
            'while simulated accuracy stayed at 90/135.'
        )
        assert print_words(abstract, summary, 71, 704, 11.96, font_buffer, leading=28.89) <= 763

        bibliography = thesis[-1]
        y = 423
        for reference, url in REFERENCES:
            bottom = print_words(bibliography, reference, 78, y, 10.91, font_buffer)
            bibliography.insert_link({'kind': fitz.LINK_URI, 'from': fitz.Rect(77, y - 10, 539, bottom + 2),
                                      'uri': url})
            y = bottom + 22
        assert y < 770, 'Additional bibliography entries reached the footer'

        temporary = OUTPUT.with_suffix('.building.pdf')
        thesis.save(temporary, garbage=4, deflate=True)
    with fitz.open(temporary) as result:
        text = '\n'.join(page.get_text() for page in result[INSERT_AT:INSERT_AT + added])
        for needle in (SECTION_TITLE, 'SUP3RMAN', 'research_test_acc', 'research_testing_acc_2',
                       'ModernBERT', 'Clopper', '0.506', '89.5%'):
            assert needle in text or needle.lstrip('0') in text, needle
        assert '[27]' in result[-1].get_text() and '[31]' in result[-1].get_text()
        assert 'Sahil Gupta' not in text
        assert len(result) == original_pages + added and result[INSERT_AT].get_label() == '32'
        assert any(item.get('page') == INSERT_AT for item in result[5].get_links())
        assert any('Palladio' in font[3] for font in result[INSERT_AT].get_fonts())
    temporary.replace(OUTPUT)
    print(f'{OUTPUT} ({original_pages + added} pages, including {added} in Section 4.7)')


if __name__ == '__main__':
    with TemporaryDirectory(prefix='iiita-codeforces-') as folder:
        integrate(compile_section(Path(folder)))
