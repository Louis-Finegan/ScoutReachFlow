# ScoutReachFlow { .srf-visually-hidden }

![](assets/srf-wordmark.svg){ .srf-wordmark }

<span class="srf-version">Documentation · v1.0.1</span>

ScoutReachFlow is a workflow for opportunity scouting, company research and outreach.

ScoutReachFlow combines company research with independent evidence review. It helps users prepare personalised emails, manage contact history and review drafts before sending.

[Get started](setup.md){ .md-button .md-button--primary }
[View release](https://github.com/Louis-Finegan/ScoutReachFlow/releases/tag/v1.0.1){ .md-button }

!!! warning "Discovery provider notice"
    Version 1.0.1 includes a legacy Y Combinator discovery adapter based on an undocumented endpoint. Do not use it without explicit authorisation. Use verified manual seeds or the supported Brave Search API instead. Keep email delivery disabled while evaluating the workflow.

## How it works

![ScoutReachFlow workflow](diagrams/workflow-detailed.jpg)

The Python coordinator manages discovery, contact history, limits, draft approval and state. Two AI roles assess company evidence independently.

## Explore the documentation

<div class="grid cards" markdown>

- **[Getting started](setup.md)**

    Install the package and try the offline demo using fictional companies.

- **[Configuration](configuration.md)**

    Set your profile, research criteria, limits and discovery sources.

- **[Email and attachments](delivery.md)**

    Review drafts, attachments and delivery controls.

- **[Architecture](architecture.md)**

    Understand the coordinator, roles and campaign state.

- **[Extending](extending.md)**

    Explore adapter interfaces and integration points.

- **[Testing and security](testing.md)**

    Run offline tests and read the [security guidance](security.md).

</div>

Python 3.11+ · MIT licensed · [Source code](https://github.com/Louis-Finegan/ScoutReachFlow)

The offline demo makes no model calls and sends no email. See [release notes and validation](releases.md) for known limitations and the scope of testing.
