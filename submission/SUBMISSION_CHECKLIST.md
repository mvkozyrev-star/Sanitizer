# Build Week submission checklist

Deadline: **July 21, 2026 at 5:00 PM PDT**. Treat every unchecked required item as a submission blocker.

## Required before Devpost submit

- [ ] Confirm the final project name and select **Work & Productivity**.
- [ ] Copy the narrative from `DEVPOST_SUBMISSION.md` into Devpost and remove all placeholders.
- [ ] Run `/feedback` in the qualifying Codex session and paste the session ID into Devpost and the submission copy.
- [ ] Confirm that the cited primary session used **GPT-5.6**; correct the narrative if it did not.
- [ ] Record a public YouTube video under three minutes with audible narration explaining both Codex and GPT-5.6.
- [ ] Paste the public YouTube URL into Devpost.
- [ ] Publish the source repository and paste its URL into Devpost.
- [ ] If the repository is public, choose and add an appropriate open-source license before publishing.
- [ ] If the repository remains private, grant access to `testing@devpost.com` and `build-week-event@openai.com`.
- [ ] Verify the README setup instructions from a clean clone or clean directory.
- [ ] Confirm `samples/demo-input` contains fictional data only.
- [ ] Submit on Devpost and capture the confirmation page.

## Final technical check

```powershell
.\.dotnet\dotnet.exe restore DocumentProcessor.sln
.\.dotnet\dotnet.exe build DocumentProcessor.sln --configuration Release --no-restore
.\.dotnet\dotnet.exe test DocumentProcessor.sln --configuration Release --no-build
.\.dotnet\dotnet.exe list DocumentProcessor.sln package --vulnerable --include-transitive
rg -n "<[^>]+>|REPOSITORY URL|YOUTUBE URL|SESSION ID" README.md submission samples
```

Expected development-workspace result: clean Release build, 53 passing tests, and no known vulnerable packages. Reconfirm immediately before submission.

## Recommended Devpost upload order

1. Create the project and select the track.
2. Add title, tagline, and description.
3. Add the repository URL and verify judge access in an incognito browser.
4. Upload the video to YouTube, confirm it is public, and add its URL.
5. Add the Codex `/feedback` session ID.
6. Preview every field, click every link, submit, and save confirmation evidence.
