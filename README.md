# Humanizer

Rewrite AI-written stories, heroic fantasy and movie scripts so they read as human written.

Three parts work together:

1. **An instruction set** that Claude follows (`instructions/`). It says what machine-written prose looks like and how to fix it, with separate modules for storytelling, heroic fantasy and screenplays.
2. **A lexical bank** of free, public domain, human-written texts (`data/bank.db`, built from `corpus/sources.json`). For every input, the backend reads the input's vocabulary, finds passages in the bank that share it, measures how those passages are written, and hands both the passages and the measurements to Claude.
3. **A Python backend** (FastAPI, CLI and a small web page) that runs the loop: scan, retrieve, measure, prompt, check, retry.

The project lives in a git repository and ships with a GitHub Actions workflow, so it can be pushed to GitHub and tested on every commit.

## How a rewrite works

```
 your AI text
      |
      v
 1. scan            tells.py       finds stock phrases, "not X but Y", body cliches, dashes, even rhythm
 2. pick a mode     pipeline.py    heroic fantasy, storytelling, screenplay or general
 3. read the vocabulary of the text
 4. search the bank bank.py        SQLite FTS5, Porter stemming, BM25, then a "mode fit" re-rank
 5. measure         style.py       sentence rhythm, openers, adverbs, similes, contractions... input vs exemplars
 6. prompt Claude   prompts.py     instructions + exemplars + tell report + measurements + your text
 7. check           pipeline.py    no dashes, length, names kept, no copying from exemplars, tells reduced
 8. retry once      pipeline.py    if a check fails, Claude gets the failures and fixes its draft
      |
      v
 rewritten text + before/after scores + the exemplars used
```

## Quick start

Requires Python 3.10 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env            # then put your ANTHROPIC_API_KEY and an email in it

humanize setup                  # downloads 13 starter texts from GitHub and builds the bank (about 5 seconds)
humanize serve                  # web app at http://127.0.0.1:8000
```

No API key yet? Everything except the final model call still works, and the app switches to prompt-only mode: it builds the full prompt and you paste it into Claude yourself.

### Three ways to use it

| Way | Needs | What you do |
| --- | --- | --- |
| Claude Project | a Claude account | Paste `claude_project/INSTRUCTIONS.md` into a Project's custom instructions. Paste your text in the chat. |
| Prompt-only | Python | `humanize rewrite story.txt --dry-run` prints a system prompt and a message with exemplars and measurements. Paste both into Claude. |
| Full backend | Python and `ANTHROPIC_API_KEY` | `humanize serve` for the web page, `humanize rewrite story.txt` for the CLI, or call the HTTP API. |

### CLI

```bash
humanize analyze story.txt                       # tell report, mode guess, lexical genre match
humanize search story.txt -k 5                   # show the exemplar passages that would be used
humanize rewrite story.txt --strength medium     # full rewrite
humanize rewrite ep12.txt --mode heroic_fantasy --profile plain
humanize rewrite scene.fountain --mode screenplay
humanize rewrite story.txt --dry-run             # prompt only
humanize instructions --mode screenplay          # print the assembled instructions
humanize instructions --write-project            # regenerate claude_project/INSTRUCTIONS.md
humanize stats                                   # what is in the bank
humanize check story.txt rewrite.txt --profile plain   # run the backend's checks on a rewrite made elsewhere
humanize rewrite story.txt --dry-run --prompt-dir work/prompt   # write system.md and message.md instead of printing
humanize install-skill                           # install /myhumanizer for Claude Code (see below)
humanize book book.txt out.txt                   # a whole book, in parts (see Long texts and whole books)
```

## Using it from Claude Code with /myhumanizer

Claude Code runs on your computer, so it can run `git` and the `humanize` command. The repository ships with:

- `.claude/skills/myhumanizer/SKILL.md`, the `/myhumanizer` command, generated from `claude_skill/myhumanizer.template.md`.
- `.claude/settings.json`, which lets Claude run `humanize`, `pytest` and everyday git (`status`, `diff`, `log`, `show`, `add`, `commit`) without asking. `git push` asks every time. Force pushes, `git reset --hard`, `git clean` and reading `.env` are blocked.

**Setup, once.**

```bash
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
humanize setup                         # builds the bank
claude                                 # start Claude Code in this folder
```

Start `claude` from the activated shell so it can find `humanize`. In Claude Code, run `/permissions` to see the rules from `.claude/settings.json` and `/doctor` to check the setup.

**Use.**

```
/myhumanizer ep12.txt                          medium strength, plain profile
/myhumanizer ep12.txt heavy lyrical
/myhumanizer scene.fountain screenplay light
/myhumanizer ep12.txt api                      use the backend's own API call (needs ANTHROPIC_API_KEY)
/myhumanizer status
/myhumanizer setup
/myhumanizer serve
```

By default Claude is the rewriter, so no API key and no extra API cost are needed. The skill runs `humanize rewrite --dry-run --prompt-dir work/prompt`, which writes the instructions and a message holding the exemplars, tell report and style measurements. Claude reads both, writes the rewrite to `work/`, and runs `humanize check`. It fixes any failed check and shows you the full text in chat. `work/` is git-ignored scratch space.

**From any folder.** Run `humanize install-skill` inside the activated environment. It writes `~/.claude/skills/myhumanizer/SKILL.md` (on Windows, `%USERPROFILE%\.claude\skills`) with the absolute path of this repository and of the `humanize` command, so `/myhumanizer` works in every project. Claude Code may ask you to approve commands the first time, because the repository is outside the folder you started in. Run it again if you move the repository or recreate the virtual environment.

**Git.** Ask Claude "commit these changes" and it can run `git status`, `git add` and `git commit`. Pushing needs your own GitHub sign-in on your computer (an SSH key, or `gh auth login`), and Claude will ask before it pushes. After editing `claude_skill/myhumanizer.template.md`, run `humanize install-skill --project` to refresh the committed skill. CI fails if it is out of date.

## Long texts and whole books

`humanize rewrite` sends one text in one call, with a 60,000 character input limit, so a book needs its own command. `humanize book` cuts the text into parts of about 2,200 words, rewrites each part, and joins them.

```bash
humanize book book.txt --dry-run                      # parts, words, rough token count, no cost
humanize book book.txt book.humanized.txt --first 2   # cheap trial on the first two parts
humanize book book.txt book.humanized.txt             # the whole book
```

- **Paragraph layout.** Word's "Save as plain text" puts every paragraph on its own line with no blank lines. The command detects that, treats each line as a paragraph, finds the chapter headings, and writes the result in the same layout. Use `--paragraphs lines` or `--paragraphs blank` to force one or the other. Parts under 40 words, such as a title line, are copied as they are.
- **Cuts.** Chapter headings (`Chapter 3`, `Part Two`, `Prologue`, `# Title`) always start a new part and are kept out of the rewrite, so they come back unchanged. A chapter of up to about 3,200 words is one part. A longer chapter is cut into even parts, at scene breaks (`* * *`, `---`) or between paragraphs. A paragraph is never cut, unless it alone is longer than about 3,200 words.
- **Names.** Every name stays as written: people, places, schools, orders, ranks and titles, including multi-word names such as "Luminary Order". The command reads the names from the whole book, hands each part its list, and checks that every use survived. A name used up to 6 times in a part must keep all of its uses; a more frequent name may lose up to 15 percent where two sentences merge. A part that loses a name is sent back with the exact input sentence, up to 3 tries by default (`--attempts`). If a part still fails, the end of the run lists the missing names so you can fix them by hand.
- **Continuity.** Each part is rewritten with the last 110 words of the previous rewrite as context, with the instruction to keep voice, tense, point of view and names consistent. The mode is detected once from the start of the book and used for every part.
- **Resume.** Each finished part is saved under `work/<name>-book/out/`. If the run stops (network, rate limit, closed window), run the same command again and it continues. Changing the text or the options needs `--fresh`, or another `--work-dir`.
- **Checks.** Every part goes through the same checks as a single rewrite, with up to `--attempts` tries. Parts that still fail a check are listed at the end and in `work/<name>-book/report.json`. Read those yourself.
- **Cost.** It needs `ANTHROPIC_API_KEY`. A 40,000 word book is about 17 parts, which is roughly 200,000 input tokens and 60,000 to 80,000 output tokens. `--dry-run` prints the estimate for your own file. Check the current price of your model before a full run.

Without an API key, Claude Code can do the same job piece by piece: `/myhumanizer book book.txt book.humanized.txt`. It uses `humanize split` and `humanize join`, rewrites every part itself, checks each one, and stops and resumes cleanly because finished parts stay on disk. That route uses a lot of your Claude usage on a whole book.

## The instruction set

| File | Purpose |
| --- | --- |
| `instructions/core.md` | Hard rules (keep meaning, no dashes, keep names, output only the text), the work order, the full catalog of machine-writing tells and their fixes, how to use exemplars, strength levels, final checklist. |
| `instructions/modules/storytelling.md` | POV, scene shape, showing and telling, pacing, serial episodes. |
| `instructions/modules/heroic_fantasy.md` | Voice, combat, magic, lore delivery, oaths, genre cliches. |
| `instructions/modules/screenplay.md` | Format, action lines, dialogue and subtext, adaptation from prose. |
| `instructions/modules/general.md` | Non-fiction fallback. |
| `instructions/profiles/plain.md` | Pure storytelling: minimal figurative language, redundancy and narrator filler cut, sensory and inner detail kept. |
| `instructions/profiles/lyrical.md` | Richer imagery, still specific. |

The backend sends `core` plus the matching module plus the chosen profile as the system prompt. Edit these files freely. The behavior changes on the next request, and `humanize instructions --write-project` refreshes the Claude Project file.

## The lexical bank

The bank is a SQLite file. Each text is cut into passages of about 180 words that keep paragraph boundaries. Passages are indexed with FTS5 using the Porter stemmer, so "walked" and "walking" match.

**Retrieval.** The input's content words are ranked by frequency, words that are very common across the whole bank are dropped, and the rest become an OR query ranked with BM25. The top candidates are re-ranked by "mode fit", which compares dialogue share and sentence length with the input, so a dialogue-heavy input gets dialogue-heavy exemplars. No more than two passages come from one book.

**Genre.** A per-genre word-count table (the lexicon) feeds a smoothed naive Bayes score, so `humanize analyze` can tell you which part of the bank your vocabulary resembles.

**What goes in.** Public domain only by default.

- `humanize fetch --source starter` pulls one zip from GitHub (the NLTK project's copy of 18 Project Gutenberg texts). It gives Alice in Wonderland, Moby Dick, Chesterton, Austen and three Shakespeare plays. Good for a first working bank, but it has no heroic fantasy.
- `humanize fetch --source gutenberg --ingest` fetches the list in `corpus/sources.json`: Dunsany, Eddison, MacDonald, Morris, Pyle, Haggard, Burroughs, Sabatini, Scott, Dumas, Beowulf, Malory, Homer, the Volsunga Saga, the Kalevala, Grimm, Andersen, Lang and more. It waits 5 seconds between requests and identifies itself with `HUMANIZER_CONTACT`. Project Gutenberg asks automated tools to be gentle and recommends mirrors for bulk use, so set `GUTENBERG_MIRROR` to a mirror you trust, or download books in a browser and drop them in `data/raw/<genre>/`.
- Your own texts: put `.txt`, `.md` or `.fountain` files in `data/raw/<genre>/` and run `humanize ingest`, or use `humanize add FILE --title ... --genre heroic_fantasy`.

Entries in the Gutenberg list that were checked against the catalogue are marked `"verified": true`. For the others the downloader reads the `Title:` line of the file and skips the book if it does not match, so a wrong ID never pollutes the bank.

**Movie scripts.** There is no public domain screenplay collection to bundle. The `dialogue_drama` genre (Shakespeare in the starter set, more plays can be added) stands in for dialogue. For real screenplay exemplars, put scripts you are allowed to use in `data/raw/script/`. You are responsible for the rights to anything you add. Exemplar passages are sent to the Claude API as part of the prompt when you run a rewrite.

Genres used by the retrieval: `heroic_fantasy`, `epic_myth`, `adventure`, `fairy_tale`, `literary`, `dialogue_drama`, `script`. Any folder name under `data/raw/` becomes a genre.

## The tell scanner

`lexicon/ai_tells.json` holds the lists: stock words, stock phrases, body-language cliches, emotion frames, announcer lines, "not X but Y" patterns, explaining tails, filler transitions and common AI default names. Edit the JSON to add or remove entries. No code change is needed.

The scanner also measures structure: how even the sentence lengths are, how many paragraphs end on a short punchy line, runs of sentences with the same opener, simile density and paragraph uniformity. The score runs from 0 to 100, higher meaning more machine-like.

It is a style aid for editing. It is not an AI detector, it does not predict what any detector will say, and the project does not try to defeat detectors. The goal is better prose.

## Checks and retries

After each draft the engine checks that: no em or en dashes remain, length is within bounds, names from the input survive, no new markdown appeared, there is no preamble or closing remark, no run of 7 or more words is copied from an exemplar, and the tell score dropped. A failed check sends Claude a short list of what to fix and asks for a revised draft (up to `attempts`, default 2). If dashes still remain at the end they are removed mechanically. Rhythm is reported as a warning.

## HTTP API

| Method and path | Body | Returns |
| --- | --- | --- |
| `GET /api/health` | | status, model, bank size, modes, profiles |
| `GET /api/bank` | | documents and genres in the bank |
| `GET /api/instructions?mode=&profile=&project=` | | assembled instructions |
| `POST /api/analyze` | `{text}` | tells, fingerprint, mode, genre scores |
| `POST /api/exemplars` | `{text, mode, k}` | matching passages |
| `POST /api/humanize` | `{text, mode, profile, strength, k, attempts, dry_run, rename_stock_names, include_prompt}` | rewrite, scores, checks, exemplars, comparison |
| `POST /api/bank/add` | `{title, author, genre, kind, license, text}` | off unless `HUMANIZER_ENABLE_BANK_WRITE=1` |

Set `HUMANIZER_API_TOKEN` to require `Authorization: Bearer <token>` on everything except health. Do that before exposing the server beyond your own machine, because each rewrite spends API credit. There is no rate limiting. Put it behind a proxy that has some if it is public.

## Configuration

Set in `.env` or the environment.

| Variable | Default | Meaning |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | none | Enables rewrites. Without it the app is prompt-only. |
| `HUMANIZER_MODEL` | `claude-sonnet-5-5` | Model used for rewrites. |
| `HUMANIZER_TEMPERATURE` | unset | Optional sampling temperature, sent only when set. Dropped automatically if the model rejects it. |
| `HUMANIZER_CONTACT` | none | Added to the User-Agent when downloading. Use a real email. |
| `GUTENBERG_MIRROR` | `https://www.gutenberg.org` | Base URL for Gutenberg downloads. |
| `HUMANIZER_API_TOKEN` | none | Bearer token for the API. |
| `HUMANIZER_ENABLE_BANK_WRITE` | `0` | Allow adding texts over HTTP. |
| `HUMANIZER_MAX_INPUT_CHARS` | `60000` | Largest input accepted. |
| `HUMANIZER_MAX_OUTPUT_TOKENS` | `16000` | Cap on the model's reply. |
| `HUMANIZER_DB`, `HUMANIZER_DATA` | `data/` | Where the bank and raw texts live. |

## Git and GitHub

```bash
git status
git add -A && git commit -m "Describe the change"
git remote add origin git@github.com:YOU/humanizer.git    # after creating an empty repo on GitHub
git push -u origin main
```

Committed: code, instructions, lexicon, manifest, tests, CI. Not committed (see `.gitignore`): `.env`, `data/` (the bank and downloaded texts), virtual environments.

`.github/workflows/ci.yml` runs the tests on Python 3.10 to 3.13 for every push and pull request. The tests use a small built-in corpus and a scripted stand-in for Claude, so they need no network and no API key.

A good way to improve the project over time: change `instructions/*.md` or `lexicon/ai_tells.json` on a branch, run `humanize rewrite` on a few of your own episodes, and merge only if the results read better.

## Layout

```
instructions/        core.md, modules/, profiles/       what Claude is told
lexicon/ai_tells.json                                   what the scanner flags
corpus/sources.json                                     which free texts to fetch
claude_project/INSTRUCTIONS.md                          generated, paste into a Claude Project
claude_skill/myhumanizer.template.md                    source of the /myhumanizer command
.claude/                                                the generated skill and shared permissions
src/humanizer/
  textstats.py   tokenizer, sentence splitter, style fingerprint
  tells.py       tell scanner and score
  bank.py        SQLite FTS5 bank, chunking, retrieval, genre scoring
  fetch.py       downloaders and text cleaner
  style.py       input vs exemplar comparison
  prompts.py     instruction assembly and message building
  book.py        splitting, joining and resuming long texts
  llm.py         Claude client
  pipeline.py    the humanize loop and checks
  skill.py       renders the /myhumanizer skill
  api.py, cli.py, web/
tests/
```

## Honest limits

- A rewrite is only as good as the model, the instructions and the exemplars. The bank improves with fantasy and script texts that match your genre, so add them.
- Exemplars from the 1800s and early 1900s have long sentences and old diction. The measurements are blended toward them only part of the way, and the instructions tell Claude to copy habits, not era.
- Retrieval is lexical. It finds passages that share words with your text, not passages that share meaning. That is by design, and it means unusual invented names do not match anything.
- The scanner has false positives on human writing that happens to use a flagged phrase. Use it as a pointer.
- The rewrite keeps your plot. It cannot fix a weak plot.
