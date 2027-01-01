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
| `holdout` | `83e21cb487b34c959a0d62fde65a3b14` | First independent assessment, now a regression sample. |
| `confirmation` | `2f9b631f00f074118ab0f84935e860df` | New population, reserved for one frozen public revision. |

Before opening the holdout, record the application commit, corpus and scorer
revisions, dependency versions, matching rules, workload and timing boundaries.
Use a fresh isolated job and empty application state for each split. Do not
choose seeds, cases or thresholds after seeing results. Keep the original
receipt, including all errors and timeouts. Any subsequent tuning against this
holdout makes it a regression set. A new independent claim then needs a fresh
predeclared holdout.

The seeds and construction are public. Independence depends on keeping holdout
results out of development decisions. All splits share the same professions
and document styles, so this measures generalization to different synthetic
people within that design. It cannot establish performance on arbitrary real
applicants or replace a separately reviewed human evaluation.

## Confirmation protocol

The confirmation sample uses 21 additional family names and a separate
synthetic phone prefix. We drew the seed once before generating any files.
The professions, layouts, scan degradation, pair allocation and eleven
acceptance checks stay fixed. The job will accept only an exact, published
Kadr main commit. Run it once after both earlier populations pass on that
commit. Record an infrastructure interruption as such. Keep every completed
result, including a failure. No contact or layout diagnostics run on this
split.

## Confirmation freeze, 1 January 2027

Use [Kadr f583b4cf7d42](https://github.com/resana-ai/kadr/commit/f583b4cf7d42e84ad87749e8ee2964e6b9b78f8e)
and the [generator, scorer and runner at 2fd0e9b](https://github.com/resana-ai/resana-ai/tree/2fd0e9b392ecd5ceea5720041abad629fd5d83d1/scripts/isolated)
for the first confirmation run. All eleven checks passed on this application revision
in [development](https://github.com/resana-ai/resana-ai/actions/runs/53169963639)
and the [former holdout](https://github.com/resana-ai/resana-ai/actions/runs/53169964753).
They recovered 56 and 59 of 60 known pairs respectively, without unrelated
suggestions. Both admitted 295 of 300 files by the deadline.

| Input | SHA-256 |
| --- | --- |
| corpus.py | `05f989f7722698389fd559a72adf78383706757190b9ef8356735cbf1b742b68` |
| benchmark.py | `2c901ad99c76b39a26993109bae34d1519304d81ab676555175479309311ba99` |
| benchmark.sh | `b16a565070728399f7830f4923abecf8305e0d64d8079e5d88bff0645724e92f` |

Keep the original evaluation's Python image, Kadr lock, OCR data, reader
limits, measurement boundaries, field and pair rules and all eleven gates.
The table below records the unchanged environment digests. Preserve the
first completed result regardless of score. Keep every file in the denominator.

## First holdout outcome

[Run 53163227334](https://github.com/resana-ai/resana-ai/actions/runs/53163227334)
passed ten of eleven checks. It matched 59 known pairs and suggested five
unrelated namesakes. Precision was 59/64 against the 98% threshold. Neither
of the two automatic associations was incorrect. No incorrect deliverable
contact was observed. The original holdout is now a regression sample.
Further replays count reader agreement and disagreement after the database
checks, without exporting names, addresses or phone numbers. An independent
estimate requires a new sample and another frozen revision.

## Frozen Kadr evaluation, 1 January 2027

The first holdout uses [Kadr ddaaa7f8e0](https://github.com/resana-ai/kadr/commit/ddaaa7f8e0660de1f0a193e0831f136602cacd17) on the generator and scorer in [de1f3d4](https://github.com/resana-ai/resana-ai/tree/de1f3d4294cf2b5c06fb44f3f71315f5f7f1c053/scripts/isolated).
Open the holdout only after this application passes all eleven development checks.
Preserve the first receipt even if the job fails.

| Input | SHA-256 |
| --- | --- |
| corpus.py | `eb386ff5e2e13204ed2f4272899ab01f2b48dfe277725a76ee927bfe4d764776` |
| benchmark.py | `bf75900849994a3f6c14d32af89581ff4dff27be8261438e331bde9291c36937` |
| benchmark.sh | `686a4ef785b2fd09fcf40b2efa4c0c58a3ee815d645ef218ef7db1bf88e105d3` |
| Kadr uv.lock | `31941218fd0954f1b5f1f876459c2a27668c7a25213e78357c4abb9fefda359d` |
| Python image | `6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0` |
| Tesseract Persian | `db1c0a91208aff00d3cf1ed2c1d23f76419afd5f024688b4f71adc3f2ce4a505` |
| Tesseract English | `7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2` |

Use one clean OpenSandbox instance with 3 CPUs, 7 GiB, two document readers
and one OpenMP thread per reader. The reference environment uses Python
3.14.11, PostgreSQL 17.12, Tesseract 5.5.0 and the generator dependencies
listed below. Record any observed drift. Upload all 300 files as ordered
ZIPs within the staff upload limit, through the signed-in Kadr import path.
The isolated harness uses in-process ASGI, a loopback file service, a
memory relay and fresh PostgreSQL databases. Disable screening and outbound
acknowledgements. Preserve every missing or rejected file in the denominator.

1. Score name, phone, email and work history separately. Each field needs
   F1 of at least 0.90. Count wrong values as both false positives and
   false negatives. Apply the frozen Unicode, digit, spacing, domestic
   phone and email case rules in `canonical`. Match whole work records,
   including role, employer and both years, independent of order.
2. Compare unordered pairs from automatic links and open reviews with the
   60 known duplicates. Require precision of at least 0.98 and recall of
   at least 0.90. Allow zero unjustified automatic joins and zero wrong
   contacts marked deliverable.
3. Use a single monotonic timer starting at the first upload. At least 285
   files must have an admission response in under 120 seconds, confirmed by
   committed receipts and signed-in cards. The 120 seconds covers all ZIPs.
4. Require an empty second workspace and evidence that OCR ran. Keep
   development diagnostics outside the holdout.

These gates measure synthetic intake. They leave field accuracy on customer
documents and throughput on deployed infrastructure unmeasured.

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
