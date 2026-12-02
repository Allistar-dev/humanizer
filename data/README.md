# data/

Local, not committed to git.

- `raw/<genre>/<slug>.txt` is a cleaned text. A `<slug>.json` next to it holds title, author, license and source.
- `bank.db` is the SQLite bank built from `raw/`.

Drop your own `.txt`, `.md` or `.fountain` files into `raw/<genre>/` (for example `raw/heroic_fantasy/` or `raw/script/`) and run `humanize ingest`. The folder name becomes the genre.

Only add texts you have the right to use.
