# muz

A command-line tool for keeping a music library tidy: find duplicates, fix
tags, split artists and genres, embed covers and lyrics, fetch missing metadata,
rename files into a clean folder structure, convert FLAC to MP3 and check that
every file decodes. Run it with no arguments and it opens a menu; every entry is
also a flag, so it works from a script or a cron job. Every change can be undone.

> **Linux only.** muz is written for Linux file systems and is not tested on
> Windows or macOS. It does not handle Windows path rules (reserved names,
> `\ : * ? " < > |`, case-insensitive names) and refuses to start elsewhere.

## Library layout

muz expects the usual layout:

```
/music/
├── <Album artist>/
│   └── <Album>/
│       ├── 01 - Title.flac
│       └── cover.jpg
```

The **ALBUMARTIST** tag decides which artist folder a track belongs to.
Tracks without it are reported and never guessed.

## What muz changes and what it does not

- **Handles MP3 and FLAC**, and nothing else. Other formats (M4A, Opus, Ogg,
  WAV...) are counted in the statistics under "Not handled (convert yourself)"
  so a stray file cannot hide, but muz never opens, tags or converts them.
- MP3 tags are saved as **ID3v2.4**: that is the only ID3 version that stores
  several artists or genres properly.
- **Dry run by default.** Without `--apply` muz only shows what it would do.
  With `--apply` you pick the changes and confirm them with `[Y/n]`.
- **Nothing is deleted.** Duplicates and converted originals are moved to
  `.muztrash/`.
- **Everything is undoable** with `--undo N`.

## Files muz keeps in the library

All service files start with a dot, so Navidrome ignores them
(`Scanner.IgnoreDotFolders` is on by default) and they never show up in a player.

| Path | What it is |
|---|---|
| `.muzrules.toml` | Rules for this library: artist exceptions and aliases, genre aliases, path template, conversion quality. Created with defaults on the first run; muz never rewrites it. |
| `.muzhistory/` | One folder per applied run, e.g. `003_2026-09-27_14-32_split-artists_412-changes/` with `changes.jsonl` (for undo) and `summary.txt` (readable). |
| `.muztrash/` | Files moved out by a run, under a folder with the same name as the run, keeping their original paths. Delete it when you are sure. |
| `.muzcache.db` | Scan cache. Files whose size and modification time did not change are not read again. Safe to delete. |

## Install

### Docker (recommended for servers)

Nothing but Docker is installed on the host. The image is based on
`python:3.14-slim` and includes ffmpeg and fpcalc. GitHub Actions
builds it for `linux/amd64` and `linux/arm64` and publishes it as
`ghcr.io/mimic890/muzscript`:

| Tag | Built from |
|---|---|
| `latest` | every push to `main` |
| `1.2.3`, `1.2` | a `v1.2.3` git tag |
| `sha-abc1234` | a specific commit |

**Run the published image** with `docker-compose.yml`. Only the compose file
and a `.env` are needed on the server:

```sh
mkdir ~/muz && cd ~/muz
curl -fsSLO https://raw.githubusercontent.com/mimic890/muzscript/main/docker-compose.yml
# point MUSIC_DIR at your library, set PUID/PGID if your user id is not 1000 (`id`)
printf 'MUSIC_DIR=/srv/music\nPUID=1000\nPGID=1000\n' > .env
docker compose pull
docker compose run --rm muz            # menu
docker compose run --rm muz --dupes    # any muz arguments
```

Set `MUZ_TAG=1.2.3` in `.env` to pin a version instead of `latest`. If the
package is private on GitHub, run `docker login ghcr.io` first (with a token
that has `read:packages`), or make the package public in its GitHub settings.

**Build the image yourself** with `docker-compose.build.yml`:

```sh
git clone https://github.com/mimic890/muzscript.git && cd muzscript
printf 'MUSIC_DIR=/srv/music\nPUID=1000\nPGID=1000\n' > .env
docker compose -f docker-compose.build.yml build
docker compose -f docker-compose.build.yml run --rm muz
```


The container runs as your user, so moved and converted files keep your
ownership. A shell alias makes it feel native:

```sh
alias muz='docker compose -f ~/muz/docker-compose.yml run --rm muz'
```

### pipx / pip

Needs Python 3.12+ (3.14 recommended), plus `ffmpeg` for `--convert` and
`fpcalc` (`libchromaprint-tools`) for `--dupes --acoustic`.

```sh
pipx install "git+https://github.com/mimic890/muzscript.git"
# or from PyPI once published:
pipx install muz
```

## Usage

```
muz [LIBRARY] [ACTION] [--apply] [--auto] [--yes]
```

`LIBRARY` defaults to `$MUZ_LIBRARY`, then `/music`, then the current folder.

Run without an action in a terminal and it opens a **menu**: a one-screen
summary of the library (tracks, albums, artists, size, what is missing) and a
numbered list of everything below. Pick a number, the action runs in dry-run
mode, you see what it would change and answer `[Y/n]`; then you are back at the
menu. `q` quits, `--no-menu` prints the statistics instead, and when there is no
terminal (cron, a pipe) muz prints the statistics by itself.

### Actions

| Action | What it does |
|---|---|
| `--stats` | Library statistics as plain output (also what a bare run prints when there is no terminal). |
| `--dupes` | Finds the same recording stored more than once: identical audio (FLAC audio MD5, MP3 frames without tags), same ISRC, or same main artist + title with the same length ("feat.", "Remastered" and similar are ignored). With `--apply` you choose which copy to keep; the best one is marked ★ (lossless, bit depth, sample rate, bitrate, then tag completeness). Add `--acoustic` to check candidates by sound with Chromaprint. |
| `--artists` | Splits `A feat. B, C` into the multi-valued `ARTISTS` tag (and `ALBUMARTIST` into `ALBUMARTISTS`). `ARTIST` keeps its display text. Exceptions such as `Simon & Garfunkel` are not split; aliases merge spellings of one artist. |
| `--genres` | Splits one `GENRE` value into several (`Rock, Pop`, `Rap/Hip Hop`, `Techno; House` - downloaders write all three) and merges spellings (`hip hop` → `Hip-Hop`, `Films`/`Games` → `Soundtrack`). |
| `--clean` | Removes junk values (downloader links in `DESCRIPTION` by default), `[ar:] [ti:] [by:]` header lines and repeated copies in embedded lyrics, extra spaces and repeated values, and rewrites MP3 tags stored as ID3v2.3 as ID3v2.4, since v2.3 cannot hold multi-valued `ARTISTS` or `GENRE`. |
| `--embed` | Embeds `cover.jpg` / `folder.jpg` / ... into tracks without a cover, and `Track.lrc` / `Track.txt` into tracks without lyrics. |
| `--fetch KINDS` | Fills missing data from the internet: `tags`, `lyrics`, `covers`, `genres` or `all` (comma-separated). Only empty fields are filled. `genres` is strict on purpose: a genre is written only when the track was identified by fingerprint or when title, artist and length all agree, so a remix or a live version cannot plant a wrong genre. `--fetch-report PATH` writes a markdown list of what was filled and what was left alone, with the reason. MusicBrainz answers tags and covers, the built-in LRCLIB + Deezer client answers everything it can, including lyrics. |
| `--rename` | Moves and renames files to match `paths.template`. Lyrics files travel with their track; when a whole album folder moves, its cover and other files move too, and empty folders are removed. |
| `--convert mp3` | Turns FLAC into MP3, since that is the only direction that makes sense (MP3 -> FLAC would only make the file bigger). Tags - multi-valued ones included, several lyric values joined - the cover and the lyrics are copied; the original goes to `.muztrash/`, so `--undo` brings it back. |
| `--report artists` | All artists with track counts, plus names that look like the same artist (case, punctuation, Cyrillic vs. Latin). |
| `--report genres` | All genres with track counts. |
| `--report missing` | Tracks missing album artist, album, title, track number, cover, lyrics, genre or date. |
| `--only PATH` | Works only on files whose path contains PATH; repeat it to add more. Every action and report respects it, which is how a pilot on one artist or one album is run without touching the rest of the library. |
| `--verify` | Decodes the whole audio stream of every file and reports what is broken: not audio at all, decode errors, a length shorter than the header promises (a download cut in the middle) and, for FLAC, audio whose MD5 does not match the checksum stored when the file was encoded. Read-only, and slow by design - it reads every byte. Exits with 1 when something is broken. |
| `--search TEXT` | Tracks whose artist, album artist, album, title or path contains TEXT. |
| `--history` | Previous runs with their numbers. |
| `--undo N` | Reverts run N (tags, covers, moves, trash, conversions). The undo is itself a run and can be undone. |

### Options

| Option | Meaning |
|---|---|
| `--apply` | Choose and write changes. Asks `[Y/n]` before writing. |
| `--auto` | With `--apply`: accept every suggestion instead of asking one by one (for `--dupes`: keep the ★ copy). |
| `-y`, `--yes` | Answer yes to the final `[Y/n]` (for scripts and cron). |
| `--acoustic` | With `--dupes`: verify matches by sound. |
| `--no-cache` | Read every file again instead of using `.muzcache.db`. |

### Choosing changes

With `--apply`, identical problems are asked once: 40 tracks with
`ARTIST = "A feat. B"` are one question.

```
y  accept     e  edit (type values separated by |)     s  skip
a  accept this and all remaining                       q  stop (keeps choices so far)
```

For duplicates: `Enter` keeps ★, `1` or `1,3` keeps those copies, `s` skips,
`a` keeps ★ in all remaining groups, `q` stops.

### Examples

```sh
muz /music                                  # menu
muz /music --dupes                          # list duplicates
muz /music --dupes --acoustic --apply       # choose which copies to keep
muz /music --clean --apply --auto --yes     # clean everything, no questions
muz /music --artists --apply                # split artists, one question per problem
muz /music --fetch lyrics,covers --apply
muz /music --rename                         # preview the new folder structure
muz /music --convert mp3 --apply
muz /music --history
muz /music --undo 3
```

## `.muzrules.toml`

Created on the first run. The most useful parts:

```toml
[artists]
separators = [", ", "; ", " / ", " & ", " feat. ", " feat ", " ft. ", " ft ", " featuring ", " x ", " vs. "]
exceptions = ["Simon & Garfunkel", "Earth, Wind & Fire", "Tyler, The Creator"]

[artists.aliases]
"Eldzhey" = ["Allj", "Элджей"]

[genres.aliases]
"Hip-Hop" = ["hip hop", "hiphop"]

[clean]
junk = ["SpotiFLAC", "github.com/"]
junk_fields = ["DESCRIPTION", "COMMENT", "URL"]

[paths]
# Fields: {albumartist} {album} {title} {artist} {year} {genre}
#         {track} {disc} {disctotal} {tracktotal}
#         {tracknum} = "07", or "2-07" on multi-disc albums
template = "{albumartist}/{album}/{tracknum} - {title}"

[convert]
mp3_quality = "V0"      # or "320"
flac_compression = 8

[fetch]
provider = "auto"       # "musicbrainz" or "builtin"
acoustid_key = ""       # or $MUZ_ACOUSTID_KEY
```

In file and folder names `/` inside a tag becomes `_`, a leading dot is removed
(it would hide the entry from Navidrome) and every name is kept within the
255-byte Linux limit.

## MusicBrainz and AcoustID

`--fetch tags` and `--fetch covers` ask MusicBrainz first, because it knows far
more about small, regional and non-Spotify releases than Deezer does. Everything
it cannot place - and every lyric, since MusicBrainz has none - comes from the
built-in LRCLIB + Deezer client, so one run uses both.

AcoustID makes the match exact instead of a guess: the file is fingerprinted
with `fpcalc` and the fingerprint is looked up, which returns a MusicBrainz
recording id directly. It needs a free key
(<https://acoustid.org/new-application>):

```sh
export MUZ_ACOUSTID_KEY=xxxxxxxx      # ACOUSTID_API_KEY works too, as does acoustid_key in .muzrules.toml
```

Without the key (or without `fpcalc`) muz falls back to MusicBrainz search by
title and artist, which is the same kind of guess Deezer makes but with a bigger
catalogue.

MusicBrainz allows one request per second per IP address. muz keeps to that
limit, so `--fetch` over a large library is slow on purpose: roughly 1.5 s per
track, an hour for 2 500. Run it once, not after every download.

What this source still cannot do:

- It never rewrites `TITLE`, `ARTIST`, `ALBUM` or `TRACKNUMBER` - those are the
  search input. Wrong names stay wrong.
- It fills only empty fields, never replaces an existing value.
- `BPM` comes from Deezer only; underground tracks often have none.
- Genre from MusicBrainz is whatever the release's tags say (`electronic`,
  `russian pop`), not a curated list.

## Development

```sh
python3.14 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest          # needs ffmpeg and fpcalc; tests generate their own audio files
```

CI (`.github/workflows/docker.yml`) runs `ruff` and `pytest`, then builds the
image. Pull requests only build it; pushes to `main` and `v*` tags publish it.

## License

MIT