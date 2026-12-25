"""Sync only the thesis outline from Markdown to a NEW Word copy."""
import argparse
import re
from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.shared import Cm
from docx.text.paragraph import Paragraph


def main():
    root = Path(__file__).resolve().parent
    stem = root / '开题报告_供应链风险识别_v5_适度精简稿'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--markdown', type=Path, default=stem.with_suffix('.md'))
    parser.add_argument('--document', type=Path, default=stem.with_suffix('.docx'))
    parser.add_argument('--output', type=Path, help='New .docx path; required unless --check')
    parser.add_argument('--check', action='store_true', help='Compare without writing')
    args = parser.parse_args()
    text = args.markdown.read_text(encoding='utf-8')
    section = text.split('## 八、论文三级大纲', 1)[1].split('## 参考文献', 1)[0]
    lines = [line.strip() for line in section.splitlines() if line.strip()]
    if not lines or lines[-1] != '致谢':
        parser.error('Outline must end with 致谢')
    doc = Document(args.document)
    cell = doc.tables[0].cell(3, 0)
    paragraphs = cell.paragraphs
    start = next(i for i, p in enumerate(paragraphs) if p.text == '八、论文三级大纲') + 1
    end = next(i for i in range(start, len(paragraphs)) if paragraphs[i].text == '致谢') + 1
    if args.check:
        matched = lines == [p.text for p in paragraphs[start:end]]
        print(f'Outline synchronized: {matched}; entries: {len(lines)}')
        raise SystemExit(0 if matched else 1)
    if args.output is None or args.output.suffix.lower() != '.docx':
        parser.error('Specify --output with a new .docx filename')
    if args.output.exists() or args.output.resolve() == args.document.resolve():
        parser.error('Output must be a new file; existing documents are never overwritten')
    prototype = deepcopy(paragraphs[start]._p)
    anchor = paragraphs[end]._p
    for paragraph in paragraphs[start:end]:
        cell._tc.remove(paragraph._p)
    for line in lines:
        element = deepcopy(prototype)
        para = Paragraph(element, cell)
        para.text = line
        source_run = paragraphs[start].runs[0] if paragraphs[start].runs else None
        if source_run is not None and source_run._r.rPr is not None:
            para.runs[0]._r.insert(0, deepcopy(source_run._r.rPr))
        match = re.match(r'(\d+(?:\.\d+)*) ', line)
        level = match[1].count('.') if match else 0
        para.paragraph_format.left_indent = Cm(level * 0.42)
        para.paragraph_format.keep_with_next = bool(match and level < 2)
        anchor.addprevious(element)
    doc.save(args.output)
    print(args.output)


if __name__ == '__main__':
    main()
