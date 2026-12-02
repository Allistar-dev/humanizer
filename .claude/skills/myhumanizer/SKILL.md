---
name: myhumanizer
description: Rewrite AI-sounding stories, heroic fantasy and screenplays so they read as human written, using the humanizer project's instructions and lexical bank. Runs only when the user types /myhumanizer.
argument-hint: "<file> [light|medium|heavy] [plain|lyrical] [heroic_fantasy|storytelling|screenplay|general] [api] | setup | status | serve"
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
   `/myhumanizer <file> [light|medium|heavy] [plain|lyrical] [mode] [api]`, then `setup`, `status`, `serve`.
2. `status`: run `humanize stats` and `git status --short`. Report both briefly.
3. `setup`: run `humanize setup` (downloads the starter texts from GitHub and builds the bank), then `humanize stats`. Do not run `humanize fetch --source gutenberg` unless the user asks, because it is slow by design.
4. `serve`: run `humanize serve` in the background and tell the user to open http://127.0.0.1:8000.
5. Anything else: the first word is the file to rewrite. The remaining words are options.
   - Strength: `light`, `medium` (default) or `heavy`.
   - Profile: `plain` (default here) or `lyrical`. `plain` means pure storytelling with little figurative language, redundancy and narrator filler cut, sensory and inner detail kept.
   - Mode: `heroic_fantasy`, `storytelling`, `screenplay` or `general`. If none is given the backend detects it.
   - `api`: use the backend's own API call instead of you (see the last section).
   - `rename`: pass `--rename-stock-names` so common AI default names may be replaced.

## Rewrite steps

1. Run `humanize stats`. If the bank is empty or missing, run `humanize setup` first.
2. Run `humanize rewrite "<file>" --dry-run --prompt-dir ./work/prompt --strength <S> --profile <P> --mode <M>`. Leave out `--mode` when none was given. It prints the detected mode, the tell score and the number of exemplars, and writes two files.
3. Read `./work/prompt/system.md` completely and follow it as your instructions for this rewrite. Then read `./work/prompt/message.md`: it holds the exemplar passages, the tell report, the style measurements and the text to rewrite.
4. Write the full rewrite to `./work/<name>.humanized.txt` with the Write tool, where `<name>` is the input file name without its extension. Write the whole text, never excerpts, and nothing but the story text. Never use em dashes or en dashes.
5. Run `humanize check "<file>" ./work/<name>.humanized.txt --strength <S> --profile <P> --mode <M>` with the same options as step 2. Fix every FAIL line by editing the draft, then run the check again. Stop after three rounds. WARN lines are advice.
6. Answer in the chat with the complete rewritten text. Then one line: tell score before and after, which checks passed, and the path of the scratch file. Do not describe your edits unless asked. Do not paste the exemplars.

## Rules

- Keep the plot, the order of events, every name and every fact. Change how it is written, not what happens.
- Take habits from the exemplars (rhythm, concrete detail, plain verbs), never their words. Do not copy seven or more words in a row from an exemplar.
- Do not edit `instructions/`, `lexicon/` or `corpus/` unless the user asks.
- Do not print or open `.env`. It holds the API key.
- Do not commit or push unless the user asks. If they ask you to save the work with git: `git status`, `git add` the named files, `git commit -m "<message>"`. Never force push.
- If a command is not found or the bank will not build, say what failed in one or two lines and stop. Do not guess.

## The api option

Only when the user typed `api`: run `humanize rewrite "<file>" --out ./work/<name>.humanized.txt --strength <S> --profile <P>`. This needs `ANTHROPIC_API_KEY` in the project's `.env` file and spends API credit. If the key is missing the command prints the prompt instead of rewriting, so tell the user and fall back to the normal steps. Show the resulting text in the chat and report the scores the command printed.
