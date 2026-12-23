# ScoutReachFlow v1.0.0

The first public release of ScoutReachFlow introduces a configurable Python workflow for startup research and personal outreach.

## Highlights

- **Company discovery:** Y Combinator, optional Brave Search and supplied company lists.
- **Research and review:** Two AI roles assess company evidence against user-defined criteria using OpenAI or Claude.
- **Drafting:** Personalised email previews with optional local document attachments.
- **Delivery:** Manual approval, optional bounded automation, contact history and reply handling.
- **Local control:** Campaign configuration, database and reports remain on your device.

## Getting started

Follow the [README](README.md) to run the offline demo, then the [setup guide](docs/setup.md) to configure a real campaign.

## Validation

The offline suite covers both model adapters, discovery, draft approval, attachments, delivery and reply handling using simulated external services. See [validation](VALIDATION.md) for the observed results.

Native Windows and macOS CI and live model/mail integration checks are not yet verified. No live delivery or performance claims are made.

## Known limitations

- YC discovery is limited to its directory and configured page window; the public endpoint has no supported developer contract.
- Retrieval supports public static company pages, not JavaScript-rendered sites or external ATS pages.
- Email addresses must be published on retrieved company pages; deliverability is not verified.
- Independent review can still share model errors. Human approval is the default.
- SMTP acceptance is not a guarantee of inbox delivery; uncertain sends require manual reconciliation.
