# Privacy

ScoutReachFlow runs on the user's computer. The project does not operate a central campaign service or collect campaign telemetry. External services used by a campaign have their own data policies and may charge for use.

## Local campaign data

Campaign configuration, SQLite state, source text, model results, email drafts, reply classifications, contact history, suppressions, reports and preview files may contain personal or confidential information. The application stores this material locally. Exported previews can contain actual attachments. Do not commit these files to a public repository or share them without checking the contents.

On POSIX, new application-created campaign files and directories use owner-only permissions where supported. Existing state files and SQLite sidecars are restricted where supported, but existing directories, user-created attachments and existing configuration files are not automatically secured. Use a private working directory and restrict access to backups, imported files and exports yourself. On Windows, check filesystem access permissions for your account. These measures are not encryption or a guarantee against access by privileged processes.

## External requests

- Brave Search receives search queries and applicable request metadata when used. Explicit company seeds bypass search.
- Company sites receive ordinary retrieval requests. Respect website terms and applicable restrictions.
- The configured model provider receives the profile information and bounded public source content required for research and review. ScoutReachFlow does not submit mailbox credentials, inbox bodies or attachment contents to those models. The OpenAI adapter requests `store: false`; this does not guarantee zero retention by OpenAI. Provider policies still apply, and local campaign storage does not imply local model inference.
- The configured mail provider processes messages, selected attachments and delivery metadata only as part of enabled, authorised mail operations. Separate inbox synchronisation reads replies into local campaign state as needed.

Review the policies of each service before using it. In particular, do not place secrets or unnecessary personal information in a profile, search query or company seed.

## Retention and deletion

Page and model cache lifetimes are configurable. Expired cache entries are no longer used. To see the number of expired cache entries eligible for cleanup:

```bash
scoutreachflow cache-cleanup
```

To remove the expired entries explicitly:

```bash
scoutreachflow cache-cleanup --apply
```

This cleanup affects only expired cache rows. It does not remove contact history, suppression records, drafts, reports, attachments or messages from the mailbox. It is not guaranteed physical erasure from databases, journals, backups or storage media.

Campaign records and exports are retained locally until deliberately removed. Review your retention needs periodically and remove obsolete reports, attachments and backups when appropriate. Keep the minimum history and suppression information necessary to prevent repeated outreach and respect opt-outs. Do not delete the ledger simply to reset sending limits. If creating a new campaign, export and import prior history and suppressions as required.

## Your responsibility

Choose lawful sources, respect opt-outs, verify recipients and use conservative sending limits. Delivery is disabled by default and manual approval is the default mode. No software setting guarantees compliance with applicable privacy, employment or anti-spam law.

See `SECURITY.md` for credentials and safe delivery.
