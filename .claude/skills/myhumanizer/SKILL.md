---
name: myhumanizer
description: Rewrite AI-sounding stories, heroic fantasy and screenplays so they read as human written, using the humanizer project's instructions and lexical bank. Runs only when the user types /myhumanizer.
argument-hint: "<file> [light|medium|heavy] [plain|lyrical] [mode] [api] | book <file> [<output file>] [first N] [api] | setup | status | serve"
disable-model-invocation: true
---

# /myhumanizer

Arguments the user typed: $ARGUMENTS

You are operating the humanizer project: a Python backend with a bank of public domain, human-written texts and a set of instructions for turning machine-sounding prose into prose a person might have written. By default you are the rewriter. The backend finds exemplar passages, measures style, and checks your draft. No API key is needed for that.

## Where things are

This skill lives inside the humanizer repository. Run commands from the repository root. The command is `humanize`. It needs the project's virtual environment. If `humanize` is not found, try `.venv/bin/humanize`, then `.venv/Scripts/humanize.exe`. If neither exists, tell the user to run `python -m venv .venv`, activate it, and run `pip install -e ".[dev]"` in the repository.

Every command below starts with that command. Every path you pass must be absolute or relative to the folder you are running from, so resolve the user's file path before running anything.

## Read the arguments

1. Nothing typed: print this usage in five short lines and stop.
   `/myhumanizer <file> [light|medium|heavy] [plain|lyrical] [mode] [api]`, then `book <file> [<output file>]`, `setup`, `status`, `serve`.
2. `status`: run `humanize stats` and `git status --short`. Report both briefly.
3. `setup`: run `humanize setup` (downloads the starter texts from GitHub and builds the bank), then `humanize stats`. Do not run `humanize fetch --source gutenberg` unless the user asks, because it is slow by design.
4. `serve`: run `humanize serve` in the background and tell the user to open http://127.0.0.1:8000.
5. `book`: a long text such as a whole book or a long episode series. The next word is the file. An optional word after it that ends in `.txt`, `.md` or `.fountain` is the output file. Without one, the output goes next to the input as `<name>.humanized<extension>`. Options work as below, plus `first N` to rewrite only the first N parts as a trial. Follow "Books" further down instead of "Rewrite steps".
6. Anything else: the first word is the file to rewrite. The remaining words are options.
   - Strength: `light`, `medium` (default) or `heavy`.
   - Profile: `plain` (default here) or `lyrical`. `plain` means pure storytelling with little figurative language, redundancy and narrator filler cut, sensory and inner detail kept.
   - Mode: `heroic_fantasy`, `storytelling`, `screenplay` or `general`. If none is given the backend detects it.
   - `api`: use the backend's own API call instead of you (see the last section).
   - `rename`: pass `--rename-stock-names` so common AI default names may be replaced.

## Rewrite steps

If the file is over about 8,000 words, use "Books" below instead of these steps.

1. Run `humanize stats`. If the bank is empty or missing, run `humanize setup` first.
2. Run `humanize rewrite "<file>" --dry-run --prompt-dir ./work/prompt --strength <S> --profile <P> --mode <M>`. Leave out `--mode` when none was given. It prints the detected mode, the tell score and the number of exemplars, and writes two files.
3. Read `./work/prompt/system.md` completely and follow it as your instructions for this rewrite. Then read `./work/prompt/message.md`: it holds the exemplar passages, the tell report, the style measurements and the text to rewrite.
4. Write the full rewrite to `./work/<name>.humanized.txt` with the Write tool, where `<name>` is the input file name without its extension. Write the whole text, never excerpts, and nothing but the story text. Never use em dashes or en dashes.
5. Run `humanize check "<file>" ./work/<name>.humanized.txt --strength <S> --profile <P> --mode <M>` with the same options as step 2. Fix every FAIL line by editing the draft, then run the check again. Stop after three rounds. WARN lines are advice.
6. Answer in the chat with the complete rewritten text. Then one line: tell score before and after, which checks passed, and the path of the scratch file. Do not describe your edits unless asked. Do not paste the exemplars.

## Books

Use this for any file over about 8,000 words, and whenever the user typed `book`. One rewrite call cannot hold a whole book, so the text is cut into parts of about 2,200 words at chapter headings, scene breaks and paragraph ends. Chapter headings are kept out of the text you rewrite and come back unchanged.

1. Run `humanize split "<file>" --dir ./work/<name>-parts --mode <M>`. Leave out `--mode` when none was given. It prints the number of parts, the word count and the detected mode. Use that mode for every part. Tell the user the part count in one line. If the book has more than 10 parts, add that this uses a lot of their Claude usage and that `book` with `api` is the cheaper route when an API key is set up. Then continue.
2. Do the parts in order. A part under 40 words (a title line, say) needs no rewrite: skip it, and `join` keeps it as it is. Also skip any part whose file `./work/<name>-parts/out/<NNN>.txt` already exists, so a stopped run resumes where it ended. For each remaining part:
   - Run `humanize rewrite ./work/<name>-parts/chunks/<NNN>.txt --dry-run --prompt-dir ./work/<name>-parts/prompt --strength <S> --profile <P> --mode <detected>`.
   - Read `system.md` for the first part and again after any context compaction. It is the same for every part. Always read `message.md`, which holds that part's exemplars, tell report and measurements.
   - Write the full rewrite of that part to `./work/<name>-parts/out/<NNN>.txt`. After the first part, keep voice, tense, point of view and every name consistent with the part you just wrote.
   - Run `humanize check` on the part and its rewrite with the same options. Fix every FAIL, with at most two more rounds.
   - After every fifth part, say one short line such as `part 10 of 17 done`.
3. When every part is done, run `humanize join ./work/<name>-parts "<output file>"`.
4. Finish with the output file path, the number of parts, and the numbers of any parts where a check still failed. Do not paste the book into the chat. Offer to show any part.

With `api` and an `ANTHROPIC_API_KEY` in `.env`, run `humanize book "<file>" "<output file>" --profile <P> --strength <S> --mode <M>` instead, in the background, and check its output every minute or two. It rewrites every part, keeps the end of the previous part as context, saves each part as it finishes, and flags parts that still failed a check. If it stops, run the same command again and it resumes. Add `--first 2` for a cheap trial, and `--dry-run` to see the size first.

## Rules

- Keep the plot, the order of events, every name and every fact. Change how it is written, not what happens.
- Names stay exactly as written, in every place the input uses them. That includes places, schools, orders, groups, ranks and titles. Never cut a name to tighten a sentence and never replace one with a description ("the academy" for "the Luminary Order's academy"). `check` lists any name that went missing, with the input sentence it came from. Put each one back.
- Take habits from the exemplars (rhythm, concrete detail, plain verbs), never their words. Do not copy seven or more words in a row from an exemplar.
- Do not edit `instructions/`, `lexicon/` or `corpus/` unless the user asks.
- Do not print or open `.env`. It holds the API key.
- Do not commit or push unless the user asks. If they ask you to save the work with git: `git status`, `git add` the named files, `git commit -m "<message>"`. Never force push.
- If a command is not found or the bank will not build, say what failed in one or two lines and stop. Do not guess.

## The api option

Only when the user typed `api`: run `humanize rewrite "<file>" --out ./work/<name>.humanized.txt --strength <S> --profile <P>`. This needs `ANTHROPIC_API_KEY` in the project's `.env` file and spends API credit. If the key is missing the command prints the prompt instead of rewriting, so tell the user and fall back to the normal steps. Show the resulting text in the chat and report the scores the command printed.
