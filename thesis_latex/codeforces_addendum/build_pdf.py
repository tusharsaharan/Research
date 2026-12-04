"""Typeset appendix B with the supplied thesis class and append it to the results PDF."""
from pathlib import Path
import os
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import fitz

SOURCE = Path(__file__).resolve().parent
ROOT = SOURCE.parents[1]
ORIGINAL = ROOT / 'IIIT_B_Tech_Thesis_Results.pdf'
ARCHIVE = ROOT / 'IIITA_B_Tech_Thesis_Token_Optimization.zip'
OUTPUT = ROOT / 'IIIT_B_Tech_Thesis_Results_With_Sahil_Contribution.pdf'
FIGURES = ROOT / 'docs/research/laya-codeforces/figures'


def compile_appendix(work):
    with ZipFile(ARCHIVE) as archive:
        source = archive.read('Thesis.cls').decode('utf-8')
        # The appendix is in English. The existing front matter already embeds its Hindi font.
        source = '\n'.join(line for line in source.splitlines()
                           if not line.startswith((r'\setotherlanguages{hindi}', r'\newfontfamily\devanagarifont')))
        (work / 'Thesis.cls').write_text(source + '\n', encoding='utf-8')
    shutil.copy(SOURCE / 'appendix.tex', work)
    for name in ('training-loss.png', 'score-quality.png', 'routing-risk.png'):
        shutil.copy(FIGURES / name, work)
    tectonic = os.environ.get('THESIS_TECTONIC')
    command = ([tectonic, '--keep-logs', 'appendix.tex'] if tectonic else
               ['xelatex', '--disable-installer', '-halt-on-error', '-interaction=nonstopmode', 'appendix.tex'])
    for _ in range(1 if tectonic else 2):
        result = subprocess.run(
            command, cwd=work, capture_output=True, encoding='utf-8', errors='replace', timeout=480,
        )
        if result.returncode:
            raise RuntimeError('\n'.join(result.stdout.splitlines()[-35:]) + result.stderr)
    log = (work / 'appendix.log').read_text(encoding='utf-8', errors='replace')
    if 'Overfull \\hbox' in log or 'Overfull \\vbox' in log:
        raise RuntimeError('\n'.join(line for line in log.splitlines() if 'Overfull' in line))
    return work / 'appendix.pdf'


def merge_appendix(appendix_path):
    with fitz.open(ORIGINAL) as thesis, fitz.open(appendix_path) as appendix:
        original_pages = len(thesis)
        toc = thesis.get_toc()
        labels = thesis.get_page_labels()
        assert original_pages == 51 and thesis[5].get_text().startswith('Contents')
        thesis.insert_pdf(appendix)
        thesis.set_toc(toc + [[level, title, page + original_pages]
                              for level, title, page in appendix.get_toc()])
        thesis.set_page_labels(labels + [{'startpage': original_pages, 'prefix': 'B-',
                                         'firstpagenum': 1, 'style': 'D'}])

        abstract = thesis[3]
        summary = (
            'Appendix B presents Sahil Gupta\'s Codeforces and Laya contribution. It documents '
            'the official judge workflow, account provenance, zero-shot routing, and supervised '
            'fine-tuning. The 200-problem fine-tune improved probability calibration and saved '
            'one premium route, with unchanged simulated accuracy of 90/135 at a 0.50 cutoff.'
        )
        remaining = abstract.insert_textbox(fitz.Rect(71, 693, 539, 761), summary,
                                            fontsize=11, fontname='tiro', lineheight=1.28)
        assert remaining >= 0, 'Abstract addendum did not fit'

        contents = thesis[5]
        entry = 'B  Sahil Gupta\'s Contribution: Codeforces and Laya'
        contents.insert_text((71, 771), entry, fontsize=10.5, fontname='tiro')
        contents.insert_text((523, 771), 'B-1', fontsize=10.5, fontname='tiro')
        contents.insert_link({'kind': fitz.LINK_GOTO, 'from': fitz.Rect(70, 760, 539, 773),
                              'page': original_pages, 'to': fitz.Point(0, 0)})

        temporary = OUTPUT.with_suffix('.building.pdf')
        thesis.save(temporary, garbage=4, deflate=True)
    with fitz.open(temporary) as result:
        text = '\n'.join(page.get_text() for page in result[original_pages:])
        for needle in ('Sahil Gupta', 'SUP3RMAN', 'research_test_acc', 'research_testing_acc_2',
                       'ModernBERT', 'Clopper', '0.506'):
            assert needle in text or needle.lstrip('0') in text, needle
        assert len(result) > original_pages and result[original_pages].get_label() == 'B-1'
        assert any(link.get('page') == original_pages for link in result[5].get_links())
    temporary.replace(OUTPUT)
    print(f'{OUTPUT} ({original_pages} original pages plus {len_pages(OUTPUT) - original_pages} appendix pages)')


def len_pages(path):
    with fitz.open(path) as pdf:
        return len(pdf)


if __name__ == '__main__':
    with TemporaryDirectory(prefix='iiita-codeforces-') as folder:
        merge_appendix(compile_appendix(Path(folder)))
