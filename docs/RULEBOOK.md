# Set the rules with a document

The Rulebook no longer contains a form for individual rules, types, weights, or thresholds. Your standard is a document.

1. Open **Rulebook**.
2. Choose **Upload rules document**, or drop a file into the upload area. Supported formats: PDF, DOCX, PPTX, XLSX, TXT, Markdown, CSV, JSON, and HTML. Scanned PDFs need OCR first; older binary DOC/XLS/PPT files are not supported. File and text limits remain 15 MB and 200,000 extracted characters.
3. Alternatively, choose **Create a rules document**. Write or paste the complete standard into the single document editor, then choose **Preview rules document**. Its title is inferred from the document.
4. Read the extracted source and review any interpretation notices. Your current rulebook remains active while you preview.
5. Choose **Use this rulebook**, then **Activate rulebook**. Existing documents need a new review and approval before they are searchable again.

To update the rules later, upload a replacement or author a new rules document. The source document is kept with the active policy version and can be downloaded as normalized text. One rulebook applies to the entire workspace.

## A quick manager demonstration

Use **Download example rulebook** in the Rulebook, then upload the downloaded file. The equivalent example is also included at `examples/team-standard.md`. It defines an 85% threshold, required sections, an owner field, sufficient length, and no unfinished TBD notes. Its clear requirements run without an AI key.

Then return to Overview, choose **Try a sample**, inspect the gap, preview the proposed fix, apply it, and run the review again. Add the passing document to the knowledge base and search for `onboarding`.

## Write the standard naturally

For example:

```text
# Team document standard
Pass threshold: 85%
- Must include a section named "Purpose".
- Must include a section named "Scope".
- Must include the phrase "Owner:".
- Must include a section named "Procedure".
- Must contain at least 120 words.
- Critical: Must not contain the phrase "TBD".
```

If no threshold is stated, the current threshold is preserved. New checks have equal weight; an explicitly critical requirement must pass regardless of the score. There are no separate settings boxes to fill in.

Uploaded standards can also contain nuanced requirements such as “Every scientific claim must be supported by a credible source.” These require AI interpretation. The app preserves them, labels the need for AI, and blocks ingestion while a check is unverified. Add a valid `AI_API_KEY` to enable those checks. It does not pretend a keyword check can judge evidence quality, and it does not use the rules document itself as evidence that the candidate satisfies a rule.

Inspect the preview when your document contains complex formatting, conditions, tables, or several obligations in one sentence. The full source remains available as context; uncertain requirements are routed to AI rather than weakened into incomplete literal checks. AI conclusions still need human judgment.

## Updating your existing installation

1. Stop the old app with Control+C and keep a backup of its folder.
2. Extract the updated ZIP into a new folder and open that folder in VS Code.
3. To keep your documents and configuration, copy the old `data` folder and your private `.env` file into the new project. Keep those files private. Do not copy `.venv` or `node_modules` between installations.
4. Run `npm ci`, `npm run setup`, and `npm run dev`.

The database update adds storage for rulebook previews without deleting existing documents or the current standard. Older standards appear as a readable document until you activate a replacement. The standard local address remains port 5173.
