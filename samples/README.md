# Fictional Build Week demo

Every name and value in this directory is fictional. The samples are safe to show publicly.

## Reproduce the main workflow

1. Launch Sanitizer and choose **New project**.
2. Create a project named `Build Week Demo` in a temporary local folder.
3. Choose **New submission** and add the `samples/demo-input` folder.
4. Continue to the rules step and import `samples/demo-policy.json`.
5. Confirm the policy masks `Acme Thermal Systems` as `[CUSTOMER]` and deletes `Project Nightfall`.
6. Submit and wait for processing to complete.
7. Choose **Review pending documents**, compare the source and derivative, and approve verified documents.
8. Search approved documents for `CHWP-1`.
9. Choose **Prepare AI Workspace**, complete the export details, and inspect the generated workspace.
10. Verify that neither `Acme Thermal Systems` nor `Project Nightfall` appears anywhere in exported content or paths.

The exported workspace should contain approved sanitized Markdown, project instructions, an index, relationships, and a portable catalog. Exact derived filenames depend on the generated project and document IDs.
