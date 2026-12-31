# arXiv daily digest

Checks astro-ph.EP and astro-ph.IM after each arXiv announcement, picks the
papers matching your keywords, and emails them to you as one PDF. No matching
papers means no email.

## Set up

1. **Copy this repository** if you are starting your own. It works as a public or
   private repository: passwords live in GitHub secrets, never in these files, and
   the PDFs are only emailed.

2. **Get a password for the sending account.** For Gmail, turn on 2-Step
   Verification, then create an app password at
   https://myaccount.google.com/apppasswords. Your normal password will not work.

3. **Add the secrets** in the repository under
   *Settings > Secrets and variables > Actions > New repository secret*:

   | Secret | Value |
   |---|---|
   | `EMAIL_TO` | Where to send the PDF (separate several with commas) |
   | `SMTP_USER` | The sending address, e.g. your Gmail |
   | `SMTP_PASSWORD` | The app password |
   | `SMTP_HOST`, `SMTP_PORT` | Only if not Gmail. Default: `smtp.gmail.com`, `465` |
   | `CLAUDE_CODE_OAUTH_TOKEN` | Optional. AI summaries using your Claude plan (see below) |
   | `OPENAI_API_KEY` | Optional alternative. OpenAI bills this separately from ChatGPT |

4. **Test it**: *Actions > arXiv digest > Run workflow*. The first run covers the
   last week of papers; later runs contain only new ones.

## AI summaries with your Claude plan

Needs a paid Claude plan. On your own computer:

1. Install Claude Code: `npm install -g @anthropic-ai/claude-code`
2. Run `claude setup-token`, sign in, and copy the token it prints.
3. Save it as the repository secret `CLAUDE_CODE_OAUTH_TOKEN`.

There is no API bill, but each summary counts towards your plan's usage limits.
The token lasts one year. Treat it like a password: never put it in a file here.
If a summary fails, the digest is still sent without it.

## Add to Zotero

Each paper in the PDF has an **Add to Zotero** link. It opens a small page with a
switch: on adds the paper to your library, off moves it to your Zotero trash.

1. In this repository, open *Settings > Pages*. Under *Branch*, choose `main` and
   `/docs`, then *Save*.
2. Open an **Add to Zotero** link and follow the page to create and paste a Zotero
   key. This is needed once per browser. The key stays in that browser.

The title, authors and abstract of each matched paper are saved in `docs/papers`.

## Change things

- Keywords and categories: `KEYWORDS` and `LIST_URL` at the top of `arxiv_search.py`.
  Keywords are matched against the title and abstract.
- Time: the `cron` line in `.github/workflows/arxiv-digest.yml`. GitHub can start late.
- AI model: `CLAUDE_MODEL` (or `LLM_MODEL` for OpenAI) in `arxiv_search.py`.
- What the AI focuses on: the prompt in `make_llm_whole_tex_paragraph`.
- Start again: delete `arxiv_astro_ph_results/visited_urls.json`.

## If something fails

Look at the failed run under *Actions*. Papers are only marked as
seen after the email has been sent, so a failed day is picked up by the next run
(arXiv's list goes back five announcement days).

## Run on your own computer

Needs Chrome and [pandoc](https://pandoc.org/installing.html), then
`pip install -r requirements.txt` and `python arxiv_search.py`. Without
`EMAIL_TO` it just writes the PDF to `arxiv_astro_ph_results/`.
