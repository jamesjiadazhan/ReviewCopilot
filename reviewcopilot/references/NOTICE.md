# Third-party notices

The reference import/export and deduplication code in this folder is a Python
adaptation of the following MIT-licensed projects from the Systematic Review
Accelerator (SRA), Bond University Institute for Evidence-Based Healthcare.

| Project | Used for | Copyright |
|---|---|---|
| [SRA2](https://github.com/IEBH/SRA2) | Library import task, keep-first-and-merge dedupe step | © 2022 Bond University Institute for Evidence-Based Healthcare |
| [Reflib](https://github.com/IEBH/Reflib) (`@iebh/reflib` 2.9) | Field model, format translations (RIS, MEDLINE, EndNote XML/ENL/ENLX, BibTeX, JSON), import fixes | © 2022 Bond University Institute for Evidence-Based Healthcare |
| [sra-dedupe](https://github.com/CREBP/sra-dedupe) 1.5 | Duplicate decision rules | © 2016 Matt Carter |
| [compare-names](https://www.npmjs.com/package/compare-names) 1.1 | Author list comparison | © 2015 Matt Carter |
| [reflib-utils](https://www.npmjs.com/package/reflib-utils) 1.0 | DOI extraction | © 2017 Matt Carter |

Changes from the originals are listed at the top of each Python module
(`dedupe.py`, `medline.py`, ...).

---

The MIT License (MIT)

Permission is hereby granted, free of charge, to any person obtaining a copy of
this software and associated documentation files (the "Software"), to deal in
the Software without restriction, including without limitation the rights to
use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of
the Software, and to permit persons to whom the Software is furnished to do so,
subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS
FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER
IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
