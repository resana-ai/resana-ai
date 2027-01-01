<p align="center"><img src="assets/marks/resana-core.png" alt="" width="84" height="84" align="absmiddle"></p>

<h1 align="center">Resana AI</h1>

<p align="center"><strong>From the first search to the first day.</strong></p>

<p align="center"><a href="https://github.com/resana-ai/resana-core">Resana Core</a> · <a href="https://github.com/resana-ai/resana-ai#product-directory">17 products</a> · <a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md">AI agents</a> · <a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-kubernetes">Kubernetes</a> · <a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md">API and MCP</a> · <a href="PACKAGES.md">Packages</a></p>

Resana brings hiring teams and job seekers into the same process. A candidate chooses which résumé to share. A recruiter sees the evidence behind a decision. Both can ask an AI assistant to prepare the next step, and each stays in control of their own records.

<p align="center">
<a href="https://github.com/resana-ai/resana-ai#one-opening-two-people"><picture>
<source media="(prefers-reduced-motion: reduce)" srcset="assets/career-journey.png">
<img src="assets/career-journey.gif" width="100%" alt="A résumé reaches the review desk and the team schedules an interview">
</picture></a>
</p>

<p align="center">
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md"><img src="assets/badges/copilot.svg" height="28" alt="AI assistant"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md#mcp-tools"><img src="assets/badges/tools.svg" height="28" alt="Core MCP tools"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md#registered-workflows"><img src="assets/badges/agents.svg" height="28" alt="Core workflows"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md#declared-scopes"><img src="assets/badges/permissions.svg" height="28" alt="Permissions"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/features.md"><img src="assets/badges/features.svg" height="28" alt="Core guides"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md#http-operations"><img src="assets/badges/interfaces.svg" height="28" alt="Core API"></a>
</p>

## One opening, two people

**Maya is applying for a design role.** She saves the listing in [Jaryan](https://github.com/resana-ai/jaryan), edits a version of her résumé in [Vitrin](https://github.com/resana-ai/vitrin) and checks an application draft in [Jooya](https://github.com/resana-ai/jooya). She can keep other versions private. When she is ready, she reviews the destination and the exact résumé before submitting.

[![A résumé in the Vitrin editor beside its preview](assets/vitrin-editor.png)](https://github.com/resana-ai/vitrin)

**Reese is hiring for the same role.** Reese reviews applications in [Kadr](https://github.com/resana-ai/kadr), offers a time through [Vaght](https://github.com/resana-ai/vaght) and collects structured feedback in [Sohbat](https://github.com/resana-ai/sohbat). After a hiring decision, the team can assign individual onboarding tasks in [Pazira](https://github.com/resana-ai/pazir).

[![A recruiter reviews applications for a product designer role in Core](assets/applications.png)](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/features.md)

> [!TIP]
> Start with one opening and one test applicant. Follow the same record through each product you connect. This makes it easy to see which handoff still needs a person.

## Ask Copilot to show its work

> Which applications came in this month, which roles are still open and who is waiting for a reply?

Open the right organization in <img src="assets/marks/resana-core.png" alt="" width="26" height="26" align="absmiddle"> [Resana Core](https://github.com/resana-ai/resana-core) and choose a hiring workflow. Check the date range and connected products. A completed tool call shows which records the assistant consulted. A proposed action can require an authorized person to review the recipient, the change and the account that will carry it out.

[![Connected products, application counts and hiring activity in Resana Core](assets/workspace.png)](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md)

| When you need to | Where to look |
| --- | --- |
| Inspect a workflow before starting it | [Registered workflows](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md#registered-workflows) |
| Understand which actions require access | [Permissions](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md#declared-scopes) |
| Connect a model and review its limits | [Model setup](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md#connect-a-model-in-core) |
| Reconcile an interrupted task | [Recovery guide](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/agents.md#when-a-run-stops) |

> [!IMPORTANT]
> A disconnected product can leave gaps in a report. Check the source and the last successful tool result before treating a blank list as zero. An approval record alone does not prove that a message reached its recipient.

## Product directory

The suite has six Hire products, five Shared services and six Talent products. Each product repository is a starting point for its own workspace. Core supplies shared identity, organization boundaries, events and agent controls. Read the product setup guide for required services and integrations.

### Hire · Plan the role and bring someone on board

| Product | What you can do | Guides |
| --- | --- | --- |
| <img src="assets/marks/niroo.png" alt="" width="26" height="26" align="absmiddle"> [Niroo](https://github.com/resana-ai/niroo) | Compare staffing proposals, budgets and approvals before publishing a role. | [Features](https://github.com/resana-ai/niroo/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/niroo/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/niroo/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/ahanroba.png" alt="" width="26" height="26" align="absmiddle"> [Ahanroba](https://github.com/resana-ai/ahanroba) | Import résumés, search your talent pool and review permission to contact someone. | [Features](https://github.com/resana-ai/ahanroba/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/ahanroba/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/ahanroba/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/moaref.png" alt="" width="26" height="26" align="absmiddle"> [Moaref](https://github.com/resana-ai/moaref) | Invite employee referrals and track each candidate and the reward rules. | [Features](https://github.com/resana-ai/moaref/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/moaref/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/moaref/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/fori.png" alt="" width="26" height="26" align="absmiddle"> [Fori](https://github.com/resana-ai/fori) | Fill branch and shift vacancies and follow up after a trial shift. | [Features](https://github.com/resana-ai/fori/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/fori/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/fori/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/kadr.png" alt="" width="26" height="26" align="absmiddle"> [Kadr](https://github.com/resana-ai/kadr) | Review applications, assign interview steps and track a decision through the pipeline. | [Features](https://github.com/resana-ai/kadr/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/kadr/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/kadr/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/pazira.png" alt="" width="26" height="26" align="absmiddle"> [Pazira](https://github.com/resana-ai/pazir) | Prepare contracts, assign onboarding tasks and check first-week progress. | [Features](https://github.com/resana-ai/pazir/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/pazir/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/pazir/blob/main/docs/guide/en/deployment.md) |

### Shared · Coordinate everyone involved in the decision

| Product | What you can do | Guides |
| --- | --- | --- |
| <img src="assets/marks/vaght.png" alt="" width="26" height="26" align="absmiddle"> [Vaght](https://github.com/resana-ai/vaght) | Offer availability, resolve time zones and manage interview bookings. | [Features](https://github.com/resana-ai/vaght/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/vaght/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/vaght/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/sohbat.png" alt="" width="26" height="26" align="absmiddle"> [Sohbat](https://github.com/resana-ai/sohbat) | Prepare a structured interview, collect scorecards and compare observations. | [Features](https://github.com/resana-ai/sohbat/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/sohbat/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/sohbat/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/tavan.png" alt="" width="26" height="26" align="absmiddle"> [Tavan](https://github.com/resana-ai/tavan) | Build skills assessments and review submissions against a rubric. | [Features](https://github.com/resana-ai/tavan/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/tavan/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/tavan/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/tik.png" alt="" width="26" height="26" align="absmiddle"> [Tik](https://github.com/resana-ai/tik) | Request consent, check credentials and follow verification disputes. | [Features](https://github.com/resana-ai/tik/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/tik/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/tik/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/shafaf.png" alt="" width="26" height="26" align="absmiddle"> [Shafaf](https://github.com/resana-ai/shafaf) | Compare compensation and interview experiences with moderated contributions. | [Features](https://github.com/resana-ai/shafaf/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/shafaf/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/shafaf/blob/main/docs/guide/en/deployment.md) |

### Talent · Choose a role and prepare an application

| Product | What you can do | Guides |
| --- | --- | --- |
| <img src="assets/marks/jaryan.png" alt="" width="26" height="26" align="absmiddle"> [Jaryan](https://github.com/resana-ai/jaryan) | Search openings, save a posting and track the next follow-up. | [Features](https://github.com/resana-ai/jaryan/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/jaryan/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/jaryan/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/vitrin.png" alt="" width="26" height="26" align="absmiddle"> [Vitrin](https://github.com/resana-ai/vitrin) | Turn verified work history into tailored résumés and controlled share links. | [Features](https://github.com/resana-ai/vitrin/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/vitrin/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/vitrin/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/jooya.png" alt="" width="26" height="26" align="absmiddle"> [Jooya](https://github.com/resana-ai/jooya) | Compare job requirements and draft an application for personal review. | [Features](https://github.com/resana-ai/jooya/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/jooya/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/jooya/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/masir.png" alt="" width="26" height="26" align="absmiddle"> [Masir](https://github.com/resana-ai/masir) | Plan a career change, save learning material and review weekly goals. | [Features](https://github.com/resana-ai/masir/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/masir/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/masir/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/tajrobe.png" alt="" width="26" height="26" align="absmiddle"> [Tajrobe](https://github.com/resana-ai/tajrobe) | Find a mentor and book a session around a specific career question. | [Features](https://github.com/resana-ai/tajrobe/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/tajrobe/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/tajrobe/blob/main/docs/guide/en/deployment.md) |
| <img src="assets/marks/separ.png" alt="" width="26" height="26" align="absmiddle"> [Separ](https://github.com/resana-ai/separ) | Compare offers and draft questions about contract terms before accepting. | [Features](https://github.com/resana-ai/separ/blob/main/docs/guide/en/features.md) · [Agents](https://github.com/resana-ai/separ/blob/main/docs/guide/en/agents.md) · [Setup](https://github.com/resana-ai/separ/blob/main/docs/guide/en/deployment.md) |

## System design

Use the diagram to follow a request from a signed-in workspace through Core and the connected services. For a closer look, open the component diagrams in the individual repositories.

[![Core and its connections to Hire, Shared and Talent](assets/ecosystem.png)](https://github.com/resana-ai/resana-core/blob/main/docs/images/ecosystem.svg)

<p align="center">
<a href="https://github.com/resana-ai/resana-core/blob/main/DEVELOPMENT.md"><img src="assets/badges/python.svg" height="28" alt="Python"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/interfaces.md"><img src="assets/badges/fastapi.svg" height="28" alt="FastAPI"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/architecture/system.json"><img src="assets/badges/postgres.svg" height="28" alt="PostgreSQL"></a>
<a href="https://github.com/resana-ai/resana-core"><img src="assets/badges/web.svg" height="28" alt="Jinja2"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-docker"><img src="assets/badges/docker.svg" height="28" alt="Docker Compose"></a>
</p>

## Start with Core

Install Docker with Compose v2, Git, Make and OpenSSL. Use a development environment with an empty database. From a clean directory, start Core and inspect the running services.

```bash
git clone https://github.com/resana-ai/resana-core.git
cd resana-core
make up
docker compose -p resana-core ps
```

Open [Core on port 8080](http://localhost:8080). Create a test organization, then follow a product’s setup guide to configure its public address and sign-in callback. Keep the development signing material and provider keys outside your Git history.

## Deploy the services you need

Choose a version in the [package directory](PACKAGES.md). Each entry pairs a Helm chart with the exact image digests built from the same commit. Use the [release manifest](releases.json) to pin those versions in your deployment or open [GitHub Packages](https://github.com/orgs/resana-ai/packages) to inspect the registry.

<p align="center">
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-kubernetes"><img src="assets/badges/kubernetes.svg" height="28" alt="Core Kubernetes workloads"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-kubernetes"><img src="assets/badges/helm.svg" height="28" alt="Helm"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-ansible"><img src="assets/badges/ansible.svg" height="28" alt="Ansible"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-infrastructure"><img src="assets/badges/tofu.svg" height="28" alt="OpenTofu"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-infrastructure"><img src="assets/badges/terraform.svg" height="28" alt="Terraform"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-vagrant"><img src="assets/badges/vagrant.svg" height="28" alt="Vagrant"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-flux"><img src="assets/badges/flux.svg" height="28" alt="Flux"></a>
</p>

| Path | First check |
| --- | --- |
| [Kubernetes and Helm](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-kubernetes) | Render the chart and check workloads, image digests and resource requests. |
| [Ansible](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-ansible) | Review inventory, namespace and values in check mode. |
| [OpenTofu or Terraform](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-infrastructure) | Choose one state owner. Read the plan before applying changes. |
| [Vagrant](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-vagrant) | Use a disposable lab to rehearse infrastructure changes. |
| [Flux](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/deployment.md#deploy-flux) | Confirm which repository and revision reconcile the Helm release. |

<p align="center">
<a href="PACKAGES.md"><img src="assets/badges/ghcr.svg" height="28" alt="GitHub Container Registry"></a>
<a href="https://github.com/resana-ai/resana-core/blob/main/docs/releases.md"><img src="assets/badges/signatures.svg" height="28" alt="Signature verification"></a>
</p>

> [!CAUTION]
> Verify the signed chart, image digests and checksums against the reviewed commit before rollout. Run a staging workflow with synthetic accounts before connecting a real hiring inbox.

[Verify a change in OpenSandbox](VERIFY.md) · [Release verification](https://github.com/resana-ai/resana-core/blob/main/docs/releases.md) · [Download the offline manuals](https://raw.githubusercontent.com/resana-ai/resana-core/main/docs/Resana-guides.zip) · [Browse all products](https://github.com/resana-ai/resana-core/blob/main/docs/guide/en/products.md)
