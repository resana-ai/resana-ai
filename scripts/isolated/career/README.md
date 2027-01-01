# Career Copilot exercises

Run the `career` task through the isolated launcher on a fresh OpenSandbox. It stages the public revisions of Core, Jaryan, Masir and Jooya and invokes `bash /work/job/career/run.sh`. The runner expects the launcher's Python 3.14 trixie image, uv, apt metadata, runtime receipt, a fresh home directory and the adjacent `theme.py`, `guides.py` and `refine.py` helpers. It requires no accounts, user files or provider configuration.

Each product gets a fresh loopback PostgreSQL cluster with separate Core and product databases, an empty Valkey instance and a Mailpit inbox. The Core integration fixture runs migrations and starts real HTTP services. Two new fictional users verify their email in Mailpit, sign in through public clients and install the selected product in separate workspaces. The test seeds fictional job listings instead of contacting a job site. It does not start a crawler, model, outbound delivery worker or external application.

## What the checks exercise

The runner opens signed requests and calls specific registered tools with predetermined arguments. It repeats each call to check replay, checks the product records, then cancels the controlled request. These cancellations do not count as completed chats. No natural-language model chooses a tool.

For each product, Chromium starts a separate read-only playbook in English at 1440 pixels with a keyboard and in Persian at 375 pixels with touch. Each visit must start exactly one run after deliberate input. The worker checks the plan before executing it. It verifies the expected ordered reads, owner, zero model calls, private results and unchanged product records.

* **Jaryan** saves and removes an opening, then saves two roles at one employer. Only one gets a tracker card. The owner adds a next action, note and fictional contact. The separate report case first declines, then approves an anonymous report in the local moderation queue. The two result tables support search, select and reset. The contact must be absent from list results and present on the owner’s individual card. A production build of Jaryan signs in through the registered callback and shows the saved fields again after a reload.
* **Masir** adds books at 0%, 40% and 100% progress, plus a fourth book in the other account. Progress filters must show the correct title and value. The result excludes notes and the other account’s book. In the Masir web app, each progress bar must agree with the saved value. The reader opens the book at 40% and checks the private notes and progress selector before and after a reload.
* **Jooya** prepares two recipient-free drafts. The person rejects one through the product API and leaves one pending. Filters must distinguish their statuses and lead to the corresponding detail and review links. The Jooya web app must show the stored cover letter, opening and pending decision. A proposed delivery method must never read as a delivery receipt. The reader opens the linked opportunity and returns to the draft. No send or approval is attempted.

Each product uses its own production web build. When a client keeps a previous route hidden, the check counts visible headings and compares the URL and stored record on the active screen. A passing exercise establishes the signed handoff and persistence for those cases. Hosted model selection and writing quality need a separate run.

## Interpreting results

Only `output/career.json` leaves the exercise as its receipt. It records fixed stage labels, completed checks and aggregate verdicts. A failed step can include a source filename and line number. The runner does not export mail, page contents, screenshots, request bodies, account identifiers or service logs. If one product fails, it still attempts the others. All three must finish and Core must confirm zero live model requests for the overall result to pass.

Jaryan’s `date-column` checkpoint means the conversation table included the localized next action. `date-in-step` means only the underlying step data was verified there. The separate `detail` checkpoint requires the actual tracker form to show the contact and Tehran time, with the correct ISO day in the date control. Neither date is a posting deadline.
