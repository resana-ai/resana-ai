# Persian résumé intake corpus

This public fixture exercises Kadr's extraction, latency and duplicate detection
requirements. One run uses 300 entirely fictional résumés in Persian. Each
document represents one application. The runner can compare what Kadr stores
with a separate answer key. No customer records, previous benchmark labels or
parser implementation informed the generator.

## Choose the split before the run

| Split | Fixed seed (hex) | Intended use |
| --- | --- | --- |
| `development` | `dc7d35a190df40d78e9855647a02a18e` | Debug the pipeline, inspect failures and settle the scoring rules. |
| `holdout` | `83e21cb487b34c959a0d62fde65a3b14` | Measure one frozen candidate independently of development. |

Before opening the holdout, record the application commit, corpus and scorer
revisions, dependency versions, matching rules, workload and timing boundaries.
Use a fresh isolated job and empty application state for each split. Do not
choose seeds, cases or thresholds after seeing results. Keep the original
receipt, including all errors and timeouts. Any subsequent tuning against this
holdout makes it a regression set. A new independent claim then needs a fresh
predeclared holdout.

The seeds and construction are public. Independence depends on keeping holdout
results out of development decisions. Both splits share the same professions
and document styles, so this measures generalization to different synthetic
people within that design. It cannot establish performance on arbitrary real
applicants or replace a separately reviewed human evaluation.

## Run only in the official OpenSandbox benchmark job

Use the isolated launcher with the `benchmark` task. The job provisions a
Linux Python 3.14 environment, downloads dependencies and runs the generator
from `/work`. The commands below describe the two alternative invocations
inside separate sandbox jobs. Use the interpreter from the generator environment.

```sh
python job/corpus.py development /work/bench/cases
```

```sh
python job/corpus.py holdout /work/bench/cases
```

The generator checks the launcher's private lease marker, task receipt,
working directory, script and output paths, runtime and isolation conditions.
These checks guard against accidental execution outside the job. The launcher
is responsible for creating the real OpenSandbox and isolating the workload.
The destination must be absent or empty. Generation stages files beside it
and installs the complete directory only after validation.

Use the following generator dependencies in the job.

- Python packages `weasyprint==70.0`, `pillow==13.0.0` and `python-docx==1.2.0`.
- Debian packages `poppler-utils`, `fontconfig`, `libpango-1.0-0`,
  `libpangoft2-1.0-0`, `fonts-noto-core`, `fonts-dejavu-core`,
  `fonts-liberation2` and `fonts-freefont-ttf`.
- Set `PYTHONHASHSEED=0`, `TZ=UTC` and `SOURCE_DATE_EPOCH=1735689600` before
  starting Python. Record the container digest and installed font, renderer
  and transitive package versions for binary comparisons.

SHA-256 of the ASCII seed, a slash and a stream name supplies the integer seed
for each local Python random stream. People, order, presentation and scanner
effects use separate streams. Split-specific family names and mobile prefixes
keep the two populations disjoint. Word package timestamps are fixed. Font,
PDF or JPEG library changes can still change bytes. Use the per-file hashes
to detect drift before interpreting a repeated measurement.

## Composition of either split

| Document kind | Singletons | Members of duplicate pairs | Total |
| --- | ---: | ---: | ---: |
| Searchable single-page PDF | 60 | 40 | 100 |
| Editable Word document | 60 | 40 | 100 |
| Image-only JPEG scan | 60 | 40 | 100 |

Each split contains 240 people. There are 180 people with one application and
60 with two. Exactly 20 pairs use each of PDF and Word, PDF and scan, and Word
and scan. A second edition changes layout, font and contact notation. Persian
and Arabic keyboard forms and spacing can change the printed spelling.
The underlying contact values and work record stay the same.

Twenty-four pairs of **different** people share a full name. Twelve of these
pairs also share their city, role, company and job dates. Eight namesakes
belong to people who already appear in two formats. The same name or job is
insufficient evidence for an automatic merge. The identity label determines
the true grouping.

The résumés vary in headings, field labels, section order, color, typography
and alignment. Layouts include a conventional vertical page, a centered
contact block and a separate contact and education column. Persian text uses
Noto Naskh Arabic, DejaVu Sans or FreeSerif. Contact runs use Liberation Sans.
Numbers vary among Persian, Arabic and ASCII digits. Mobile forms include
domestic, international, spaced and hyphenated spellings.

Each résumé describes a single job through the fixed reference year 1405 in
the Solar Hijri calendar. The start year ranges from 1396 through 1404.
Sixteen job profiles supply relevant responsibilities, achievements, skills
and education. The two explicit year endpoints keep the work record
unambiguous without inferring the current year from a test machine.

WeasyPrint renders the PDF directly from an in-memory page without external
assets. Word uses native paragraphs, right-to-left formatting and tables.
Poppler rasterizes separate pages at 165, 180 or 200 DPI for the scan group.
Forty scans are clean grayscale copies, 35 add mild rotation and blur, and
25 add stronger rotation, blur, paper tint and seeded grain. Rotation varies
in both directions up to 1.6 degrees. Only JPEG pixels reach the product for
these cases. No hidden OCR text or source PDF accompanies them.

## Answer key and measurement

`index.json` contains `version` (1), `split`, `seed` and an ordered `cases` array.
The 300 neutral filenames follow the shuffled intake order. There are no
identity or outcome hints in the filenames.

| Case field | Meaning |
| --- | --- |
| `id`, `filename` | Sequence key and file basename, with a PDF, DOCX or JPG extension. |
| `kind` | `pdf`, `docx` or `scan`. |
| `identity` | Opaque grouping key. Only true duplicates share it. |
| `name` | Full name exactly as printed in this edition. |
| `mobile`, `email` | Canonical domestic 11-digit ASCII string and lowercase address ending in `.test`. |
| `work` | One-element array containing `role` and `company` strings plus integer `start` and `end` years. |
| `sha256` | Lowercase hex SHA-256 of the exact input bytes. |

Verify the document hashes before upload. Feed only the original file bytes
and neutral basenames to the application in index order. Keep the index,
intermediate data, extracted text and individual records inside the sandbox.
Use a local mail sink and disable external delivery. The generated mobile
numbers follow a synthetic pattern, with no guarantee that they are
unassigned. Never contact them. The generator makes no network requests and
logs only aggregate completion or a failure class.

Score every submitted case, including incomplete and failed jobs. Compare
the complete job tuple together. Track F1 separately for name, mobile, email
and work history against the 0.90 target. Measure the share completing in
under two minutes against 95%. Track duplicate precision against 98% and
recall against 90%, and check that automatic merges require definitive
evidence. Preserve format breakdowns and namesake errors in aggregate.
Generating files alone establishes none of these outcomes.
