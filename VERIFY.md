<p align="center"><img src="assets/marks/resana-core.png" width="64" alt="Resana"></p>

# Verify a Resana change

A mentor moves a session, a recruiter corrects an offer, a candidate saves a job. Each action should survive a reload, retain the right date and remain attached to the right person. This guide explains how to follow a change from its first failing test to a downloadable release.

[OpenSandbox runs](https://github.com/resana-ai/resana-ai/actions/workflows/verify.yml) · [Test catalogue](scripts/isolated/journeys.json) · [Published packages](PACKAGES.md)

## Pick the right exercise

| I want to check | Task | Evidence |
| --- | --- | --- |
| A form, calculation, timer or report | `journeys` | Assertions against the original source and the proposed change, or a repeat on committed code |
| Public pages in both languages | `public` | Production web build, keyboard and touch, menu focus, illustrated links and handbook destinations |
| Signed-in users moving between Core and Talent | `career` | Saved records, explicit decisions, replay, bilingual browser navigation and reload |
| The product manuals | `guides` | Product registrations, linked topics, reference pages, generated assets and offline bundle |
| The reader on phones and desktops | `screens` | Guide checks plus Chromium visits and image comparisons |
| Résumé parsing and review | `intake` | Unit and PostgreSQL cases including scanned applications and duplicate evidence |
| Extraction quality and timing | `benchmark` | Field accuracy by file type, duplicate pairs and the two-minute target on synthetic résumés |
| A versioned release | `packages` | Source revision, downloaded assets, checksums, signatures, Helm chart and registry status |

## Replay a workflow

Use the [manual workflow](.github/workflows/verify.yml) on the organization repository’s main branch. Maintainers with permission to dispatch Actions can also use the GitHub CLI. Each command below starts a separate run. Inputs are public.

```bash
gh workflow run verify.yml -R resana-ai/resana-ai --ref main \
  -f task=journeys -f 'previews=core-workspace=main'

gh workflow run verify.yml -R resana-ai/resana-ai --ref main \
  -f task=public -f 'previews=fori=main masir=main niroo=main vaght=main'

gh workflow run verify.yml -R resana-ai/resana-ai --ref main \
  -f task=career
```

For `journeys`, choose up to ten **case names** from the [catalogue](scripts/isolated/journeys.json). For `public`, choose up to five **repository names**. Use `pazir` for Pazira. Both accept `=main`. The workflow resolves each branch to a commit before it stages the run.

> [!IMPORTANT]
> Keep applicant files, private builds, production settings, API keys and account identifiers out of all inputs and test artifacts. The runner stages public source. The [launcher](scripts/isolated/launch.sh) starts a fresh loopback OpenSandbox and transfers only the prepared files. Test databases, mail capture and temporary web servers live inside it.

### Reproduce the original problem

A candidate for a paired check has one parent, the current public main commit. Include a regression test and the application change. Declare the affected paths in the case. Pass the full candidate commit ID in place of `main` for that case. The [stager](scripts/isolated/stage.py) checks the parent and file list.

The [journey runner](scripts/isolated/journeys.py) runs the same tests on the previous implementation first, then restores the candidate and repeats them. A useful failure reaches the assertion. An installation error, an empty test report or a skipped case cannot establish a regression. Tests for a completely new component appear separately. Check the source hashes and code quality results before publishing. Repeat against `main` after the change lands.

### Read a browser result

For each product, compare English and Persian at 375 and 1440 CSS pixels. The public checks follow a feature menu into the handbook and a numbered illustration into the workflow reference. A correct route needs the intended section to be active. The reader also checks that diagrams have matching written choices and that their controls stay usable with reduced motion.

The [career exercise](scripts/isolated/career/README.md) signs in to real web builds and compares saved values with the records behind the interface. It checks deterministic tool execution, confirmation, rejection and replay. Assess free-form model choices and provider quality separately in an approved private environment.

### Interpret a résumé score

Start with `task=benchmark` and `sample=development`. Read [the corpus and scoring rules](scripts/isolated/corpus.md) before looking at results. Compare complete records and false matches across PDF, DOCX and scan results. An incomplete work history should be reviewed before it affects an applicant.

> [!WARNING]
> Reserve the holdout for a fixed version and a declared evaluation plan. Record the Kadr commit, runner version, source revisions, scoring rules and limits first. Reusing the holdout to tune the parser removes its value as an independent test.

## Find the evidence

Open the run summary and download **verified-** followed by the task name. A completed run contains `result.tar` with a runtime receipt and task-specific evidence. Verified artifacts expire after seven days. When the sandbox writes an incomplete report, **incomplete-** followed by the task name is available for three days. A setup failure may have only the Actions log.

For example, use the run ID returned when starting the job. These commands read the receipts without launching application code.

```bash
gh run view "$RUN_ID" -R resana-ai/resana-ai
gh run download "$RUN_ID" -R resana-ai/resana-ai \
  -n verified-journeys -D "results/$RUN_ID"
tar -xOf "results/$RUN_ID/result.tar" ./journeys.json | jq \
  'map_values({revision, passed, before, after, checks})'
```

## Check a published version

Use one to six repository and tag pairs from the [package directory](PACKAGES.md). For example, this checks an earlier Core release.

```bash
gh workflow run verify.yml -R resana-ai/resana-ai --ref main \
  -f task=packages -f releases=resana-core=v2.0.3
```

Match the release commit to the signed file list. For each component, compare its image digest with the selected Helm chart. Check registry visibility separately. A registry that requires sign-in can prevent anonymous verification even when the signed release files are publicly downloadable. A release receipt covers that version only. Deployment, provider delivery and customer acceptance have their own checks.
