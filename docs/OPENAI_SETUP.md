# Connect OpenAI and complete a document review

Using a Google Gemini key instead? Follow [Gemini setup](GEMINI_SETUP.md); a Gemini key, Gemini API address, and Gemini model must be configured together.

The app running at `localhost:5173` is on your own computer. Its Python server needs an OpenAI API key to interpret the meaning of uploaded rules. A key configured in a different project or in a cloud workspace does not automatically reach this project.

## 1. Add your key privately

In VS Code, open the project folder containing `package.json`, `backend`, and `frontend`.

If a file named `.env` already exists, open it. Otherwise create a file named exactly `.env` beside `package.json`; you can also copy `.env.example` and rename the copy. Keep existing settings, and add or update these three lines (one copy of each):

```dotenv
AI_API_KEY=your_actual_openai_api_key
AI_BASE_URL=https://api.openai.com/v1
AI_MODEL=gpt-4o-mini
```

Replace `your_actual_openai_api_key` with your actual key in that local file. Do not put it in chat, a screenshot, frontend code, the browser's workspace access-key dialog, or GitHub. `.env` is ignored by Git. Do not add a `VITE_` prefix to the key.

Your OpenAI API project needs model access and available billing credit. ChatGPT subscription payments do not include API usage. Check API billing in your own account at <https://platform.openai.com/settings/organization/billing/overview> if necessary.

## 2. Restart and verify

Save `.env`. In the terminal running the app, press **Ctrl+C** and then run:

```bash
npm run dev
```

Open <http://localhost:5173>, refresh the page, and choose **Settings → Check AI connection**. Wait for the successful connection result before the demonstration. This sends a small model request with no documents and may incur a tiny API charge.

![AI setup and connection check in Settings](screenshots/ai-setup.png)

If the app still says no key is configured, confirm `.env` is in the same folder as `package.json`, that you restarted the terminal process for this folder, and that there is no duplicate blank `AI_API_KEY` line. Explicitly exported environment variables override `.env` values.

| Connection result | Next step |
| --- | --- |
| Access rejected | Check the key belongs to the intended API project, has not been revoked, and can use the selected model. |
| Out of quota or rate-limited | Check API billing/credit and project spending limits; retry later if it is a temporary rate limit. |
| Model or configuration error | Confirm the base URL and model shown above, or a model supported by your account. |
| Cannot reach provider / timeout | Check your connection and any company proxy or firewall restrictions. |

Do not remove real rules to bypass an AI configuration problem. An incomplete review has no valid compliance score and cannot enter the knowledge base.

## 3. Refresh the rulebook from the earlier version

If the previous app showed rules such as “Page 1” or repeated document headers, those checks were saved with the old rulebook. Installing this update does not silently change an active standard.

Open **Rulebook**, upload the original rules PDF/DOCX or other supported file again, inspect the preview, then select **Use this rulebook → Activate rulebook**. The updated reader combines wrapped prose and avoids treating obvious pagination, contents entries, and running headers as individual requirements. It preserves the entire source for contextual AI review.

Activating the refreshed rulebook clears old scores and removes old search entries until the documents pass a new review. Your uploaded document text remains saved.

## 4. Run the complete workflow

1. Open **Documents** and select or upload the document you want assessed. The Rulebook holds your standard; Documents holds the content being checked against it.
2. Select **Run quality review** or **Review again**. Wait for completion. Reviews can take time depending on document length, rule count, and provider speed.
3. Read the actual gaps and supporting evidence. **Not verified** means a check could not be completed; it is separate from a failed requirement.
4. Choose **Preview suggested fixes** for assessed gaps. Inspect the proposed changes and apply them to the editor. Supply missing facts yourself; AI must not invent an owner, date, approval, citation, or other evidence.
5. Save/review again. Once the document meets the threshold and all mandatory checks, choose **Add to knowledge base**.
6. In **Knowledge base**, search for a topic present in that document. Retrieved source passages are shown; connected AI can generate an answer with source citations.

The connection check proves a model request works at that moment. It does not promise every document passes or that every AI judgment is correct. For a manager demonstration, use the actual intended rulebook and a suitable non-sensitive sample document, then rehearse this sequence once.

## Updating an existing local copy

Stop the old app before replacing files. Keep a backup of its folder. The source ZIP contains code, not your key or database. You can extract it into a new folder and open that folder in VS Code, then run `npm ci` and `npm run setup` once. Copy your private `.env` into the new folder if you already created it. To retain your documents, copy the old `data` folder while the old server is stopped (or use the existing absolute `PIVOT_DATA_DIR`). Do not run both copies against the same database at once.

Start with `npm run dev`, verify the AI connection, and refresh any rulebook containing the old page/header checks as described above. No new dependencies were added in this update.
