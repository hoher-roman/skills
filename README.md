# skills

AI agent skills for everyday work, invoked as slash commands.

Skills are grouped into categories under `skills/<category>/<skill>/SKILL.md`.

## Categories

### Analysis

Skills that inspect and report. They never modify data.

| Skill | What it does |
|---|---|
| `/analyze-local <path or description>` | Analyzes a file or directory on the local filesystem |
| `/analyze-web <URL or description>` | Gives a brief overview of a website and the company behind it |

### YouTube

Works with a local text archive of YouTube content: transcripts, descriptions and metadata. No video or audio is ever downloaded. The config is `~/.yt-skills/config.json`.

| Skill | What it does |
|---|---|
| `/yt <video, channel or playlist: link, ID or name>` | Downloads the transcript, description and metadata of videos not in the archive yet, summarizes them (overview, topics, main ideas with their reasoning) and shows each under the embedded video, every point linked to its time. Also opens a local viewer of the whole archive |

Needs Python 3 and, for downloads, Node.js or Deno on PATH. On first use the skill creates its own virtual environment in `.venv` from `requirements.txt`. The viewer needs only Python 3 and runs as a small local web server on `127.0.0.1`.

### News

| Skill | What it does |
|---|---|
| `/news ["zdroje" \| "pridaj zdroj <url>"]` | Downloads current news from configured sources and shows them on a local HTML page, each story in one or two Slovak sentences with its area, region and a link to the original, in columns of general news, IT (programming, AI, cloud, security) and conflicts (wars, terrorism, cyber attacks of states, defense) side by side, each with a summary of the day as the first tab, filters and a daily archive. Also adds, removes and checks sources |

The config is in `~/.news/config/`: `settings.toml` (time window, model, sections and areas) and one file per technology of getting news, `rss.toml` (RSS, Atom, JSON Feed), `sitemap.toml` (Google News sitemaps), `pages.toml` (all articles from a plain sitemap, with title, perex and time from the head of each article page) and `html.toml` (links on a plain page). A new technology is a module in `fetchers/` plus a config file of the same name. Subagents always write the summaries, join reports of the same event from different sources and languages into one story, and write the summary of the day. `news.cmd` only refreshes the overview without Claude: new stories show the perex of the source until the next `/news`. Only GET requests to the configured sources are made; needs only Python 3.11+.
