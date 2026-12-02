# corpus/

`sources.json` lists the free texts the bank can be built from.

| Section | What it is | How it is fetched |
| --- | --- | --- |
| `starter` | Eighteen Project Gutenberg texts (13 are used) in one zip that the NLTK project hosts on GitHub. | One request: `humanize fetch --source starter` |
| `gutenberg` | Heroic fantasy, epic, adventure, fairy tale and drama from Project Gutenberg. | One book at a time with a delay: `humanize fetch --source gutenberg` |
| `script` | Nothing bundled. | Put scripts you may use in `data/raw/script/`. |

## Licensing

Everything listed is in the public domain in the United States. Project Gutenberg states that it gives no assurance about status outside the US, so check your own country's rules if that matters to you.

Standard Ebooks (standardebooks.org) offers cleanly edited versions of many of the same books under a public domain dedication, and is a good source for hand-downloaded files. It asks that automated tools not scrape its pages, so download from the site by hand or through its bulk downloads.

## Adding a book to the list

Add an object to `gutenberg.books`:

```json
{"id": 12345, "title": "Book Title", "author": "Author", "genre": "heroic_fantasy", "kind": "prose", "expect": "Book Title"}
```

`expect` is a piece of the title that must appear in the file's `Title:` line. If it does not, the downloader skips the book. Set `kind` to `play` for plays (short speeches are kept) or `prose` for everything else.

## Screenplays

Public domain screenplays are rare. Plays stand in for dialogue. If you want screenplay exemplars, use scripts that you have the right to study and keep them local in `data/raw/script/`. Check each source's terms. The bank never uploads files anywhere, but short passages from retrieved exemplars are included in the prompt that goes to the Claude API during a rewrite.
