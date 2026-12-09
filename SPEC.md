# Tinker: Specification

Tinker builds what a request asks for with a local model run by Ollama. It plans the work as a small spec,
writes one unit test for each spec point, writes just enough code to pass them, and checks the result the way
a person uses it. It learns from every run. This document says what Tinker is and does. The tests in `tests/`
enforce it.

## How to read this

- Each numbered point (**SET-1**, **WEB-3** ...) states one behaviour. At least one test enforces it, marked
  `@pytest.mark.spec("SET-1")`. `tests/test_spec_coverage.py` checks that every point here has a test, that
  every test names a point that exists, and that each section numbers its points from 1, in order, with no gaps.
- A point that refers to another names it in bold (**JOB-8**). A rule is stated once, where it belongs; other
  points refer to it.
- The sections after [The cycle](#the-cycle) follow the modules in the order of the
  [Architecture](#architecture) table. Each heading names its module and the prefix of its points.
- Run the tests from the repository root: `python -m pytest` (after `pip install -r requirements.txt`).

## The idea

1. Build only what the request clearly asks for. Anything else waits for `tinker add` or `tinker fix`. Nothing
   is made or changed beyond what the spec of the project needs: every file serves a spec point.
2. The plan is a spec of points. Each point has exactly one unit test, written before any code.
3. The code is just enough to pass those tests.
4. The project is done when every spec point's test passes, set up afresh, the way a person runs it.
5. In the conversation, the person confirms a plan before anything is built. A run started from the command
   line builds autonomously, unless it is asked to wait (`--confirm`).
6. Tinker keeps what it knows in its own database, and each project's state in the project's own database.
   People read them through Tinker's commands. They never edit them by hand.

## Principles

- **Tinker's home is Tinker's alone.** Its settings change only through its commands. Its memory (what it
  measured, learned and was taught) changes only through its own steps: calibration, learning, a command the
  person gives, and the lessons step at the end of a cycle. A project's files never change Tinker's home.
- **A project's state is the project's alone.** Tinker keeps it in the project's `.tinker` folder. The home
  keeps none of it: of a project, it keeps a pointer (its run ID, its folder and its task) and one line about
  each run (its task, language, status and dates), so what a run taught can be traced after its folder is
  gone; its jobs and exercises keep only their own state.
- **Nothing of Tinker's is put among a project's own files**, except `SPEC.md`, which is the plan, written for
  people.
- **A project is named only explicitly**, as `@ID` (its full run ID) or `@folder` (its folder's name,
  exactly). Tinker never guesses a project from the words of a request.
- **Knowledge must be proven.** What Tinker learns starts as a candidate. A cycle that succeeds while using it
  proves it. What it is taught is checked first, and kept proven only when the checks hold
  ([teaching](#teaching-tch)). A failure in the step it was meant to help retires it, even when it was proven
  before: it is kept apart, with why, for people to see, and never shown to a model again. Each item keeps its
  history: the run that taught it, and the runs it helped or failed.
- **A lesson is general.** It may hold for one language or for any language. It never names a project, its
  files, its names or its data.
- **Every part reports through one tracker.** A run publishes what it is doing as structured state. The
  terminal and the chats show that state. They never read meaning back out of printed text.
- **The person comes first.** Every long command is a job, in one queue. Whatever the person asks for goes to
  its front and runs at once; the job it pushed back goes on by itself when its turn comes ([jobs](#jobs-job)).
- **Tinker uses the web as a person does.** It asks a few open search engines, in parallel within a fixed
  limit, and reads only the pages its searches found, as curl would on the person's behalf. It never crawls:
  no site maps, no links followed. A good search is how it finds what it needs, so no search engine has reason
  to turn it away: the model picks the engines, queries and result counts that suit each need.

## Architecture

`tinker.py` only checks that Python is new enough, in syntax an older Python can still read, then starts
`tinkerkit/cli.py`. The `tinkerkit` modules each have one responsibility, some grouped in packages and named
with a dot, and each imports only the modules listed above it:

| Module | Responsibility |
|---|---|
| `messages` | everything Tinker tells the person, in one voice (`say`, `Messages`, `Message`, and `Voice`, `TerminalVoice` for subsystems): each message's kind gives its icon, sections nest it, followers (a tracker) get it as data, and details go to the log only |
| `text` | plain text helpers every module shares |
| `store` | one SQLite database of documents and logs (`Store`, `Log`) |
| `settings` | the numbers and fixed names more than one part shares (a module's own stay with it); the Tinker home (`Home`) and its database, the settings table (`SETTINGS`, `Config`), numbered lists (`Numbered`), the one way to delete (`confirm_deletion`), a file shown as a page and whether it changed (`Page`) |
| `formats` | what a kept file holds, read by its bytes: one subclass of `Format` per kind (`Epub`, `Docx`, `Markdown`, `PlainText`, `Pdf`, `Image`, `Audio`, `Unsupported`), each giving its title and chapters (`Book`) |
| `memory.memories` | what the person and Tinker did together, with no model: each request's episode (`Scratchpad`), the memories a dream keeps of them and their recall, ranked by the `Retriever` its caller gives (`Memories`), who the person is and who Tinker is for them (`Traits`), and the questions that wait for the person (`Questions`) |
| `system` | what this computer tells at once by fixed read-only commands, with no model (`SystemCheck`, `SYSTEM_CHECKS`) |
| `commands` | the one table of Tinker's commands with each one's kind (`kind_of`, `deletes`), the command a chat message names (`command_of`, `command_words`), and project references (`@ID`, `@folder`) |
| `jobs` | every long command as a job, listed, stopped and resumed (`Jobs`), its journal of requests and answers (`Journal`, `journaled`), and its log of model calls (`calls_log`) |
| `instructions` | what the person asks Tinker to run on this computer: each instruction and its thread, kept in the home (`Instructions`), and each confirmed command line run detached, watched, paused, stopped and undone from its backups (`Run`) |
| `chat.ledger` | what is said in the chats, so a chat is only a view of it: each message with when it goes, each thing shown, numbered, for `history` (`Ledger`) |
| `prompts` | prompt parts (`Part`), replies (`Reply`), every system prompt (`Prompts`) |
| `workspace` | the project's files and the commands run in it (`Workspace`, `Toolchain`, `TestRef`, `Output`, `FileView`, `TaughtCommands`) |
| `model.quality` | calibration's quality tasks and how a reply is scored against them (`tasks`, `tiers`, `solves`) |
| `model.models` | the local model: Ollama's API, one request with its budgets and retries (`Model`), measuring a model (`Calibrator`), measured models (`Models`) |
| `model.thinking` | each request's one thinking level (`RequestReview`, `RequestWords`) |
| `build.project` | the plan and its record (`Project`, `Cycle`, `SpecDocument`, `Runs`, `RunChecks`, `Brief`, `Outcome`), the run's `Tracker` and its `ending`, a command's tracked job (`TrackedWork`), and the step pipeline (`Steps`) with what moves a tracker through it (`Tracked`) |
| `web.fetcher` | the web plugin's page fetcher, used by `web.internet` alone: pages read straight from their sites, in parallel, with the standard library only (`Fetcher`, `Fetched`) |
| `web.search` | the search engines the web plugin asks, used by `web.internet` alone: open engines with no key, with the standard library only (`SearchEngine`, `Mwmbl`, `MediaWiki`, `Wikipedia`, `Wikibooks`) |
| `web.passages` | every page read as text: an HTML page's main content as blocks, and fetched pages as passages under headings, repeats dropped (`Cleaner`, `MainBlocks`, `Page`, `Passage`) |
| `web.internet` | the web plugin, the only part that reaches web content: search and fetch, and every failure of either (`Internet`, `WebPage`, `RequestLog`), and a page as text (`PageText`, a view over `web.passages`) |
| `ranking` | ranking texts by words and meaning (`Retriever`) and the cached embeddings (`Embeddings`) |
| `skills` | a command of the person's learned as a skill, run from a chat and its result handed back (`Skill`, `Skills`, `SkillLearner`, `SkillRun`) |
| `chat.markup` | what a message is and how it is written for each place it shows (`Message`, `Markup`, `md`, `styled`) |
| `chat.console` | the terminal as a chat: the channel contract every chat follows (`Channel`, `ChannelError`), the console channel and its prompt and screen (`ConsoleChannel`, `PromptDrawer`, `ConsoleScreen`) |
| `chat.shell` | an instruction's command lines: proposed from its thread, checked before they are shown, backed up and run (`Shell`, `Checked`) |
| `chat.reports` | a job followed in the chats it was asked from: its message, progress and ending (`Reporter`, `Progress`, `Attached`) |
| `desk` | the terminal and the chats as one conversation (`Desk`, `Talk`), the plan that waits for the person (`WaitingPlan`), and one command said once (`one_shot`) |
| `chat.channels` | the chat plugin: Telegram, and `tinker channel` |
| `knowledge.principles` | the principle record and its one home store (`Principle`, `Principles`) and the deltas' inducer (`Inducer`) |
| `knowledge.library` | lessons and proven knowledge (`Knowledge`), research (`Researcher`), and what learning shares (`Learner`, `Library`) |
| `knowledge.slots` | what learning a language or a tool must find out, as data (`Slot`, `PROFILES`), and each slot's passages (`Selector`) |
| `knowledge.curriculum` | learning a language or a tool by its slots (`SlotLearner`, `DocCache`, `LearnStopped`) |
| `knowledge.graph` | what Tinker knows as one graph of items and links (`Graph`), the page that shows it (`GraphPage`), and browsing it in pages (`MemoryBrowser`) |
| `memory.reflection` | thinking about who the person is and who Tinker is for them, from what the dreams kept, into candidate traits and questions that wait (`Reflection`) |
| `memory.dream` | the dream: turning fresh episodes into memories while the queue is idle, revising and fading them, reflecting on them, and the live page that shows it (`Dream`, `DreamPage`), and the memory and dream commands (`Mind`) |
| `memory.interview` | the dialogue: opening the questions that wait, talking each through with the person and turning what they say into trait changes (`Interview`) |
| `shelf` | what the person gives to read: kept on the shelf (`Readings`), asked about inside a chat, and learned from chapter by chapter on request (`Reader`), and the read command (`Shelf`) |
| `sandbox` | running a check with no network and writes only in its own folder, one backend per platform (`Sandbox`, `MacSandbox`, `LinuxSandbox`, `NoSandbox`) |
| `knowledge.checks` | running a check of what is taught: SQL in a confined database, a command in the sandbox (`Check`, `SqlCheck`, `CommandCheck`) |
| `knowledge.tutor` | asking what Tinker keeps (`Asker`), checked by running when it can, and teaching it, checked before anything changes (`Teacher`, `Memory`, `Verdict`) |
| `practice` | practising a language on its own, giving way to the person (`Exercise`, `Exercises`), and the exercise command (`Practice`) |
| `build.session` | what every phase works through (`Session`), and the phase contract (`Worker`, `Phase`) |
| `build.plan` | recall, the spec, the contracts where files meet, and their review |
| `build.code` | setup, the tests, the code, and fixing until every test passes |
| `build.finish` | tidy, the README, the final review and the lessons |
| `build.cycle` | the cycle of phases: which phase class does each phase, and running them in order (`CycleRunner`, `PHASE_CLASSES`) |
| `tinker` | the subsystems behind the command words (`Tinker`) |
| `logger` | the trace of what Tinker does, wrapped around chosen methods from outside, so no other module knows it (`install`, `uninstall`, `WATCHED`, `TraceLog`) |
| `cli` | the main system: the command line (`Cli`, `Commands`, `Doctor`), one run (`ProjectRun`, `ProjectFolder`) |

- **ARCH-1** Each `tinkerkit` module imports only the modules listed above it in the table. The one exception
  is `desk`, which imports the `chat.channels` plugin lazily, inside a function.
- **ARCH-2** The channels plugin is optional. Without `tinkerkit/chat/channels.py`, the conversation has no chat
  channels, and everything else works.
- **ARCH-3** Every model call goes through `Ollama`, and who may call `Ollama.chat` is **MOD-23**. Every web
  search, page and download goes through `Internet.search_all` or `Internet.fetch`; only `web.internet` uses
  `web.fetcher` and `web.search`. The model's server and the chat channels are not web content and keep their own
  connections. Every project command goes through `Workspace.run` or `Workspace.start`.
- **ARCH-4** Only `settings.Home` knows where the home is. No other module names a path inside it.
- **ARCH-5** No module and no test has a comment or a docstring: names, types, tests and this spec say what the
  code does. The `#!` line of `tinker.py` and `# noqa` pragmas are the only comments.
- **ARCH-6** `tinker.py` refuses every Python below 3.15, on any platform, before it imports `tinkerkit`:
  `Tinker needs Python 3.15 or newer; this is VERSION. On a Mac: brew install python`.

## State

The Tinker home (**SET-1**) holds:

| File or folder | What |
|---|---|
| `tinker.db` | the home database (mode 600), below |
| `channel-NAME.lock` | the lock of each chat channel a Tinker listens to |
| `web-requests.log` | every web search and fetch Tinker made, one JSON line each (**WEB-6**) |
| `tinker.log` | what Tinker does, one plain-text sentence per watched step or fact, always (**LOG-1**); rotated as `tinker-STAMP.log.zip` |
| `knowledge.html` | the page `tinker knowledge graph` writes |
| `memory.html` | the page of episodes and memories `memory graph` sends in a conversation (**DRM-9**) |
| `reading/` | each kept file, as `FINGERPRINT.EXT` (**RDG-6**) |
| `skills/` | a folder of its own for each skill run, its trial included (**SKL-4**) |
| `instruction/` | `N/R/` for run R of instruction #N: its `run.sh`, `output.log`, `state`, `ended`, `folder`, `stopped` and backups (**INS-4**) |
| `jobs/` | `N/` for job #N's run: its `run.sh`, `output.log`, `state` and `ended` (**JOB-9**), until the job is archived |

The home database holds these collections and logs. `tinker clear PART` deletes a part (**SET-9**), named in
the last column:

| Collection or log | What | Part |
|---|---|---|
| `config` | the settings that differ from `DEFAULT_CONFIG` | |
| `models` | what calibration measured for each model | `models` |
| `languages` | per language: the toolchain that worked, toolchain fixes, lessons, proven facts | `languages` |
| `memory` | lessons for any language | `languages` |
| `learned` | what was learned from the web about each topic, with sources, and what each reading teaches | `learned` |
| `embeddings` | the embedding of each learned text, per embedding model | `learned` |
| `sources` | the cleaned documentation pages a learn read for each topic, per version (`slug@version`) | `docs` |
| `search plans` | the searches planned for each need (**KNW-24**) | `searches` |
| `readings`, `reading numbers` | the shelf: each kept file's kind, file, source, size, fingerprint, its chapters (text, an image's description, a transcript) with each one's state, its survey, whether it was learned; the last number given, kept by a clear | `read` |
| `commands` | the person's own commands (aliases, programs) | `commands` |
| `skills` | each skill: its command, template, slots, purpose, output, peak memory, state and uses (**SKL-1**) | |
| `projects` | a pointer to each project: its run ID, folder and task | `runs` |
| `runs` | one line about each run: its task, language, status and dates (the last `RUNS_KEPT`) | `runs` |
| `channels`, `channel_secrets` | the chat channels and their tokens | |
| `listening` | the conversation's live state: its status messages | |
| `exercise` | per language: its exercise's practice projects, what each measured, and the focus of the next | `exercise` |
| `activity` | the person's requests being answered (`answering`), and the ids of the exercise's one message (`exercise message`) | |
| `chat views` | each message in a chat (Tinker's and the person's): when it goes, and the thing it shows | |
| `chat history`, `chat history numbers` | each thing shown in a chat, as it was shown last, with what the person asked for it; the last number given, kept by a clear | `history` |
| `jobs`, `job numbers` | every job: its number, command, title, arguments, state, process, dates and tracker; the last number given, kept by a clear | `jobs` |
| log `calls #N` | the model calls and details of job #N (a run's go to its project's `events`), until the job is archived (**JOB-12**) | `jobs` |
| log `journal #N` | job #N's requests (model calls, web searches, page fetches) with their answers, until it finishes | `jobs` |
| `job queue`, `job runner` | the job numbers in the queue, head first (**JOB-8**); the live Tinker that starts its head (**JOB-9**) | `jobs` |
| `instructions`, `instruction numbers` | every instruction: its number, title, request, thread, working folder and runs (**INS-1**); the last number given | |
| `episodes` | what each chat request, command line and build did (**REM-1**) | `memory` |
| `memories` | what the dream kept of the episodes (**REM-3**) | `memory` |
| `traits` | who the person is and who Tinker is for them (**REM-5**) | `memory` |
| `routes` | which message pattern means which command line, as learned from the person (**RTE-1**) | `memory` |
| `questions` | the questions that wait for the person, each with the thought behind it and Tinker's guess at the answer, and those answered or skipped (**REM-15**) | `memory` |
| `dream` | the dream's last state (`state`), with the reflection's last thoughts (**DRM-11**), and the notes Tinker keeps about itself (`notes`, **REF-6**) | `memory` |
| log `dream events` | every change a dream made (**DRM-7**) | `memory` |

Jobs, readings, instructions and the chat history are numbered lists (`Numbered`, **SET-11**). `#N` names an entry. A list
shows them newest first, a page at a time, and a page that has more after it names the command for the next.
On a channel with buttons (Telegram) that page also gets a "Next page ›" button whose tap sends that command. In
the terminal, the page's last line is a dim `↵ next page`, and an empty line sent right after it sends that
command; an empty line at any other time does nothing.
Clearing archives jobs (**JOB-11**), and deletes readings (**RDG-15**) and the history (**SET-9**).

Each project keeps its own state in `<project>/.tinker/project.db`:

| Collection or log | What |
|---|---|
| `run` | the run's record (task, status, features, times) |
| `spec` | the plan: criteria, cycles, files, toolchain, what was learned and used |
| `texts` | the spec file's text and its brief |
| `restore` | the restore point of the criterion being fixed |
| log `events` | every model call, session event and detail |
| log `output` | every message the run said |
| log `progress` | every change of the run's tracker |

A started server writes its output to `<project>/.tinker/app-output.txt`. The plan is also written as
`<project>/SPEC.md`, for people.

## The cycle

A cycle is the project itself (`base`), a feature (`tinker add`) or a bug fix (`tinker fix`). Its phases run in
order, each saved as it ends, so a run resumes from the phase it reached:

`recall → spec → design → review → setup → tests → code → verify → tidy → docs → final_review → lessons → done`

Its planning phases are `recall → spec → design → review`.
A bug fix runs `recall → reproduce → verify → final_review → lessons → done`.

A cycle started from the conversation, or with `--confirm`, waits for the person once its plan is made: the
project or a feature after `review`, a bug fix after `reproduce`. `confirm` builds it. `amend CHANGE` changes it
and plans it again, and then it waits again. A cycle started from the command line without `--confirm` builds
straight through. `--web` lets any run, at any phase, learn from the web what the rest of the cycle needs.

---

## messages (MSG)

Everything Tinker tells the person goes through one voice, `say` (a `Messages`).

- **MSG-1** Each message has a kind, and its kind gives its icon: done ✅, warn ⚠️, fail ❌, retry 🔁, skip ➖,
  stop 🛑, tip 💡, item •. A title, a step and an info take their own icon; plain text has none. A line is its
  icon, a space and its words; after an emoji drawn with a variation selector (⚠️), two spaces, so the words of
  every line stay in one column.
- **MSG-2** A section nests what is said inside it three spaces deeper. A part is a title with a section under
  it. A title at the top has a blank line before it. A summary is a part whose lines are `label: value`, each
  with its icon. `took` says something done with how long it took.
- **MSG-3** Every message is given, as data (`Message`: kind, text, depth, icon), to each follower. A follower
  that fails never breaks what is said. A run's and a learn's `Tracker` follow: a message becomes the latest
  and goes to the project's `output` log (every message a run says); a live one becomes what goes on now.
  `working_on`, `tally` and `found` set what the run works on, its tally and what it found. `tokens` adds to
  the job's token count (reply and thinking chunks, earlier runs too); `thinking` tells whether the model
  thinks now, and when its thinking ends the tracker keeps how long it thought until the next step starts.
- **MSG-4** `live` redraws one status line in place on a terminal only. Piped (a chat following the command),
  it writes nothing; its followers are still told. The next message clears it first. The line is a turning
  star, `Tinkering…`, then in brackets the time since the work began, the tokens (`↓ 1.2k tokens`, left out
  at 0) and `thinking` or `thought for 12s` (left out when the model does not think), then what goes on now:
  `✻ Tinkering… (1m 4s · ↓ 1.2k tokens · thought for 12s) · 🧠 Learning about purpose (1 of 6)`.
  With colour, `Tinkering…` is steel blue with a glow, as in Claude Code: a few letters in a light steel blue
  that move one letter on with each frame, left to right, and start again from the left once past the end.
- **MSG-5** `detail` goes to the log given to `keep_log` (a run's `events`, with every model call it makes; a
  job's `calls #N`), and is never printed. With no log, it is dropped.
- **MSG-6** `human_duration`: 42.5 gives `42s`, 1762.08 gives `29m 22s`, 4000 gives `1h 6m 40s`.
- **MSG-7** No module of Tinker but `messages` calls `print`.
- **MSG-8** `say.pick(choices, start)` is a select box on the terminal, drawn as a short list under the prompt, not full
  screen. Each choice is a label and how it shows: plain, dim, or a heading (never current: up and down step over it);
  `›` marks the current one, first `start`. Up and down move it, stopping at the ends; Enter gives its index; Esc,
  Ctrl-C or end of input give `None`. It reads the keys one at a time with the terminal raw, gives the terminal back as
  it was, and clears the list when it ends. A row wider than the terminal is cut to fit, so each row takes one line.
- **MSG-9** The raw keys name, beside those of **MSG-8**: left, right, Home, End, Backspace, Delete, Tab,
  Ctrl-A/E/U/K/W, and word-left and word-right: Alt+left/right as xterm, tmux and Linux terminals send them
  (`ESC [1;3D`/`C`), as macOS Terminal and iTerm send them (`ESC b`/`f`, `ESC ESC [D`/`C`), and Ctrl+left/right
  as Linux terminals send them (`ESC [1;5D`/`C`, `ESC [5D`/`C`, `ESC Od`/`Oc`); any other bytes are text, a
  UTF-8 character whole and a paste as one piece. `LineEditor` edits one line from them: the text and the
  cursor, text inserted at the cursor, left and right one character, word-left to the start of the word before
  the cursor and word-right to the end of the word after it, Home/Ctrl-A and End/Ctrl-E to the ends, Backspace
  and Delete one character, Ctrl-U to the start, Ctrl-K to the end, Ctrl-W the word before. Up and down go through the lines typed before (newest first, the
  line being typed kept for when down passes the newest). Enter gives the line; Ctrl-C or end of input on an
  empty line give `None`, Ctrl-C on a line empties it, and end of input on a line does nothing. Tab is the
  command menu's key (**MSG-10**); the editor ignores it. The cursor counts a wide character as two columns.
- **MSG-10** `slash_matches(typed)` gives, for a line that starts with `/` and holds no space, the commands a
  chat offers (**CMD-1**) whose name starts with what follows the `/`, then those whose name holds it, each
  group in table order. `CommandMenu` shows them under the prompt, at most 8 rows, each `/name` with its
  synopsis' words after the name dim and what it does; `›` marks the current one, first the first. Up and down
  move it, scrolling the 8 rows, stopping at the ends. Tab fills the line with `/name ` and closes the menu.
  Enter on a command that takes no words (`words` is `none`), or on a line that already is `/name`, sends
  `/name`; on a partly typed one that takes words it fills the line with `/name ` and waits. Esc closes the menu and keeps the line; typing on narrows it again, and no
  match or a space closes it. `word_matches(typed)` gives, for a line `/name w` of a chat command with one
  partly typed word after the name, that command's words (its actions' words, then the lowercase words opening
  an alternative in its synopsis, at most one bracket deep, each once) that start with it, then those that hold
  it. `CommandMenu` shows them as it shows commands, each row `/name word`; Tab fills the line with
  `/name word ` and Enter sends `/name word`.
- **MSG-11** A `Voice` is how a subsystem talks with the person: `agreed(question)` asks a yes or no question,
  `follow(follower)` hands every message to a follower too (a tracker), and `title(text, icon)` says a title.
  `TerminalVoice` says them through `say`, so what the person sees is unchanged.

## text (TXT)

Plain text helpers every module shares.

- **TXT-1** `first_line` gives the first line of the text with its ends stripped, cut to the limit with
  `...`. `one_line` gives the text on one line, each run of whitespace one space. `words` gives the lowercase
  alphanumeric words. `fingerprint` is the SHA-1 of the text. `similarity` is a case-insensitive ratio from 0
  to 1, the same whichever text comes first. `field(item, key, limit)` gives a key's value as stripped text, cut to the limit, empty when it is
  missing or none. `host` gives a URL's site in lowercase, without `www.`.
- **TXT-2** `split_text(text, size)` gives chunks of at most `max(size, 200)` chars. It splits between
  paragraphs, cuts a longer paragraph, and loses no text.

## store (STO)

One SQLite database of documents and logs.

- **STO-1** `Store(path)` is one SQLite database of documents (JSON values) by collection and key. `get` gives
  the default for a missing document. `put`, `delete` (one document, or a whole collection) and `items` work as
  named. `update(collection, key, change, default)` reads, changes and writes a document in one transaction,
  so two processes never lose each other's change. A write is all or nothing: a crash leaves the old value or
  the new one. A call made inside an open transaction on the same thread joins it, so a change can read or
  update other documents all or nothing.
- **STO-2** `Store.append(log, entry)` adds an entry with its time to a log. `Store.entries(log, after)` gives
  the entries after an ID, in order, with their IDs. A database file is made with mode 600.

## settings (SET)

The home and its database, the settings, numbered lists, and the one way to delete.

- **SET-1** `Home.root` is the folder named by the `TINKER_HOME` environment variable when it is set, else the
  `.tinker` folder next to the `tinkerkit` package and `tinker.py`, where they really are (symlinks resolved).
  `Home.store()` is the home database, `tinker.db`, in it. Every Tinker process that Tinker starts gets
  `TINKER_HOME` set to its own `Home.root`, so it uses the same home.
- **SET-2** `DEFAULT_CONFIG` is exactly: model `None`, ollama_url `http://localhost:11434`, keep_alive `"30m"`,
  max_growth `1.15`, test_timeout `60`, web_timeout `30`, learn_missing `2`,
  learn_cutoff `0.0`, learn_coverage `0.6`, learn_pages `8`, learn_min_pages `2`, learn_searches `3`,
  tool_docs_pages `5`, docs_latest_days `30`, fetch_workers `6`, fetch_timeout `15`, fetch_max_bytes `2000000`,
  embed_model `""`, projects `"~/Projects"`. web_timeout is a search's timeout; fetch_workers, fetch_timeout and
  fetch_max_bytes are the `Fetcher`'s workers, timeout and max_bytes; embed_model is the embedding model
  `tinker model NAME` selects.
- **SET-3** `PHASES` and `FIX_PHASES` are the phase lists given in [The cycle](#the-cycle).
- **SET-4** `Config` is `DEFAULT_CONFIG` overridden by the home's `config`. It is read from the database each
  time, so a change another Tinker made is seen at once; a stored key no setting has is ignored.
  `Config.save(**changes)` keeps the changes. `Config.keep_alive(value)` gives whole seconds as an `int` and a
  duration as it is. `Config.ollama_url()` has no trailing slash.
- **SET-5** `SETTINGS` is the one table of the settings: for each key of `DEFAULT_CONFIG`, its type, its
  range and its owner, the command that sets it (`model` for model and embed_model, `config` for the
  rest). `Config.check()` checks every setting by its row, and rejects with `SystemExit`: a keep_alive that is
  neither whole seconds nor a duration (`10m`, `1h30m`); and a number outside its range, or not whole where its
  row says so (max_growth above 1, web_timeout above 0, test_timeout and learn_missing at least 1,
  and each `learn_*`, `docs_*` and `fetch_*` limit). A boolean is never a number. Every command that needs the
  model checks them first.
- **SET-6** `Config.set(key, text)` is `tinker config KEY VALUE`. It sets only the keys whose owner is
  `config`, reading the value by the row's type. A value that fails its row's check is not kept, and the
  command ends with why. `tinker help config` lists those keys with their type and range, from the table.
- **SET-7** `Home.ensure()` makes the home folder and its database on first use. A home that cannot be written
  ends with `SystemExit`.
- **SET-8** Every deletion goes one way, `confirm_deletion(said, items, command, yes, verb)`: it says what it
  deletes (or archives), item by item, asks, and only then deletes. With `yes` (`--yes`, or `confirm` in a
  chat) it does not ask. With no terminal to ask in, it deletes nothing and exits, saying how to confirm
  (`Nothing deleted: run COMMAND in a terminal to confirm, or add --yes.`); a no exits with `Nothing deleted.`
  (an archive says `Nothing archived`). With nothing to delete, it asks nothing (`clear` and `reset` say so),
  and a chat then shows that answer with no `/confirm`.
  `Home.reset(yes)` deletes the home folder this way. It refuses a folder not named `.tinker`, and does
  nothing when the folder is missing.
- **SET-9** `tinker clear PART` names exactly these parts: languages, memory, learned, docs, searches, models,
  runs, commands, history, exercise, jobs and read ([State](#state) shows what each holds). `jobs` and `read` take
  numbers (`#N`), and their own modules clear them (**JOB-11**, **RDG-15**), each on its own: a `jobs` or `read`
  among other parts is rejected, saying so. `Home.clear(names, yes)` deletes only the named parts from the home
  database, in one deletion (**SET-8**) that lists each named part holding entries (`tinker clear memory
  exercise`); with none holding any it says `Nothing to clear`. `memory` is what `tinker memory` shows; the
  id counters of its lists are kept by a clear, so an old id never names a new entry. It rejects an unknown part
  by listing the parts.
- **SET-10** `Home.keep_awake()` keeps the computer awake with `caffeinate` (macOS) or `systemd-inhibit`
  (Linux), tied to Tinker's process. It does nothing when neither tool is there, and it never raises.
- **SET-11** `Numbered(collection, counter)` is one numbered list in the home database. `add(entry)` keeps the
  entry under the next number (its `number`), and a number is never given again, even once its entry is
  deleted or its list cleared. `get(N)`, `put(entry)`, `update(N, change)` and `delete(N)` work as named, and
  `newest()` gives the entries newest first. `page(entries, N)` gives page N of the entries, `PER_PAGE` (10) to
  a page, with how many pages there are (at least one); a page past the last gives the last page.

## system (SYS)

- **SYS-1** Tinker tells about this computer at once only what this table allows, in this order. Each row
  is a fixed command (a program and its arguments, never a line a model wrote) that changes nothing:

  | word | emoji | label | macOS | Linux | the line shows |
  |---|---|---|---|---|---|
  | `time` | 🕒 | Time | `date +%H:%M %Z` | `date +%H:%M %Z` | the output: `11:16 IST` |
  | `date` | 📅 | Date | `date +%A %d %B %Y` | `date +%A %d %B %Y` | the output: `Saturday 31 October 2026` |
  | `disk` | 💾 | Disk | `df -h HOME` | `df -h HOME` | free of size and the share used: `609 GB free of 926 GB (33% used)` |
  | `ram` | 🧠 | RAM | `memory_pressure` | `free -h` | available of the total and the share used: `21 GB available of 24 GB (14% used)`; macOS gives the total in bytes and the free percentage, Linux the `total` and `available` columns |
  | `battery` | 🔋 | Battery | `pmset -g batt` | `upower -i /org/freedesktop/UPower/devices/battery_BAT0` | percent, state, and the power source when named: `100%, charged, on AC power` |
  | `uptime` | ⏱️ | Uptime | `uptime` | `uptime` | days, hours, minutes, leaving out the zero ones: `2 d 3 h 53 m`, `45 m` |
  | `network` | 🌐 | Network | `ipconfig getifaddr en0` | `hostname -I` | the first address: `192.168.220.41` |

  Sizes read `N GB`, `N MB` (`926Gi`, `23G` → `926 GB`, `23 GB`). `ram` is RAM alone: `memory` and
  `knowledge` are commands' words and never name this check.
- **SYS-2** `SystemCheck` is the base of every check; each row of **SYS-1** is one subclass that sets its
  word, emoji, label and two commands and gives `summary(output)`, its line's text from the command's output.
  A subclass registers itself when defined, so `SYSTEM_CHECKS` (one instance of each, in table order) and
  `SYSTEM_WORDS` hold exactly the table's rows, and a new check is one new subclass and one new row; nothing
  else changes. `answer()` runs the command for the system Tinker runs on, without a shell, and gives
  `EMOJI LABEL: SUMMARY` (`🧠 RAM: 21 GB available of 24 GB (14% used)`). A system it has no command for, a program not
  found, a failure, an empty output, no answer within `SYSTEM_CHECK_SECONDS` (5) or an output `summary`
  cannot read gives `⚠️ LABEL: couldn't check on this computer` instead; it never raises.
- **SYS-3** `system [time|date|…]` is a `glance` command a chat offers, whose synopsis takes its words from
  `SYSTEM_WORDS`. `tinker system WORD` prints that check's answer, and `tinker system` every check's, one line
  each. In a conversation it is a fixed phrase (**CNV-3**), so `time`, `system disk`, `ram usage` and
  `what is the time now?` run it with no model, and the chat model asks for it for other questions about
  this computer (**CNV-18**).

## commands (CMD)

- **CMD-1** `COMMANDS` is the one table of Tinker's commands. For each it gives the synopsis, the group, what
  it does, its kind, whether a chat offers it, whether it is a run, whether it deletes, the words it takes in
  a chat (`none`, `one`, `any`), its arguments and its options. The kind is `job` (a long command, **JOB-1**),
  `glance` (answered at once, never queued, **CNV-12**), `pauses` (a request the model answers right away, a
  job too, **JOB-1**), `own` (the conversation answers it its own way) or `terminal` (it asks in a terminal, so
  a chat only says to run it there, **CNV-9**). An action whose kind differs from its command's is an `Action`
  of that command, with its own kind: `read list`, `read show`, `read rename` (`glance`), `read #N learn` (`job`),
  `read forget` (`glance`, deletes), `exercise status`, `channel add`,
  `channel remove`, `channel start`, `model calibrate NAME`, `model recipe` (`glance`), `model recipe all`, `dream run` (`job`; `dream`, `dream status`, `dream self` and
  `dream graph` are `glance`), `skill list` (`glance`), `skill forget` (`glance`, deletes),
  and `learn` of a command of
  the person's (**CLI-1**). `kind_of(argv)` gives the kind of what the words ask for, and `deletes(argv)`
  whether it deletes. What `clear` and `reset` do names what they delete as Tinker's own records. The command line builds its parser and its help from the
  table, and the conversation its commands. Nothing else lists commands by kind.
- **CMD-2** The runs are `task`, `restart`, `confirm`, `amend`, `add`, `fix` and `resume`. Every run takes
  `--web`. The runs that start a cycle (`task`, `restart`, `add`, `fix`) take `--confirm`, and the others do
  not. The commands that delete are `clear`, `reset`, `restart`, `channel remove`, `memory forget`,
  `read forget` and `skill forget`.
- **CMD-3** `ref(word)` reads a project reference: `@` followed by a run ID or a folder name. Any other word is
  not a reference. `refs(words)` takes a reference from the start of the words, and leaves the rest as they
  are.

## jobs (JOB)

Every long command is a job: it can be listed, stopped and resumed the same way, and a resumed job does not do
again what it did. Jobs wait in one queue and only its head runs (**JOB-8**); whatever the person asks for
goes to the front, so the person is always answered first.

- **JOB-1** `is_job(argv)` is true for a command of kind `job` or `pauses` (**CMD-1**): `task`, `restart`, `resume`,
  `confirm`, `amend`, `add`, `fix`, `model calibrate NAME`, `model recipe all`, `learn`, `ask`, `teach`, `read`, `research`, `exercise`, `chat`, `dream run` and `skill` (`skill learn` and a skill's use). Help,
  and a build an exercise runs (`EXERCISE_ENV`, which holds the exercise's job number), are never jobs. `Jobs.running(argv)` makes a job the next number (`#1`, `#2` ...), kept in
  the home's `jobs` with its command, title, arguments, the day it started, its state, its process and its tracker
  (`progress`, **PRJ-14**), and puts it at the front of the queue (**JOB-8**). Its process takes `JOB_STOP_SIGNAL`
  (SIGUSR2) as Ctrl-C.
- **JOB-2** A job's state follows the queue: its head is `running` and the other jobs in it `queued`. A job's
  process that is interrupted (`JOB_STOP_SIGNAL`, Ctrl-C) saves itself and ends; the job stays `queued` while it
  is in the queue (a job pushed back says "Paused for job #N" in its tracker's `doing`), and is `stopped` once
  out of it, as when its tracker ends with the status `stopped` (`Tracker.end` tells `Jobs.ended`, which adds
  `("Go on", "tinker resume #N")` to the ending). Otherwise it ends `finished`, leaves the queue, and its
  journal is deleted (its `calls #N` log is kept). A job in the queue whose process is gone (killed, the
  computer restarted) stays queued and goes on when its turn comes; `Jobs.lost()` gives those jobs. A process
  is known by its ID and the time it started (`alive(pid, began)`), so a later process given the same ID is
  not taken for it.
- **JOB-3** `journaled(request, ask)` outside a job asks. In a job, a request made before, word for word, is
  answered from the job's journal (log `journal #N`) in the order the answers were kept, and nothing is asked;
  any other request is asked, and its answer kept unless it failed (`keep`). `Ollama.chat` (but an unload),
  `Internet.search_all` and `Internet.fetch` go through it.
- **JOB-4** `today()` is the day the job that runs started (today outside a job): the prompts that say the date
  (learning's plan, research's frame) say the same on the day a job is resumed.
- **JOB-5** `Jobs.arguments`: `resume #N` puts job #N back at the front of the queue and runs its arguments,
  as that job (its number, its journal); `resume` alone runs the job stopped last, or, with no job stopped, the
  folder's run; `resume @PROJECT` runs that project. `confirm` is never a job's resume: it always builds the
  plan that waits in its folder. An unknown job, the one that runs, and a finished or archived one are refused
  with why. A task's job is resumed as `resume @RUN` once its run is known (`Jobs.retarget`). A job that goes on
  (`resume #N`) starts its tracker with `resumed`, so its message comes to the bottom of the chat.
- **JOB-6** `tinker jobs [running|queued|stopped|finished|archived] [PAGE]` lists the jobs by page
  ([State](#state)): with no state, the running one, then the queued ones in queue order, then the stopped
  ones. Any other words are an error. `tinker jobs #N` shows job #N's view: its number, state and title, then
  what it has printed so far (`output.log` in its job folder, **JOB-9**), its last `JOB_OUTPUT_LINES` lines, saying how many earlier ones
  are left out, or that it has printed nothing yet, or, archived, that its output is gone. An unknown job is an
  error. In a chat, `/jobs #N` enters the job (**CNV-25**), and `/jobs` also lists the live instruction runs
  (**INS-6**).
- **JOB-7** `tinker stop #N` takes job #N out of the queue and, if it runs, sends it `JOB_STOP_SIGNAL`, as
  Ctrl-C (one not in the queue is an error); `tinker stop` stops the job that runs, whatever it is, a chat's
  answer too. In the conversation, `/stop #N` stops that job (the task started here, the exercise in its own
  message, or one elsewhere) and `/stop` the job that runs, and `/resume [#N]` starts `tinker resume #N` as a
  job (an exercise as the exercise). A stop is the only thing that ends a job that runs (**JOB-10**), and a
  stopped job never goes on by itself. `queue list` (`tinker queue list`,
  `/queue list`) lists the queue in order, its head first; `queue stop #N` is `stop #N`; `queue stop all` stops
  the job that runs and takes every job out. Inside an instruction, `/stop` and `/resume` act on its run instead
  (**INS-6**).
- **JOB-8** The home keeps one queue (`Queue`): an ordered list of job numbers, and only its head runs. A job the person
  asks for (a dream they run included) is added at the front; a job Tinker queues itself (an idle dream, a
  calibration, a reflection's learn) is added at the back, pushing nothing back. The head a new front pushes back is sent `JOB_STOP_SIGNAL`: it saves
  itself, its process ends, and it stays queued, second. A head that holds the memory (`holds`, the tool it runs
  for its length, **SKL-5**, **SKL-6**) and is alive is not pushed back: the new front job is added second and
  nothing is signalled. A job leaves the queue when it ends or is stopped. No rule
  refuses a job because another runs: not the conversation's task, nor a second exercise.
- **JOB-9** A live Tinker is an event loop: it takes requests, starts long work as a job and goes back to
  listening. The conversation (the console, a channel's bot) and a job command in a terminal are live Tinkers;
  short commands (`jobs`, `stop`, `queue`, a glance) never are. One `Runner` starts the queue's head: a live
  Tinker's loop, claimed in the home (its process, `alive(pid, began)`); when its holder is gone, the next live
  Tinker takes over. When the head's process is not alive, the runner starts it as a detached run in its job
  folder `jobs/N/` (a Home method, **ARCH-4**): `run.sh` (in that folder, `tinker ARGS` marked as job #N so it
  does not queue itself again, `resume #N` for a job that ran before, which skips what it did; runnable by
  hand), `output.log` (what it prints, kept across its starts), `state` (pid, start time) and `ended` (exit
  code, written by the run itself for each start). It starts as an instruction's run does (**INS-4**), with the
  same code, but is not kept awake. A job does not know Tinker exists: it never starts the next head, nor
  Tinker. An add in the runner's own process wakes it at once; otherwise it reads the queue once every
  `QUEUE_LOOK_SECONDS` seconds. Jobs left in the queue while no Tinker is live wait for the next one. A head
  whose process ends while it is still the head is a failed start; after `JOB_START_TRIES` of them in a row the
  runner gives up on it: the job is `stopped`, leaves the queue, and its `output.log` says why (`resume #N`
  tries it again). An idle queue starts a dream (**DRM-1**).
- **JOB-10** Whoever asked for a job follows it: a job command in a terminal (and the conversation's own
  `tinker ...` process) puts its job at the front, keeps its own pid on the job as `follower` (so
  `Jobs.of_process` finds the job by it too, and the conversation tracks the job's progress, ending and files),
  prints its job's `output.log` as it grows and ends once its job leaves the queue, with the exit code in its
  job's `ended` when that is above 0 (bad arguments end with 2), else 0. Ctrl-C there, and quitting the
  conversation, leave the job that runs going; only a stop ends it (**JOB-7**). A glance (**CMD-1**) never
  enters the queue.
- **JOB-11** `tinker clear jobs [#N...] [--yes]` archives those jobs (with no `#N`, every stopped and finished
  one), as a deletion (**SET-8**): each is kept with the state `archived` (and `archived_from`, the state it
  had), listed by `tinker jobs archived` and not without a state, and its journal, its `calls #N` log and its
  job folder are deleted. An archived job is not resumed (**JOB-5**). An unknown job, one in the queue, one archived
  already, and any word but `#N` are refused with why.
- **JOB-12** `calls_log()` is the one log of a job's model calls: `calls #N` for the job that runs, kept when
  it finishes and deleted when it is archived (**JOB-11**). Outside a job it keeps nothing. `learn`, `ask`,
  `teach`, `read`, `research` and `exercise` give it to their model and to `say` (`detail`, **MSG-5**);
  calibration (`model`) calls Ollama directly and keeps none.

## instructions (INS)

What the person asks Tinker to do on this computer is an instruction: one command line proposed at a time, run
only after `/confirm`, never as root, with a way back kept. A run is a process of its own that Tinker only
starts, watches and signals: it never blocks Tinker, and it outlives it.

- **INS-1** `/instruct WHAT` makes instruction #N (`Numbered`, **SET-11**: its title, request, thread, working
  folder and runs) and enters it (**CNV-25**); `/instruct` alone asks for WHAT (**CNV-11**). `/instructions
  [PAGE]` lists them (#N, title, its last run's state); `/instructions #N` enters #N; an unknown one is an error.
  An instruction's working folder starts as `~`; each run's `run.sh` keeps the folder it ended in for the next
  proposal.
- **INS-2** Inside an instruction, a plain message is its thread's next turn: `Shell.propose(thread)` sends the
  whole thread (the request, the proposals, the amends and the earlier outputs, each cut to
  `EPISODE_FOUND_CHARS`) with the recalled `tool` memories (**REM-6**), and reads the JSON `{line, does, touches,
  undo}`, `undo` being the line that reverses it or `can't be undone`; a missing `undo`, or one other than `can't be
  undone` whose first word is no command (such as `none needed`), is no undo line, shown as
  putting back the backups of what it touches (nothing to undo when it touches nothing), never as ⚠️ "can't be
  undone", which only the model's own `can't be undone` or **INS-3** gives. An undo that `Checked` (**INS-3**) finds a
  root line, or irreversible with a path word (one holding `/` or `*`) not among `touches`, is no undo line either
  (`rm -f $(mktemp) /*` is none; `rm out/a.png` touching `out/a.png` is one). The system prompt ends with the open readings' lines (**CNV-25**),
  when any, under a rule saying they are files on this computer that a request about them (these photos, this
  file, it) names by their full paths, never by sample or guessed ones. Before the first proposal, each word of
  the request that is a program on `PATH`, and no English word (`/usr/share/dict/words`, when there) if it is in
  the system's own folders (`/bin`, `/sbin`, `/usr/bin`, `/usr/sbin`: `sips` is probed, `find` and `make` are
  not), and that no recalled `tool` memory's line uses is looked up: `which`, then its `tldr NAME` page when
  `tldr` is on `PATH` and has one, else its `--help`, else `-h` (as **SKL-2**), and what that finds is a turn of the thread before the request: it names the program,
  not its path, and its help is cut at `SKILL_HELP_CHARS`, at a line start, instead of `EPISODE_FOUND_CHARS`. All four are shown,
  but a read-only line (**INS-3**) shows no undo, the line as a guess
  ("I think you meant to do it like this:", the line in a code block, "Am I right?") above the rest, and the line
  waits for `/confirm` (**CNV-10**) unless it runs at once (**INS-9**). A message sent while a line waits, other than
  a yes or no in words (**CNV-10**), is read by one call (`FOLLOW_UP_SYSTEM`, think `off`, temperature 0) as
  `amend`, `new`, `yes` or `no`, a reply that cannot be read being `new`: `yes` and `no` answer it as `/confirm` and
  `/cancel` do; `amend` cancels it quietly and proposes again in the same thread, the message being the amend turn
  (`amend: MESSAGE`); `new` cancels it quietly and is the thread's next request, but for the first proposal of a
  routed `/instruct`, which `new` leaves (**CNV-18**). A reply that cannot be read (**PRM-2**) is asked once
  more, the thread followed by a turn that asks for only the JSON object and shows its keys; a second that
  cannot be read gives no line and says the model's answer could not be read, never that no command
  was found. A multi-line line is asked once more, the thread followed by a turn saying the line spans several lines and
  asking for it as one line; a second such line gives no line and says so. An empty line gives no line and says so, as does a line whose first word is no command (not
  found on `PATH`, not a shell builtin or keyword), such as the model's prose. A line holding a placeholder path (a
  word starting `path/to/`, as a help's usage shows) is asked once more, the thread followed by a turn naming that
  word and the open readings' paths (**CNV-25**), when any; a second such line is shown as it is. A one-line line
  whose first word is no command is asked once more, the thread followed by a turn naming that word as not
  installed on this computer; a second such line gives no line and says so. While readings are open, a line naming a
  file (a word with a letter-only suffix such as `.jpg`, not a URL) that does not exist under the folder, and that
  the line does not itself create, is asked once more, the thread followed by a turn naming that word as a file that
  does not exist and the open readings' paths; a second such line is shown as it is. A proposal is asked again at most
  once, for the first of these reasons its line shows. The prompt always asks for a line:
  a problem stated with no request (`my downloads folder is a mess`), or one whose fix is unclear, gets a line that
  only looks at what it names (lists or measures it), never a change and never no line. After a run the instruction stays open, and a
  follow-up's proposal can use the last output.
- **INS-3** `Checked(line)` reads the line with `shlex`, with no model, before it is shown. A root line (`sudo`,
  `su`, `doas`, `osascript … with administrator privileges`) is refused with "sudo isn't supported yet" and
  nothing waits. An irreversible verb (`rm`, `dd`, `>` onto an existing file, `git reset --hard`, `git push
  --force`, `kill`, `chmod -R`, `find -delete`, and `find -exec`, `-execdir`, `-ok` or `-okdir` running one of
  them) overrides the model's undo: the line is shown with ⚠️ "can't be undone" and still runs on `/confirm`. A
  read-only line has every command (each part between `|`, `&&`, `||` and `;`) in
  `READ_ONLY_COMMANDS` (`ls`, `du`, `df`, `stat`, `wc`, `cat`, `head`, `tail`, `file`, `sort`, `uniq`, `grep`,
  `pwd`, `command -v`, `sips -g`, `true`, `find` without `-delete`, `-exec`, `-execdir`, `-ok` or `-fprint`, and the like; a
  program's own `--help` is not one, the program being unknown), no redirection and no
  command substitution. A redirection onto `/dev/null` or onto another output (`2>&1`) writes nothing: it is
  neither a redirection here nor `>` onto an existing file. The prompt prefers `trash`, `mv -n`, `cp -n` and `>>`, and forbids root.
- **INS-4** `/confirm` starts the line (`Run.start`) in run folder `instruction/N/R/` (a Home method, **ARCH-4**):
  `run.sh` (the line run in the instruction's folder with `set -o pipefail`, so a pipe whose part fails ends with
  that failure, runnable by hand), `output.log`, `state` (pid, start time),
  `ended` (exit code) and `folder` (where it ended), both written by the run itself, `stopped` after a stop (**INS-6**), and the backups: each existing path in `touches` cloned with `cp -c`; past `BACKUP_MAX_BYTES` (1 GB),
  or when a path in `touches` can't be read while sizing, none is made and the run is irreversible. The process starts in a session of its own (`start_new_session`),
  stdin `/dev/null`, kept awake by `caffeinate -w PID` (**SET-10**), and starting returns at once. Nothing is
  written where the line runs. A line that needs a terminal or input fails, and Tinker says why: a run's output
  is kept without terminal escape sequences, and a failed run whose output set terminal modes (a private-mode
  sequence such as `ESC[?` or `ESC[>`, which colours never use) is posted with the reason that runs have no
  terminal instead of its output. Each run is an
  episode (**REM-1**).
- **INS-5** A run is not a job: it never enters the queue (**JOB-8**). The desk's tick (**CNV-7**) watches the live
  runs (`Run.ended`: its `state`, and `alive(pid, began)` as **JOB-2**) and posts each one's exit code and folded
  output to the chat that confirmed it. A run that ends with exit code 0 and whose every output line is the path of
  an existing file changed since the run began also sends those files to that chat, as a skill's result goes
  (**SKL-7**). On start, Tinker re-attaches to live runs and posts the ones that ended
  meanwhile. A run gone without an exit code ended unknown, and is never run again by itself. A run worked when it
  ended with exit code 0, no output line says it failed (holds one of `FAILED_OUTPUT_WORDS`, any case: `no such
  file`, `cannot open`, `can't open`, `not a valid`, `permission denied`, `command not found`), and, for a
  read-only line (**INS-3**), it printed something; any other run failed, and its episode is failed (**REM-1**).
  Only a run that worked teaches: a `tool` memory (**INS-8**) or a quiet yes (**RTE-7**).
- **INS-6** `/jobs` lists the live runs after the jobs (#N, title, `running` or `paused`, time). Inside an
  instruction, `/stop` stops its run (TERM to its process group, KILL after `RUN_STOP_GRACE_SECONDS`), `/pause`
  pauses it (SIGSTOP) and `/resume` goes on (SIGCONT); `/resume` of a run that is gone shows its line and waits
  for `/confirm`. A stop leaves `stopped` in the run folder, and a stopped run without an exit code is posted
  as stopped (⏹), not as unknown. Outside an instruction, `/pause` says it works inside one.
- **INS-7** `/undo` inside an instruction undoes its last run not undone yet (a stack): it stops a live one first,
  then a preview lists the backups put back (each path changed since the run marked as overwritten) and the undo
  line, and waits for `/confirm`. With nothing to undo, or an irreversible run (an **INS-3** irreversible line, or
  no backups past `BACKUP_MAX_BYTES` or for a path it could not read), it says so; a run whose undo is the model's `can't be undone` puts back its
  backups with no undo line, and one with neither backups nor an undo line has nothing to undo and is never on the
  stack. An irreversible run, once refused, is passed (marked so), so the next `/undo` reaches an older run. The undo
  line's own run is never on the stack, so each further `/undo` reaches an older run; an undo with no line logs no
  proposal.
- **INS-8** A confirmed run that worked (**INS-5**) is kept as a `tool` memory (its gist the request, the
  corrected one after an amend, with each path in it, a word holding `/` or `~` or naming an existing path, as
  `PATH`; its text the line, its source the run's episode); an undo's run and a run started at once (**INS-9**)
  are not. A living `tool` memory with the same line shape (**INS-9**) is confirmed instead (its source added, its
  strength one more), whatever its gist's wording, so one way of doing a thing is one memory. Being inside an instruction does not outlive a restart.
- **INS-9** A proposed line that is neither root nor irreversible (**INS-3**), that touches nothing or whose
  undo is not the model's `can't be undone`, and has the shape of a recalled
  `tool` memory's line (the same words once path arguments, words holding `/` or `~` or naming an existing path,
  are left out of both) runs at once, with no `/confirm`: it is shown as "Running:" and the line, and its run is
  like a confirmed one, its backups (**INS-4**) and undo line included, so `/undo` undoes it (**INS-7**).
  Any other line is a guess that waits. Tinker's starter `tool` memories (`STARTER_TOOLS`: read-only lines for
  free disk space, a folder's size, files by size, the biggest files, counting files and the like, source
  `starter`) are added to the store on a start that lacks them (matched by text, a retired one included, so a
  retired starter stays retired).

## chat.ledger (LED)

What is said in the chats, kept so that a chat is only a view of it.

- **LED-1** `Ledger` keeps each message by channel, chat and id: `kept` goes in `MESSAGE_KEPT_SECONDS`,
  `touched` moves that on (but a glance's, or the status'), `glance` in `GLANCE_KEPT_SECONDS` (or the seconds
  given), `lasting` never. `due` gives the messages whose time is up, `passing` all but
  the status, `glances` a chat's glances; `gone` forgets one.
- **LED-2** `shown(channel, chat, thing, ids, text, asked)` keeps a thing as it was shown last; with no thing,
  a new one is numbered, keeping what was asked. `thing_of(ids)` gives the thing messages show. `page(N)` lists
  the things by page ([State](#state)), with how many pages there are.

## prompts (PRM)

- **PRM-1** `Reply(raw).text` is the raw reply without `<think>…</think>`, and without all before a lone
  `</think>`, stripped.
- **PRM-2** `Reply.json()` gives the JSON object in the reply, with prose around it allowed: the first whole
  object that parses from an outermost `{`, so braces in the prose before or after it do not matter. Only when none does, it
  does not parse, it closes brackets the reply left open: before a closing bracket further out, and at the
  end; it drops a quote standing between two closing brackets (`]}"}` as `]}}`); and it escapes a quote inside a
  string value that the next non-space character (`,`, `:`, `}` or `]`) does not show to close it (`"find -name
  "*.log""` as `"find -name \"*.log\""`); and it doubles a backslash inside a string that starts no JSON escape
  (`"-exec mv {} notes/ \;"` as `"-exec mv {} notes/ \\;"`). No object is a `ValueError`. What cannot be mended raises the reply's own `JSONDecodeError`, so the
  caller asks again. Given the system prompt, `Reply.json(system)` leaves out each string the reply copied from
  that prompt's own JSON example (a quoted value of two or more words), as if the model gave nothing there: a list
  loses the item, an object the field; an object left empty goes too. The dream and interview calls give it.
- **PRM-3** `Reply.files()` gives `(path, body)` for each `<<<FILE path>>> … <<<END>>>` block. The header may
  be `path=x`, `file: x`, `"x"`, or have no `>>>`. A placeholder path (`path`, `file` …) followed by the real
  path, on the header line or on the first line, takes that real path. A body that is only the format's
  placeholder is skipped. Stray format marks (`>>>`, `<<<…>>>`) at the ends of a body are dropped. One
  markdown fence around the whole body is dropped, except in a Markdown file.
- **PRM-4** `Reply.line_edits()` gives `(path, first, last, lines)` for each `<<<LINES path A-B>>>` block. The
  line-number prefixes (`12| `) are removed when every line has one.
- **PRM-5** `Reply.as_file(path)` turns a reply that has no FILE block but exactly one fenced block into that
  file. Any other reply stays as it is.
- **PRM-6** `Reply.files_ended(content)` is true when the last block has ended and nothing after it begins a
  block. `Reply.files_complete(content)`, which stops a stream early, also needs at least 300 chars after it
  (the model is running on). `Reply.wrote(paths)` is also true once every wanted path has its block.
- **PRM-7** `Reply.json_complete(content)` is true once the content ends with `}` and the object from its
  first `{` parses.
- **PRM-8** `cause()`, `test_wrong()`, `criterion()`, `corrected_criteria()` and `toolchain_line()` read their
  marker lines (`CAUSE:`, `TEST WRONG:`, `CRITERION:`, `CRITERION <test>:`, `TOOLCHAIN: {json}`).
  `named_paths()` gives each path named by a block, once, in order.
- **PRM-9** `Reply.spec_json()` keeps the rest of a spec, with `data` as text, when only its last part
  (`"data"`) is broken.
- **PRM-10** `Part.assemble(parts, limit)` lays parts out by `place`: `"first"`, then unplaced, then `"last"`,
  each group in its given order. Required parts are always included. An empty optional part is left out.
  Optional parts are added while they fit. A non-atomic optional part is shortened to the room left (if at
  least `SHORTEST_KEPT_CHARS` chars). An atomic one is whole or left out. When the required parts fit, the
  result fits the limit.
- **PRM-11** When the required parts do not fit, the longest prose part is shortened first, never below
  `MIN_TRIMMED_PROSE_CHARS`. A `head` part keeps its start, a `tail` part its end, with a `[...]` mark. Exact
  parts are never shortened. When nothing more can be shortened, `PromptTooLarge` names the exact parts. The
  shortened titles are added to `notes`.
- **PRM-12** A part is `exact` only when it is required, and `atomic` only when it is optional. `relaxed()` is
  the same part, but not exact. A part renders as `## title\ntext`, and its size is the rendered length + 2.
- **PRM-13** The example JSON in `SPEC_SYSTEM`, `FEATURE_SPEC_SYSTEM`, `TOOLCHAIN_SYSTEM`, `README_SYSTEM`,
  `ASK_SYSTEM` and `ASK_CHECK_AGAIN` parses. Its toolchain is a usable `Toolchain`. Every `{placeholder}` template (`BRIEF_SYSTEM`) formats.
- **PRM-14** Each command in the example toolchain is a real command line of its own tools. Tinker's own words
  never appear in it.
- **PRM-15** `LESSONS_SYSTEM` asks for general lessons only: never a project's names, files or data.

## workspace (WS)

- **WS-1** `Workspace.run(command)` runs one command in a POSIX shell in the project folder. Input comes from
  `/dev/null`, and `PYTHONDONTWRITEBYTECODE` is set, so a module rewritten at the same size within a second
  never runs from a stale compiled copy. stdout and stderr are merged, and the project folder's path is
  removed from the output. It
  gives `(exit code, output)`. A command that times out gives `(None, output)`, and its whole process group is
  killed. An unsafe command is never run: it gives `(None, REFUSED_OUTPUT)`.
- **WS-2** These commands are unsafe: `sudo`; `rm -rf` of `/`, `~` or `..`; `mkfs`; `dd if=`; a download
  piped into a shell; a redirect into `/etc`, `/usr`, `/bin` or `/dev/sd*`. Ordinary build and test commands
  are not.
- **WS-3** `Workspace.resolve(path)` accepts a path relative to the project and inside it. It rejects with
  `ToolError`: an empty path, an absolute path, a path starting with `~`, a path that leaves the project, a
  path that is too long or has odd characters, and a write into `.tinker` or `.git`. The root is taken
  resolved, so a root reached through a symlink works the same.
- **WS-4** `write` makes the parent folders and ends a non-empty file with a newline. `read` of a missing file
  gives `""`. `read` and `exists` see only files inside the project: a path that leaves it reads as `""` and
  does not exist.
- **WS-5** `apply(reply, may_change)` writes each FILE block that `may_change(path, exists)` allows, and keeps a backup
  (`None` for a new file). It refuses with a note: a placeholder path, a path outside the project, a file shown only in
  part, and an empty body where empty is not allowed. `revert(change)` restores each backup and deletes the files the
  change created. The `Change` it gives is true when it changed a file; `files` lists the changed files, and `created`
  the new ones.
- **WS-6** A LINES block changes only a file shown as numbered lines, and only within the lines shown. Of two
  overlapping blocks, the earlier one in the reply is applied and the later one is dropped, with a note. A file
  shown in part takes no FILE block.
- **WS-7** `prepare_env()` makes `.env` from `.env.example` when there is none. Only the values that are
  obvious placeholders are blanked, and it says which settings to fill in. An existing `.env` is never
  changed. `is_placeholder` is true for an empty value, `<...>`, `your_...`, `..._here`, `changeme`,
  `replace-me`, `xxx`, `***`, `...` and `placeholder`. It is false for any other value, such as `none`,
  `null`, `PUT`, `todo` or `example_db`.
- **WS-8** `start(command)` starts a long-running command in the background, with its output in
  `.tinker/app-output.txt`. `stop(process)` ends it and everything it started. An unsafe command is not
  started.
- **WS-9** `TaughtCommands.teach(name, definition)` keeps an alias in the home's `commands`. A `source` in it
  becomes `.`. The definition is checked as POSIX shell. The name must be a shell function name. `"none"`
  forgets the command; forgetting one never taught ends with `SystemExit`. An empty definition ends with
  `SystemExit`.
- **WS-10** `TaughtCommands.all()` rejects entries that are not aliases or programs. `spelled_out` puts each
  alias's definition in its place, as whole words only. `prelude(command)` defines, as shell functions, the
  aliases the command uses. `Workspace.run` puts the prelude first, so a taught alias works in a project's
  commands.
- **WS-11** `Toolchain(data)` makes lists of `setup` and `use`. It leaves out the setup commands that write
  `.env` (kept in `env_commands_dropped`) and those that change the machine's own tools (kept in
  `machine_changing_commands`). A lint of `"none"` means the language has no linter: `lint` is `""`, and
  `to_dict()` gives `"none"` back. A toolchain is true only with both `test_all` and `test_one`.
- **WS-12** `shell(command)` runs the command after `activate`, when there is one. `merged(changes)` gives a
  toolchain with the changes: an empty command keeps the old one, and a list, even an empty one, replaces the
  old list. `problems()` names a missing `test_all`, a missing `test_one`, a missing lint, and a `test_one`
  with neither `{name}` nor `{file}`.
- **WS-13** `run_setup(ws)` runs the setup commands in order. A command that fails stops setup with
  `$ <command>  failed (exit code N)` and its output. A failure caused by the network is set aside as waiting,
  and the rest go on. A command that makes a new project in a subfolder stops setup. Once `activate` works,
  later commands run in that environment.
- **WS-14** `run_test(ws, ref)` gives `"passes"` only when the command exits 0 and ran a test. A command that
  ran no test, failed, or did not finish within `test_timeout` gives `"fails"` with why. `run_all` notes a
  suite that did not finish.
- **WS-15** `ran_no_test(output)` is true when the output says no test ran, and no part of it says tests ran.
  `reached_no_test` is true when the test command failed before reaching any test: exit code 126 or 127,
  refused, or no test file or name in its output. A timeout does not count.
- **WS-16** `TestRef("f::n")` has file `f` and name `n`, and a bare path has no name. `command(template)`
  fills in `{file}`, `{name}` and `{id}`. `present(ws)` means the file holds the name as a whole word.
  `excerpt` gives the test's own lines, after the file's opening lines. `remove` cuts the test, with its
  decorators, out of its file.
- **WS-17** `Output.key_line` gives the last exact error line, else the first failure-like line, else the last
  line. Banners are skipped. `signature` is the same for failures that differ only in numbers, times and
  addresses. `failure_text` keeps the end of the output, within the limit. `compact_lines` shortens very long
  lines to their two ends.
- **WS-18** `Output.misses_own_code` names the project's own module that a test could not import.
  `unloadable(output, path)` is true when a syntax or parse error is located in that file.
  `mentioned_in(output, paths)` lists the files the output names, the most named first. A file name inside
  another file's name does not count. `tool_failure` gives the key line without the project's path and
  numbers.
- **WS-19** `FileView(...)(limit)` gives the fixed parts, then each candidate file whole while it fits, then a
  numbered window (up to `windows` of them) around the line the output points at, then the tail parts. A
  how-to part comes with the windows. `shown` is the files shown whole plus the files shown in windows.
- **WS-20** A window holds the lines on both sides of the line it is about, as far as the room and the file
  allow: never only the lines from it downwards while lines above it fit.
- **WS-21** `online()` is true when one of the probe addresses accepts a connection.

## model.models (MOD)

- **MOD-1** `Models.settings(name)` is what calibration measured for a model, kept in the home's `models` under the
  model's name, or `None`. `Models.selected()` ends with `SystemExit` when no model is in use, or when a measured
  value (`max_prompt_tokens`, `num_ctx`, `max_reply_tokens`, `fix_max_tokens`) is missing, below 1, or a boolean.
  Otherwise it gives `(name, settings)`; for a model in use that was never measured, the settings are
  `STANDIN_SETTINGS` (`num_ctx` 4096, `max_prompt_tokens` 2048, `max_reply_tokens` 1024, `fix_max_tokens` 1024, no
  think, `chars_per_token` 3), so the model works at once until calibration (**MOD-31**) measures it.
- **MOD-2** `Models.installed(name)` ends with `SystemExit` when Ollama does not answer, or has no model of
  exactly that name. In that case it suggests close names. Otherwise it gives the name.
- **MOD-3** `Models.context_for(budget, reply, length)` is `budget + reply + 512`, rounded up to a multiple of
  1024, and at most the model's context length. `Models.reply_limits(reply)` sets the longest fix to
  `min(4096, reply)`.
- **MOD-4** `Models.remember(model)` keeps the chars per token the run learned, when it learned one that differs from
  the one kept. `learn_chars_per_token` keeps the lowest ratio of the last 20 prompts over 50 tokens, within [2, 4].
  `learned_chars_per_token()` is `None` until 5 prompts have been seen.
- **MOD-5** `Ollama.is_oom` recognises "out of memory" and "insufficient memory". `is_crash` recognises the
  runner's crash messages (runner failed or terminated, panic, killed, segfault).
- **MOD-6** `Ollama.get_json(path)` gives the JSON Ollama answers with. It gives `None` when Ollama does not
  answer or answers with an HTTP error. With `errors=True`, an HTTP error gives the error's own JSON, or
  `{"error": "HTTP <code>"}`.
- **MOD-7** `Ollama.chat` streams a request with `model`, `messages`, `stream: true` and `keep_alive`. It
  sends `think` only when it is set, and `options` only when there are some. It gives the final chunk, with
  `message.content` and `message.thinking`. An HTTP error is an `OllamaError` flagged out of memory or crashed
  when it is either. An unreachable Ollama is an `OllamaError`.
- **MOD-8** `Stream` collects the reply and keeps the last `UNFINISHED_THOUGHT_KEPT_CHARS` chars of the
  thinking. An error chunk is an `OllamaError`: a reply error with what came before, unless it is out of
  memory or a crash. Once `done_when(content)` says the reply is complete, the stream ends within
  `LAST_CHUNK_WAIT_SECONDS` seconds, and the reply is the content as it was at that moment. While it goes, its
  live line says what Tinker works on (**MOD-22**), and it tells `say` its new chunks (`tokens`) and whether
  it is in its thinking phase (`thinking`). A reply whose last `LOOPING_REPEATED_LINES` finished
  lines are one non-blank line, again and again, is stopped there and is cut (`length`).
- **MOD-9** `Calibrator.shared(context)` splits the context the machine holds, with no fixed cap: the prompt
  budget (read limit) is `max(512, context // 3)`, and the longest reply (write limit) is
  `max(1024, context - budget)`. `safe_ratio()` is
  `STARTING_CHARS_PER_TOKEN` until measured, and then 97% of the measure, within [2, 4], to 2 decimals.
- **MOD-10** `Calibrator.capacity(target)` aims at the model's own context length (`UNKNOWN_CONTEXT_TOKENS`
  when it reports none) and gives `(target, None)` when the target reads. A GGUF model holds
  its whole context from the load, so reading `PROBE_SAMPLE_TOKENS` at a context shows that context reads. Any
  other model grows its memory as it reads: it reads `PROBE_SAMPLE_TOKENS` first, and the target reads when
  the loaded size, grown at the rate that read showed up to the target, and `RUNNER_OVERHEAD_BYTES` are within
  the GPU memory. When they are not, the capacity is the largest context, in whole 1024s, that the rate fits
  in the GPU memory, without reading it: `(that context, target)`. When a size is unknown, or the sample shows
  no growth, it reads the whole target. Otherwise it halves
  the gap until it is within `CAPACITY_SEARCH_PRECISION`, and gives `(largest that read, smallest that
  failed)`. Below the smallest usable context it ends with `SystemExit`.
- **MOD-11** `Calibrator.check_fit` ends with `SystemExit` when the weights and `RUNNER_OVERHEAD_BYTES` are
  more than the GPU memory. With either size unknown, it checks nothing.
- **MOD-12** `Calibrator.run()` measures the model and keeps, in the home's `models`, a prompt budget, a
  context, a longest reply, a longest fix, a think setting, chars per token, and its read and write speeds in
  tokens a second, and what its quality probe solved (**MOD-25**). Each calibration also appends those settings,
  with the model and when it ran, to the home's `calibrations` log (`Store.append`); `models` keeps only the
  latest. Its messages follow **MOD-26**. A resumed calibration reuses the measurement its job journal kept, so
  the quality tasks already asked are answered from the journal (**JOB-3**).
- **MOD-13** A calibration probe that fails is recorded as crashed, and the runner gets time to free its
  memory before the next one. A GGUF model whose probe crashes is read again in pieces (`num_batch` 256), and
  keeps that option. When Ollama itself stops answering, calibration ends with `SystemExit`.
- **MOD-14** Calibration's first chat finds the think setting the model takes: `"high"`, else `true`, and none
  for a model that does not think. It asks for the context calibration aims for, so the first probe finds the
  model loaded, and asks again at 4096 when the model does not run there. A model that does not run ends
  calibration with `SystemExit`. Calibration also reads the model's think levels again (**RVW-2**).
- **MOD-15** `Model` takes its limits from the measured settings. It asks every call at its request's think
  level (**RVW-3**), as the model takes it (**RVW-2**). Its chars per token stay within [2, 4]. `limit_chars(system)` is
  `tokens × PROMPT_BUDGET_SHARE × chars_per_token − len(system) − 40`.
- **MOD-16** `Model.ask_once` adds `NO_TOOL_CALLS` to the system prompt: never call a tool or function, with no word on
  the reply's form, so a prompt that asks for JSON never meets a call for plain text. It fits the user message to the
  prompt budget, gives an `Answer` with the reply's content as its value, and logs the exchange to its log. An `Answer`
  is one result of a model call: its `value`, `why` it is not usable (empty when it is) and the `thought` left
  unfinished. `needed(message)` gives the value, or ends with `SystemExit` naming the message and why.
- **MOD-17** A reply cut off while it is still thinking is asked again: first with twice the budget, up to the
  cap; then, if `unthinking_retry`, without thinking, with the thought so far to conclude. Otherwise the answer
  is empty, says why, and keeps the unfinished thought. A cut reply is finished, and kept,
  when its `done_when` says so or its blocks have all ended.
- **MOD-18** A failed request is tried again after what the failure calls for. Out of memory: a smaller prompt budget,
  up to `OOM_RETRIES` times. A stall: the model is reloaded, up to `STALL_RETRIES` times. A rejected think level:
  `true`, then no think setting, for the run. A reply error: one more try, then what came before it. A crash: the same
  call again; after a second crash near a limit, that limit is lowered for the run; after `CRASH_RETRIES` crashes it
  raises. Anything else is raised.
- **MOD-19** `Model.ask` tries a prompt that is too large again with every part relaxed. It raises
  `PromptTooLarge` only when even that does not fit.
- **MOD-20** `Model.ask_until_usable(…, read)` asks again when `read` rejects a reply, adding a note with the
  reason. Once the attempts run out, or when the prompt is too large even relaxed, its answer has no value
  and says why.
- **MOD-21** Before each call, every other loaded model is unloaded, except an embedding model `Embeddings` used
  (`Ollama.embedders`). With the model kept loaded, it is unloaded once it grows past `max_growth` times its
  first size and leaves the GPU's memory (`gpu_memory`) less than `RUNNER_OVERHEAD_BYTES` free; a model that
  still has room keeps growing loaded.
- **MOD-22** `Model` keeps each call's step and details in its log and never prints them. The person sees
  only a short line when it asks again, and its live line says in plain words what Tinker is working on (the
  step it is on, else "Working on it") and for how long ("Working on it… 1m 41s (101s)").
- **MOD-23** A quick call is one model chat outside a run: the chat's replies, its warm-up, the commands it proposes,
  the searches planned for a need (**KNW-23**), a project's folder name, a request's review (**RVW-1**), and a
  dream's steps (**DRM-2**).
  `Models.quick()` is `None` while no model is in use; otherwise it gives the model's name, its options
  (`num_ctx`, and `num_batch` when measured; `STANDIN_SETTINGS`' `num_ctx` for a model never measured) and its think
  setting (`false` for a thinking model, else none; a model never measured thinks when its capabilities say
  `thinking`).
  `Models.quick_reply(messages, tokens, think, temperature)` sends one chat with them, at `think` as the model takes it
  (**RVW-2**) and at `temperature` when each is given, `keep_alive`, `num_predict` `tokens` and `QUICK_REPLY_TIMEOUT`,
  and gives the reply's content as `Reply` reads it (think blocks and anything before a lone `</think>` cut),
  stripped. An Ollama failure is its `OllamaError`. Nothing else outside `Model`, the
  quick call, an unload and calibration calls `Ollama.chat`. A user message may carry `images` (each base64), sent as
  they are. `Models.senses()` gives what the quick model takes besides text, from its `capabilities` (`/api/show`):
  `vision` and `audio`; none when no model is in use or Ollama does not say.
- **MOD-24** `Models.choices()` gives the name of each model Ollama has that does not embed, in Ollama's order,
  with whether it was measured. It ends with `SystemExit` when Ollama does not answer, as `tinker model` does.
  `Models.embedding_choices()` gives the names of the ones that embed: their `capabilities` from Ollama's
  `/api/show` hold `embedding`, or Ollama gives none for them.
- **MOD-25** Calibration's quality probe asks every model the same tasks of `tinkerkit/model/quality_tasks.json`:
  8 short tasks in 4 tiers of 2, easy to hard (tier 1 a one-step code output or word problem; tier 4 a
  many-step trace, a subtle bug in a longer function or a many-step logic puzzle), each with an `id`, a `tier`,
  a `prompt` and one fixed `answer`. Tiers go in order; once a model solves neither task of a tier, the probe
  stops and the later tasks count as not solved. A task allows `QUALITY_ATTEMPTS` (3) attempts in one chat:
  after a wrong reply it adds `That answer is wrong. Check your work and answer again.` and asks again. A task
  has `QUALITY_TASK_SECONDS` (120) in all: each attempt is asked with the think setting calibration found and
  `num_predict` the seconds left times the measured write speed in tokens a second (`QUALITY_REPLY_TOKENS`,
  2048, when that speed is unknown); a task's seconds are the sum of its replies' `total_duration`, and no
  attempt starts with no second left. A reply cut off before an answer is a wrong attempt. A reply solves its
  task when it equals the answer after both are stripped, lowercased and freed of trailing punctuation, quotes
  and backticks; no code is run. The settings keep `quality_version` (`QUALITY_VERSION`, 2: a changed task
  set or scoring raises it), `quality_tasks` (every task's id), `solved` (a count) and `quality_results`, one
  `{id, solved, attempts, seconds}` per task asked.
- **MOD-26** Calibration speaks in plain words, with an emoji per line and exact figures in brackets; no line
  is long. Words are `tokens × chars_per_token / 6`, rounded. It says the title "Testing NAME on this machine
  (once per model, about a minute)", whether the weights fit ("NAME needs 18 GB (weights); this machine's GPU
  can use 24 GB"), each read probe ("Checking it can read about 6,000 words at once (8,192 tokens, about
  12s)…", then "Read it in 10s", "Too much for this machine (ERROR)" or "Read it in smaller pieces (num_batch
  256)"), "Solving 8 test tasks, easy to hard, up to 2 minutes each…" with ✅ or ❌ per task as `Task
  reason-15 (2 attempts, 34s)` (`1 attempt` in the singular), "Stopped after tier 3: neither task solved" when
  the probe stops, and "Solved 5 of 8", and ends with one
  multi-line message, so a channel shows all of it (**CNV-16**):
  ```
  ✅ NAME is ready
     📖 Reads about 225 words a second (300 tok/s)
     ✍️ Writes about 19 words a second (25.1 tok/s)
     📥 Takes requests up to about 8,000 words (10,922 tokens)
     📤 Replies up to about 16,000 words (21,846 tokens)
     🧠 Solved 5 of 8 test tasks (1 after a retry, ~40s an answer)
     💭 Thinks before it answers (think: high)
  ```
  An unmeasured speed is `?`. The brackets after the solved count are **MOD-28**'s retry and answer-time
  facts, left out when there are none.
- **MOD-27** `Models.rows()` gives `tinker model`'s list: a heading `General models` with a row for each model
  of `Models.choices()`, then `Embedding models` with one for each of `Models.embedding_choices()`, a group with
  no model left out. A row is the name, then facts in plain words, with no adjectives: a measured model
  `in use · writes ~19 words/s · reads ~225 words/s · solved 5 of 8 · 1 after a retry · ~40s an answer`
  (`in use ·` only for the model in use, words as **MOD-26** counts them, an unmeasured speed `?`, the solved
  facts as **MOD-28** says them; one whose `quality_version` is not `QUALITY_VERSION` never ran the current
  test tasks, and says `test tasks not run · tinker model recipe all runs them` in their place), one never measured
  `not measured yet · measured when Tinker is idle`, an embedding model `in use · 0.3 GB` (its
  size; `in use ·` for the embedding model).
- **MOD-28** `Models.recipe()` gives the recipe lines, so the person sees what to pick, from the measured models
  that do not embed. Every measured model was asked the same tasks (**MOD-25**), so its facts compare as they
  are: its solved count, its retries (the solved tasks that took more than one attempt) and its answer time
  (the mean seconds of its solved tasks). They read `solved 5 of 8 · 1 after a retry · ~40s an answer`, the
  retries left out when none, the answer time when nothing was solved. The picks come from the models that
  solved at least one task: the smartest solved the most tasks (a tie: fewer retries, then the shorter answer
  time, then Ollama's order), so a slow model that solves 7 beats a quick one that solves 5; the fastest has
  the shortest answer time (a tie: more solved, then Ollama's order), so a correct answer counts, not a fast
  wrong one. The lines are
  `🧠 Smartest: NAME (solved 7 of 8 · ~80s an answer)` and `⚡ Fastest: NAME (~20s an answer · solved 5 of 8)`;
  when one model is both, the one line `🧠⚡ NAME is the smartest and the fastest (solved 7 of 8 · ~20s an answer)`.
  With no model that solved a task, the fastest writer of them all alone, as `⚡ Fastest: NAME (writes ~40 words/s)`.
  `tinker model`'s list shows the recipe above its rows when two or more models are measured.
- **MOD-29** `tinker model recipe` prints the recipe (**MOD-28**) under the heading
  `🍳 Model recipe, picked from 4 measured models`, with ` (2 not measured: tinker model recipe all measures them)`
  when models that do not embed were never measured or ran an older test. A measured model is one whose
  `quality_version` is `QUALITY_VERSION`, so each model counts once; one measured model is enough.
  With none measured, it prints `🍳 No model is measured yet: tinker model recipe all measures them`.
  `tinker model recipe all` first measures each of those models, one after another, changing no model in use; a
  failed measurement says so and the next one goes on. A model never calibrated is measured as `model calibrate
  NAME` does (**MOD-26**); one calibrated with an older test reruns only the quality probe (**MOD-25**) with its
  kept think setting, `num_ctx` and write speed, under the title "Testing NAME again on the current test
  tasks", keeps its other settings and ends with `✅ NAME is ready` and its 🧠 line. Then it prints the recipe.
- **MOD-30** `Models.hearing()` gives the quick model when its senses hold `audio`, else the first model Ollama has
  whose `capabilities` hold `audio`, else `None`. `Models.transcript(wav)` sends the recording to Ollama's
  `/v1/audio/transcriptions` (form fields `file`, `model` the hearing model, `response_format` `text`) within
  `TRANSCRIBE_TIMEOUT` and gives the text, stripped; a failure is an `OllamaError`. `AUDIO_MODELS` lists the
  models offered, each with its download size: `lfm3-audio:2b` (1.7 GB), `gemma4:e2b` (4.6 GB), `gemma4:e4b`
  (6.6 GB). `Models.audio_offer()` picks the largest whose size is at most a quarter of the machine's memory
  (`sysctl -n hw.memsize` on macOS, `MemTotal` in `/proc/meminfo` on Linux), the smallest when the memory is
  unknown or none fits. The offer asks once, "🎧 To hear it I can get NAME (1.7 GB), which fits this machine. Get
  it?", with Yes and No buttons on Telegram and `y`/`n` in the terminal. A yes pulls it through Ollama's
  `/api/pull`, its live line showing how much is downloaded, then the recording is transcribed; a failed pull is
  said to the person and the recording is kept with no chapters. Tinker never pulls a model without that yes.
- **MOD-31** The runner (**JOB-9**) queues `model calibrate NAME` for the model in use once the queue has been empty
  for `DREAM_IDLE_SECONDS` and that model was never measured and has never had a `model calibrate NAME` job; it is
  queued before a dream (**DRM-1**), which waits for the next idle turn. A request pushes it
  back like any job (**JOB-8**), and it goes on later. When it ends, the conversation says its ending
  (`✅ NAME is ready` and its 🧠 line, or the failure) in the chat; a failed one keeps the model in use on
  `STANDIN_SETTINGS` and is not queued again by itself (`tinker model calibrate NAME` measures it).

## model.thinking (RVW)

Each request's one thinking level.

- **RVW-1** `RequestReview.level(request)` gives a request's think level, `off`, `low`, `medium` or `high`, and why. A
  word rule comes first, with no model call. A request about code (a path-like word, a backtick, or `code`, `function`,
  `class`, `method`, `test`, `error`) that says `bug`, `why does`, `fails`, `design`, `architecture` or `refactor` is
  `high`, and so is a long one: more than `LONG_REQUEST_WORDS` (60) words, `MANY_PARTS` (3) or more parts (list lines or
  question marks), or `MANY_FILES` (3) or more path-like words. A request of at most `SHORT_REQUEST_WORDS` (12) words
  that greets, asks a question, lists, names, defines, renames or formats is `off`. Otherwise one quick call
  (**MOD-23**) without thinking (think `off`) at temperature 0, so the same request gets the same answer, asks
  `REVIEW_PROMPT` for the level in a short reply, recalling well-known things being `off`; a reply that names no level,
  or a failed call, is `medium`. The level and why go to the call log.
- **RVW-2** A model's think values are Ollama's `/api/show` `thinking.values`. The home's `think_levels` keeps
  them per model name and digest (from `/api/tags`), read when missing; calibration reads them again.
  `ThinkLevels.taken(level, values)` gives `false` for `off`; the level itself when the model has it; else,
  when it has `true`, `false` for `low` if it has `false` too (a switch alone thinks too long for `low`) and `true`
  otherwise; else the nearest by rank (`off` < `low` < `medium` < `high` < `xhigh`), a tie
  going up (`high` → `xhigh`). A model with no values gets no think setting.
- **RVW-3** Each command that serves a request (`ask`, `teach`, `read`, `exercise`, `learn`, `research` and a run)
  reviews it once, and every model call for it asks at that level: no call picks its own. Retries keep theirs
  (**MOD-17**, **MOD-18**), and so does a build's concluding call without thinking. Each message the person sends the
  chat that its route call sends to no command (**CNV-18**), and each proposal of an instruction (**INS-2**), gets
  its level with no review call: a word rule's level (**RVW-1**) where one matches, else `low`. The other quick calls keep theirs
  (**MOD-23**). Where a command shows that its model thinks, it shows the request's level. `learn`, `research`, `teach`,
  `read` and `exercise` never ask below `medium` (`WORK_THINK`). The log says the level was raised.
- **RVW-4** `Thinking.for_work(request, phase, least)` is the one way a command that serves a request gets its
  model: the selected model, installed and checked, its calls logged, its think level the request's (**RVW-3**),
  at least `least`. `Thinking.configured(name, settings, log, request, phase, least)` gives a named model the same way.

## build.project (PRJ)

- **PRJ-1** `Runs.new_record` gives `{id, task, workdir, spec, created, status: "running"}`, with a
  6-hex-digit ID. `Runs.save` sets `updated`, keeps the record in the project's database, and keeps in the
  home's `projects` only a pointer: the run ID, the folder and the task.
- **PRJ-2** `Runs.find(name)` finds a project by its full run ID or by its folder's name, exactly, and never by
  part of either. No match ends with `SystemExit`, and so do two projects in folders of the same name (it
  lists their IDs). `Runs.entries()` gives each pointer, with the project's own record when its folder is
  still there.
- **PRJ-3** `Runs.workdir(name, folder)` gives the named project's folder, and its absence ends with
  `SystemExit`. Without a name, it gives the given folder, resolved, which must exist.
- **PRJ-4** `Runs.open_new` refuses a folder that holds a run, keeps the spec file's text in the project's
  database, saves a new record and gives the mode `"new"`. `Runs.open_existing` marks the run running. It
  gives the mode `"resume"` with the saved spec text, or `"change"` with the feature's spec file.
- **PRJ-5** `Runs.clear_folder` refuses the home folder, the filesystem root, and any folder that holds
  Tinker's home. It keeps the entry that holds the spec file. It empties the folder and forgets the pointers
  to it, as a deletion (**SET-8**).
- **PRJ-6** `Runs.remember(run, language)` keeps one line about the run in the home's `runs`: `{id, task,
  language, status, created, updated}`, at most `RUNS_KEPT`, the least recently updated dropped first.
- **PRJ-7** `RunChecks.before_start`. A new run needs an existing folder that holds no run, and an existing
  spec file when one is given. A saved run needs a valid phase in every cycle. `add`/`fix` need a project spec
  and no unfinished cycle. `amend` needs a cycle that waits for confirmation. `restart` reads the task and spec
  text before anything is deleted.
- **PRJ-8** `Project` keeps `criteria` (saved as `steps`), `cycles` and `files` in the project's database.
  `Project.load(folder)` reads them back. `open_cycle()` is the first cycle not done. `new_cycle` starts at the
  first phase of its kind. A cycle is a `Cycle` over its saved fields, so a change to it is what is saved:
  `FeatureCycle` (the project or a feature) or `FixCycle` (a bug fix), chosen by its kind in `Cycle.of`, and
  its `phases` are `PHASES` or `FIX_PHASES`. `new_criterion` numbers the criteria `C1, C2 …` (`B…` for a bug) from one counter.
  `cycle(id)` and `criterion(id)` give the one with that id, or `None`. `counts()` gives
  `(passing, parked, total)`. `test_names(file)` gives the names of a test file's tests, and
  `criterion_of_test(test)` the text of that test's criterion, or `""`. `save()` keeps the plan and writes
  `SPEC.md`.
- **PRJ-9** `criteria_of(path, steps)` gives the criteria whose test file uses the file, or whose text names
  the file (`name.py`, or `stem.` for code). A template's criteria are also those of the files that render it.
- **PRJ-10** `entry_files` gives the design's entry point first, then any file the run command names.
  `contracts(paths)` lists each file's contract lines. `register` adds new files without changing known ones.
  `dependencies(read)` gives the dependency files. `uses(path)` gives the files used, directly and one level
  down. `remove_file` deletes a file and drops it from the design.
- **PRJ-11** `SpecDocument` writes SPEC.md: the title, the run and language, a table of criteria with readable
  status, the commands (setup, activate and the rest, with aliases spelled out), each cycle (constraints,
  non-goals, interface check, external-service data), the design (files, roles, uses, contracts), and each
  criterion with its source and, unless it passes, its last error.
- **PRJ-12** `Brief.load` gives `""` for a change. It reuses the brief kept in the project's database. A spec
  that fits the spec prompt is used whole. A longer spec is condensed chunk by chunk with the model.
- **PRJ-13** `Outcome` starts as `stopped` with exit code 1. `done` and `awaiting` exit with 0, and `blocked`
  exits with 1.
- **PRJ-14** `Tracker` is a run's one report. It keeps the title, job number, run ID, folder, phase, steps done, passing
  spec points, what goes on now, what it works on (`working`), its tally, what it found, the latest message said, a plan
  that waits, the end, the seconds taken and when it went on (`resumed`). Each change is published at once in its job's
  `progress` (an exercise's build: in the exercise's job, as `build`), and appended to the project's `progress` log. A
  tracker outside a job publishes nothing.
- **PRJ-15** The steps are named by phase (`DOING_AND_DONE`: what each phase is doing, and when done). A step
  done says what came of it (`outcome`) after its words. The passing count is taken from the project on every
  save, for every criterion (`C…` and `B…`). A plan that waits is kept as data: its project, run, language,
  how to start it, its kind, what changed, its criteria, its non-goals and its folder. The end is kept as
  data, made by `ending`: its status, its headline, its details and the commands to go on. A worker that serves a
  command gives its own end; the command only hands it to the tracker.
- **PRJ-16** `Steps(names, tracker, only_if)` is one step pipeline: its steps are data, in order, and the last
  is the end (`done`). `enter(step)` moves the tracker to a step of its own, once in a row, and an unknown step
  is an error. `run(at, step, save, waits)` goes on from `at`, the step reached: it enters each step, runs it
  (`step(name)`), and saves the next one (`save(next)`), until the end (`done`). A step whose `only_if` says no
  is passed over, neither entered nor run. A step that gives False stops there, unsaved (`blocked`), and
  `waits()` stops it before the next step (`waiting`). The cycle's phases (**CYC-1**) and a practice project's
  steps (**EXR-4**) run this way. Learning (**LRN-7**) and reading (**RDG-14**) only enter their steps: a
  learn goes on through its journal, and a reading by its chapters' states. Both share `Tracked`: its
  `step(phase, said)` says the words and enters the step, and its `outcome(text)` gives the tracker what came of
  it; neither touches a tracker when there is none.
- **PRJ-17** A job's clock starts when its process starts, for every kind of job (a build, an exercise, ask,
  teach, read, learn, research), and stops at its end. The Tinkering line's time (**MSG-4**), the seconds
  taken, `Done in` (**CNV-15**) and `Time taken` all count from that one start, so they agree and cover all
  the person waited for.
- **PRJ-18** A job says what happens while it starts, in plain words, before its own steps: `🚀 Getting Tinker
  ready` from its start; `📦 Loading the model into memory` before its first model call, only when the model
  in use is not in memory (Ollama's loaded models); `🧭 Working out how much thought your request needs` while
  the request review (**RVW**) asks the model, never when it rules without one.
- **PRJ-19** `TrackedWork(started_at, voice).run(title, setup, work, blocked=None)` runs a command's job: the
  voice follows a new `Tracker` titled `title`, `setup(tracker)` gives the job's tools and `work(tracker,
  *tools)` its ending. When it stops (`SystemExit`) the ending is `blocked(stopped)`, or without one `blocked`
  with the first line of why; it is `stopped` when nothing ended it. When the work itself ends `blocked`, it says
  that ending's headline (⚠️), since nothing else told the person. However it ends, it remembers the model
  (the first tool, **MOD-1**), says `Time taken` counted from `started_at` (**PRJ-17**) and ends the tracker
  with the ending, then lets the stop go on. Learn, research, ask, teach, read, dream run, skill and exercise
  jobs all run this way.

## web.fetcher (FET)

The web plugin's page fetcher, with the standard library only. Only `web.internet` uses it.

- **FET-1** `Fetcher.fetch_all(urls)` gives a `Fetched` per address, in order: status, final address, bytes, text,
  content type, error and the seconds it took. The pages of one site go one after another over one kept-alive connection
  (`http.client`), the sites in parallel (`workers`); a connection the site closed is opened again once. One page
  failing never stops the others. It sends its User-Agent, asks for gzip, follows at most `MAX_REDIRECTS` redirects, and
  decodes by the header's charset, else the page's `<meta>` charset, else UTF-8. A page larger than `max_bytes` fails,
  saying so. An address the environment sends through a proxy is fetched with urllib, which honours it.

## web.passages (PAS)

Fetched pages as passages: main content, under headings, repeats dropped.

- **PAS-1** `is_html(text, kind)` is the one check for HTML: a content type that says html, or text that begins with
  `<!doctype html` or `<html`. `Cleaner.page` takes an HTML page's main content as blocks (`<main>`/`<article>` when it
  holds `MIN_USABLE_PAGE_CHARS`, else the body). It leaves out scripts, styles, navigation, headers, footers, asides,
  forms, `hidden`, `aria-hidden`, navigation roles, and every paragraph or list item that is at least `MENU_LINK_SHARE`
  links. A heading keeps its level, a list item is a block of its own (`item`), `<pre>` is a code block that keeps its
  layout, and the page's `<title>` is kept apart (`MainBlocks.parsed`). Broken HTML gives what was read before it broke.
  Plain text and Markdown are read by their lines (`#` headings, ``` code). `Cleaner.pool(pages, known)` gathers blocks
  under their heading into passages of up to `MAX_PASSAGE_CHARS` (a code block whole), drops text a site repeats on
  several of its pages and a passage that repeats another or a known one (`NEAR_DUPLICATE_OVERLAP`), and numbers them on
  from the known ones (`P1`, `P2`, ...), each with its address and fetch time.

## web.internet (WEB)

The web plugin, the only part that reaches web content. It has two calls, search and fetch, and it handles
every failure of either: no caller sees a backend, an HTTP status or an exception from the web.

- **WEB-1** `Internet()` searches with every engine of `search` (**WEB-2**): Mwmbl, Wikipedia and Wikibooks;
  no setting and no key choose. `Internet.state()` names them: `searches mwmbl, wikipedia, wikibooks`.
- **WEB-2** A `SearchEngine` has a `name` and `search(query, count)`, which gives at most `count` results, each
  `{title, url, content}` strings, and raises on any failure: the web's own error for an HTTP error, a timeout or no
  connection, and `SearchFailed` for an answer that is not JSON or has no result list. It uses the standard library only
  and sends a User-Agent naming Tinker and its repository (`https://github.com/Aslamkv/codeforge`), as Wikimedia asks.
  `Mwmbl` (name `mwmbl`) asks `https://api.mwmbl.org/api/v1/search/?s=<query>` with the query as plain keywords (it
  knows no operators); a title or extract given as a list of `{value}` segments is joined into one string. `MediaWiki`
  asks a wiki's `/w/api.php` search (`list=search`, `srlimit=count`, `maxlag=5`); an answer with an `error` is a
  failure, a snippet's HTML tags are dropped, and a page's address is `https://<host>/wiki/<title>` with spaces as `_`.
  `Wikipedia` (`wikipedia`, `en.wikipedia.org`) and `Wikibooks` (`wikibooks`, `en.wikibooks.org`) are MediaWikis.
- **WEB-3** `Internet.search_all(searches, count)` runs several searches at once and gives each one's results, in the
  order asked. A search asks its engines at once and adds no pause of its own. An engine that times out or answers HTTP
  5xx is asked once more, at once; one engine failing never stops the others. It interleaves the engines' results by
  rank (each one's first, then each one's second ...), keeps those with an `http(s)` address, each address once, at most
  its count, and gives `[]` when no engine answered. A search is a query (every engine, `count` results) or
  `{query, engines, count}`, as a model writes it: unknown engines are dropped (none left is every engine), its count is
  at most `count` (`count` when missing or not a positive number), an entry with no query is dropped, and at most
  `MAX_PLANNED_SEARCHES` run. At most `SEARCHES_PER_ENGINE` requests go to one engine at a time.
- **WEB-4** When no engine can be reached (no connection; a timeout is not that), the web is offline:
  `Internet` says so once (`Web: not reachable (why)`), and every later search and fetch it is asked gives
  nothing at once, making no request.
- **WEB-5** `Internet.fetch(urls, max_bytes)` reads the addresses with the `Fetcher` (**FET-1**) in parallel, at most
  `fetch_max_bytes` each unless `max_bytes` is given, and gives a `WebPage` per address, in order: its address (the
  final one, after redirects; a page that could not be read keeps the one asked), content type, bytes, blocks
  (**PAS-1**), title and `why` (empty unless it failed). An HTML page (`is_html`) and plain text, Markdown, JSON or XML
  give their blocks; `text` is them as text (`PageText`). Any other content keeps its bytes with no blocks. A page that
  could not be read has no bytes and no blocks, and its `why` says what happened; it is not asked again.
- **WEB-6** `RequestLog` appends every search and every fetched address to `Home.web_log()` as one JSON line
  `{at, kind, by, result, why, seconds, target}`: kind `search` or `fetch`, by the engine's name (`mwmbl`, `wikipedia`,
  `wikibooks`) or `fetcher`, result `ok` or `failed`. It counts them by kind, and `text()` gives the counts in one line.
- **WEB-7** `PageText` is a view over `Cleaner`'s blocks (**PAS-1**): a page's title, and its main content's
  blocks as text, a blank line between them. A heading becomes a `#` line of its level, list items become `- `
  lines one under another, and a code block keeps its layout.

## skills (SKL)

A command of the person's, learned once as a skill, runs from a chat in words and hands its result back.

- **SKL-1** A skill is a command of the person's (a taught alias, **WS-9**, or a program) learned as one or more
  forms, each a way of using it for one purpose: a fixed template with named slots, with its purpose, its output
  (`files` or `text`), the peak memory of its trial run, its state (`candidate`, `proven` or `retired`) and the
  history of its uses (when, the slot values, ok or failed). Forms are numbered from 1 in the order learned;
  `NAME:N` names form N of skill NAME, and `NAME` alone its form 1. `Skills` keeps them in the home's `skills`
  (`put`, `get`, `all`, `forget`). Nothing in a skill is particular to one kind of output.
- **SKL-2** `skill learn NAME [PURPOSE] [--files PATH...]` (a job) finds out how NAME is used without asking the person
  (`SkillLearner.probe`): the taught command (`TaughtCommands.look_up`), what the person's interactive shell
  says of it (`$SHELL -i -c "which NAME"`), the program that resolves to (the first word that is a program on
  `PATH` and not a word of the shell's own, such as `[`, `test`, `if` or `local`), and that program's `--help`, else
  `-h`, each within `SKILL_PROBE_SECONDS`. The interactive shell runs in a session of its own, so it never takes
  the terminal a console chat is reading from. A name none of these knows ends the learn, saying so. One model call
  (`SKILL_SYSTEM`) turns what was found and the purpose (a `Purpose:` line only when one is given, and a `File at hand: PATH` line for each `--files` PATH) into the
  template, its slots (each a name and a
  sample value) and the output kind. A reply with an empty template and words saying why (a `reason` field, or
  the text around its JSON) ends the learn at once, with no redraft, saying `NAME cannot PURPOSE: <why>`
  (`NAME cannot be learned: <why>` with no PURPOSE). A file the line writes gets a fixed name in the template, not a slot, as
  each run has a folder of its own (**SKL-4**). A slot the template writes as `$name`, `${name}`, `"$name"`,
  `"{name}"` or `'{name}'`, where name is one of the reply's slots, is read as `{name}`; other `$` words, such as `$HOME`, stay as
  written. A reply that fails these checks (no template, a slot the template does not hold: `The template does not hold the slots X, Y: put {X}, {Y} in the template where the usage takes it, or drop the slot X, Y`, a template slot with
  no slot, a slot with no name or no sample value, an output neither `files` nor `text`, a template that is one of the skill's stored forms' templates, a file at hand that is not the whole sample of a slot of its own: `The file at hand PATH is not the sample of a slot of its own`) is asked for once more in the same
  conversation: the model is given its reply and why it failed (`SKILL_REDRAFT`). A second such reply fails the
  learn, saying why. `SKILL_SYSTEM` asks for `trash` over `rm`, and says the trial runs in an empty folder of its
  own: no sample value names a file that must already be there but a file at hand, which may be one, and the template leaves out the optional
  arguments the purpose does not need, a mode or option with a default among them, and holds no empty argument
  (`""`). It also says that files at hand the purpose uses together are each a slot of its own whose sample is
  that file's path, in the order the help's usage takes them, and shows one worked reply for another command
  that joins two files at hand under a title. Before the trial (**SKL-5**) the template, its sample
  values put in, is checked as a proposed line is (**INS-3**): each `rm` becomes `trash` on the same paths, its flags
  dropped, so that someone checks later whether those files are worth deleting; a root line, or one still
  irreversible, fails the learn before the trial, saying what the line would do and why. No trial runs anything
  irreversible. A learn of a NAME that is already a skill drafts a new form for PURPOSE: the model is also given
  the skill's forms (a `Forms:` line each, its template and purpose), so the new one calls NAME the same way where
  it can, and is asked to build a new form from the help for what the purpose needs, never to repeat a form. A
  form saved with a purpose another form has replaces that form, any other is added, and a learn with
  no PURPOSE replaces the whole skill.
- **SKL-3** A form's template is fixed when it is learned: a use changes only its slot values, each put in with
  `shlex.quote`, so the model never writes the shell line of a use. `SkillRun.command(values)` gives that
  line; a slot with no value ends with `SystemExit` naming it. A value that is still the slot's own marker
  (`{name}`, quoted or not) is no value.
- **SKL-4** `SkillRun.run` runs the line in the person's shell with the alias prelude (**WS-10**), preceded,
  when the skill's command is a function of the person's interactive shell, by that function's definition as
  `$SHELL -i -c "which NAME"` gives it at run time (`SkillRun.definition`; the rest of the shell's startup files
  are not run, and a command that is not a function adds nothing), in a new
  folder of its own (`Home.skill_folder`), and measures its peak memory: the highest rise in the computer's
  memory in use over the run, sampled every `SKILL_MEMORY_SAMPLE_SECONDS` while it runs (so memory a program
  takes on a GPU that shares the RAM counts), or the run's own peak when that is higher. Its output is the files new in the
  folder, else the existing files whose paths it printed, else what it printed, as text. A new file that holds
  only the path of another existing file, as when a program's printed path is sent into it, takes that file's
  content. A run that exits
  non-zero, or a `files` skill that gives no file, fails with what it printed.
- **SKL-5** A learn ends with one trial run with the slots' sample values, after the model in use is unloaded;
  for the trial's length the job holds the memory (**JOB-8**), and after it the unloaded model is loaded again.
  A slot whose sample value is the name of a file the trial wrote is a file the line writes: the template takes
  that name in its place, fixed, and the slot is dropped (**SKL-2**).
  A trial that fails is told to the model once, with what the run printed (its last `SKILL_TRIAL_OUTPUT_CHARS`),
  in the same conversation, and the skill it drafts again gets one trial of its own. When that trial fails too,
  printing something other than the first, it is told to the model the same way, once more, and the third
  draft's trial decides the learn; a second failure printing the same as the first decides it at once.
  A trial that works saves the form `proven` with its peak memory (**SKL-2** says which forms it replaces) and
  shows its output; one that fails saves nothing, leaves the skill's other forms as they were, and shows what
  the run printed.
- **SKL-6** `skill NAME[:N] WORDS` (a job) fills form N's slots (form 1 with no N) from the words in order, one word each, the last slot
  taking all the words left; with fewer words than slots, the words fill the last slots and each first slot
  left over takes its sample, when it has one. It runs the skill with no question first: the person taught it. When the
  skill's peak memory and the loaded model do not both fit in the computer's RAM, the model is unloaded first,
  the job holds the memory for the run's length (**JOB-8**), and the model is loaded again after it,
  as it was: with the same context, an embedding model through embedding. The use is added to the skill's history, and the job's ending carries the files, or the text, as labelled
  details (`File` for each file, `Printed` for each line of text). An unknown
  name says so and lists the skills; an unknown form says so and lists the skill's forms.
- **SKL-7** The result goes to the asker only (**CNV-9**): in a Telegram chat an image (`formats.Image`) with
  `send_photo` and any other file with `send_file` (**CHN-7**); the terminal says where each file is and opens
  it, as **CNV-23** does; text is the answer.
- **SKL-8** `skill list` (a glance) shows each skill with each of its forms (`NAME:N`), its purpose, state, slots and number of uses;
  `skill forget NAME` deletes one, asking first (**SET-8**).

## desk (CNV)

The terminal and the chats are one conversation: the same commands, the same answers.

- **CNV-1** `Markup` renders `**bold**`, `*italic*`/`_italic_`, `~~struck~~`, `` `code` ``, `[links](https://…)`, fenced
  blocks, ` ```output ` blocks (folded), `- ` items (as `• `) and `#` headings: as plain text, as Telegram HTML
  (escaped), and as ANSI (plain when `NO_COLOR` is set or there is no terminal). `literal` escapes the marks.
  `of(template)` makes a message from a t-string: each value with its marks escaped, but `:md` keeps Markup as it is,
  `:code` makes a code span and `:block` a fenced block. Any other format is an error. `columns(text)` joins the columns
  of a terminal table with ` | `, and leaves text that is not in columns as it is: a line outside the table's
  aligned rows (a heading, a page line) stays whole, and a cell of several words stays one cell. Telegram HTML joins
  columns only in ` ```output ` blocks; other fenced blocks keep their text.
- **CNV-2** Helpers. `pieces(text, size)` splits a message between lines into parts of at most `size` chars, and loses
  no text. `first_lines` cuts lines and counts the rest. `first_words` collapses whitespace and cuts. `text_of` decodes
  bytes. `after_word` drops the command word. `built_project(name)` gives the project named (`Runs.find`), or without a
  name the one built last.
- **CNV-3** In a conversation (the terminal and every chat) a command is sent with its `/`: `command_of(text)` gives the
  command a message starts with, by the command table, only when its first word is `/` and a command's name, whatever
  words follow (a command refuses words it does not take). A menu's form is taken too: `@bot` after the name (in a
  group) is dropped. A `/` word that names no command is answered `❓ No command /WORD: /help lists them`, and nothing
  else is done; a first word holding another `/` after its first (`/tmp/b is a mess`) is a path, not a command, and the
  message is a plain one. A message without the `/` is a command too when it says one of the table's fixed phrases, with no model:
  `said_command(text)` gives it as `/PHRASE`, else `""`. A chat command's fixed phrases come from its rows' synopses:
  the name, then for each `|` alternative its words, where an optional `[...]` part is left out or, when it holds only
  lowercase words, gives one of them; an alternative with a required placeholder (an uppercase word, `@`, `#`, `"`)
  gives none, and options (`--yes`) are left out. So `clear chat`, `status`, `jobs running`, `model recipe all`,
  `exercise status` are phrases, and `task`, `fix`, `ask` none. The text matches when its words, lowercased, without
  punctuation and without the filler words `SAID_FILLER` (`the`, `my`, `please`, `can`, `you`, `tinker`, `show`, `see`,
  `what`, `is`, `it`, `now`, `usage`, …), are a phrase exactly: `Clear the chat, please!` is `/clear chat`,
  `show model recipe` is `/model recipe`, `What's the time now?` and `what time is it now?` are `/system time` and
  `ram usage` is `/system ram` (**SYS-3**), while `clear the chat and the history` stays a chat. The command's name may
  be left out when the words are the rest of just one phrase, of a command that does not delete: `show recipe` is
  `/model recipe`, while `chat` (`/clear chat` deletes) stays a chat. These phrases are not matched on their own:
  they are the seed routes (**RTE-3**), and a message is matched through the learned routes (**RTE-4**), so a
  retired seed no longer matches. Such a message is handled as the `/PHRASE` sent,
  so a command that deletes asks first just the same. A message that answers a waiting question is not matched. The
  command line (`tinker help`) is not a conversation: its commands take no `/`.
- **CNV-4** `Channel.said` writes `tinker COMMAND` as `/COMMAND` in a conversation, in the terminal as in every
  chat, so what Tinker says to send can be sent as it is. Every command Tinker names in a conversation (a hint,
  the welcome, a usage, a question) has its `/`. `Channel.show` edits the
  thing's messages, sends parts that no longer fit, deletes the extra ones, adds the update time, and sends
  the message again at the bottom when it is no longer the newest.
- **CNV-5** `Channel.listened` gives only messages from allowed chats. It says a refusal once and gives
  nothing. `claim` lets only one process hold a channel's lock.
- **CNV-6** `ConsoleChannel` prints a thing's message as it grows: its title and each settled line once, as they come.
  The Tinkering line (what goes on now, **MSG-4**) and the lines under it stay out of the print. On a terminal with
  colour, they show above the prompt as one live block, the lines under the Tinkering line dim and indented, all redrawn
  in place; otherwise what goes on now prints as a line of its own each time it changes. When the thing is done, the
  live block clears and only the lines not yet printed follow; a message taken out clears its live block too.
  `/exit` or end of input closes it at once, asking nothing: the terminal reads it itself, and Tinker can be started
  again there. However Tinker ends, it leaves the terminal as it was before Tinker read it. A plain `exit` is a chat. On a terminal, the prompt reads through
  `LineEditor` (**MSG-9**), and up and down on it go through the lines typed before, the last
  1000 kept in the home's `prompt_history`, so they outlive a restart. Typing `/` there opens `CommandMenu` (**MSG-10**)
  under the prompt, narrowed as you type; up and down move in the menu while it is open. Piped input reads lines as
  before. `/model` or `/model calibrate` typed alone there prints the recipe (**MOD-28**), opens its select box on the
  prompt (**CLI-3**) and sends the command with the NAME chosen; a cancel sends nothing. When no model is in use as it
  starts, it does the same for `/model` at once, before the first line you type; when Ollama has no model to pick, it
  prints the recipe and that one is got with `ollama pull NAME` and then picked with `/model NAME`, and reads on.
  `/channel add`, typed there or asked for in words (**CNV-18**), runs in place as `tinker channel add` does, its
  questions (**CHN-2**) and the pairing yes (**CHN-4**) asked at the prompt; asked for in words, the channel it adds is
  then enabled and started as `channel start NAME` does (**CNV-9**). An error it ends with is said, and Tinker reads
  on. Once it reads, all that Tinker says (`say`, a chat's message too) prints through it, above the prompt, and `live`
  draws in that same live block, its star turning and its glow moving on their own about eight times a second. While the
  terminal is a job's asker (**CNV-9**), the job's progress shows there and the status that says what Tinker works on
  is left out of the terminal; otherwise the terminal prints the status as the chats show it. A job's live line counts
  from when the job began (its tracker's `started`, less the time of earlier runs), so a Tinker opened later shows the
  same time. On a terminal with colour, the live block, the rule and the prompt follow what Tinker printed, as in Claude
  Code, and are never pinned to the screen's last row: they start right under the banner, and each line Tinker prints
  goes in right above the block and pushes the block, the rule and the prompt down a row. Once the prompt is on the last
  row, the lines above scroll up instead and older lines go to the scrollback. When the block grows or shrinks, the rule
  and the prompt move down or up with it. A message of any height prints above the block in pieces that fit, and the
  line you send shows again there after the prompt it was typed at; the prompt line, what you type on it and the menu under it are drawn again after each
  print, with the cursor where it was. When the window is resized, the block and the rule are drawn again at the new
  size right away, still right above the prompt and with what Tinker printed right above them, and they never spill onto
  the prompt row. The conversation opens in a framed banner that names Tinker, the model in use, the embedding model
  (`embedding NAME`, or `embedding none` when none is set), the projects folder and the chats it listens on (each with its state, **CHN-11**), each on a line of
  its own; each chat opens with the same lines as a message of its own (the first in bold, the last in italics), kept by
  `clear chat` as the status is. When a message changes what the banner says (`model NAME` picks another model), the
  chats are cleared as `clear chat` does, the terminal's screen and scrollback are wiped, and the banner is drawn and
  sent anew, with the status below it. It draws a rule over the prompt, shows each line you send again highlighted, and
  marks each message it sends with a steel blue `●`. Piped input draws no rule and shows no line again; with `NO_COLOR`
  or no terminal, none of that is drawn.
- **CNV-7** `Desk.run` claims each chat channel. When another Tinker holds one, it stops if there is no terminal, and
  otherwise leaves that chat out. As each chat starts, what the last Tinker left in it is cleared as `clear chat` does,
  its banner from before is taken out, and the banner (**CNV-6**) is sent before the status. The terminal never waits on
  a chat: each chat starts in its own thread, and what Tinker does every few seconds while it listens (collecting the
  messages whose time is up, saying the status, taking up an exercise that runs, starting the queue's head when it
  holds the runner, **JOB-9**) runs in a thread of its own, from the
  start, so the terminal reads at once and `/exit` or Ctrl-C ends Tinker at once. Tinker tells and never waits as it
  ends: it hands its last status (`not listening`) and the question to stop, to be taken out, to a sender that runs on
  its own (`tinker channel goodbye`, left out of the usage), and exits; the sender clears each chat as `clear chat` does
  (the history keeps every message), posts the status and takes the question out, and what happens to them is the chat's
  matter, not Tinker's. Once Tinker ends (`/exit` or Ctrl-C), it posts no status of its own: the goodbye's is the last,
  waiting for a status being posted to be done before it is handed on. Each chat has one status message: what Tinker
  works on (a job's title), never how far it got. Every time the status changes (Tinker starts listening, a job starts,
  waits for the person, ends, Tinker ends: `not listening`), the one before is taken out and the new one is sent at the
  bottom, with the message of the job that runs moved below it in its asker's chat. A job says its status at once as it
  starts, before its own message, and the status before it comes back at once as it ends. While it listens it collects
  the messages whose time is up, every `EXPIRED_MESSAGES_SWEEP_SECONDS` seconds.
- **CNV-8** `/start` (what a chat app sends when a person first opens the bot) is answered with a welcome and
  a short, tldr-style guide for beginners in plain words: what Tinker does, then what to send, grouped by what
  a person does (build something, their projects, ask anything, while it works), each with one line on what
  it does, and `/help`. It is never taken as a chat or a command.
- **CNV-9** `Desk.answer` handles a command in one place: its own handler when the conversation has one
  (`Desk.handlers`, by command name), and otherwise by its action in the table (**CMD-1**): one that deletes asks first,
  a `job` starts a task, a `terminal` one says to run it in a terminal, and the rest run as `tinker`. Such a run gets
  120 s, and `read`, whose model reads each image, 600 s; one that does not finish in time is stopped and answered
  `⏱ /COMMAND took over N s and was stopped`, and the conversation goes on listening. On the terminal, a
  `terminal` one runs there instead: `channel add` as **CNV-6** says, `channel remove` as a deletion, and
  `channel start [NAME]`, as `channel enable NAME` does once it is done, listens on each enabled channel (or the one
  named) not yet listened to, checked (**CHN-4**) and claimed as **CNV-7** says, its chat started there, and the banner
  drawn and sent anew. In a chat, a channel asked for in words is answered that channels are set up from the terminal
  (its token would land in the chat's history, **CHN-8**, and pairing needs the terminal, **CHN-4**). While a command is
  answered, a chat shows its typing sign (`Channel.waiting`) and the terminal's live line says it runs, unless a job's
  progress holds that line; each goes when the answer comes. `task WHAT` starts a task, and a bare `task` gets its
  usage. A run that starts a cycle is given `--confirm`, so its plan waits for the person. `status` alone gives what
  runs, read from the queue in every chat (`working on <head> · N queued`, idle when it is empty; `status @PROJECT` is
  that project's status, **CLI-3**). `stop`, `stop #N` and `resume [#N]` act on jobs (**JOB-7**). A command that deletes
  shows what it deletes and waits for `/confirm` (**SET-8**), but `clear chat`, which deletes no record (the history
  keeps it), is done at once. `/exit` in a chat asks first, as Tinker cannot be started again from there (the terminal's
  closes at once, **CNV-6**); the person's `/exit` and `/confirm` are taken out at once, and the question as Tinker ends
  (its status says it no longer listens). `/reboot`, at the terminal or in a chat, is done at once, asking nothing, as
  Tinker comes back by itself: Tinker ends as `/exit` does but hands no goodbye, and its process is replaced by a fresh
  `tinker` with the same arguments, so code changed since it started takes effect; jobs go on (**JOB-9**), and the fresh
  Tinker clears each chat and sends its banner as it starts (**CNV-7**). The preview of a deletion is what `tinker`
  printed (its stdout); a preview that fails (an unknown number: `No reading #15`) is the answer, and nothing waits for
  `/confirm`. The plan that waits is kept without the lines on what to send next: the chat never filters `tinker`'s
  text. The conversation that sends a command that starts or goes on with a job (a `job` command, `/confirm`, `/amend`,
  `rename`, `resume`, `exercise LANGUAGE`) is that step's asker: only it sees the job's progress, its ending and the
  plan that waits; every other conversation, another chat on the same channel too, sees only the status.
- **CNV-10** Each chat has at most one question that waits for the person (a deletion, a chat's `/exit`, an
  instruction's proposal, words a command needs), kept in one place by channel and chat:
  what its answer runs and what a cancel says. `Desk.settle` runs what waits for a `/confirm`. A yes or no in
  words answers it too: a message whose words, lowercased and without punctuation, are one of `CONFIRM_WORDS`
  (`yes`, `y`, `ok`, `okay`, `sure`, `yep`, `yeah`, `go ahead`, `do it`) is `/confirm`, and one of `CANCEL_WORDS`
  (`no`, `n`, `nope`, `cancel`, `dont`) is `/cancel`, so a yes runs the line and is never answered by the chat
  model; with no question waiting such a message is a plain one, and a question waiting for words (**CNV-11**)
  takes it as its words. Neither a dream nor any job cancels or answers a
  waiting question: it waits however long the person takes. Any other message
  cancels it and says so at once, before that message is answered; a question with nothing to say on a cancel
  (words a command needs) is dropped quietly. A new question for a chat whose question still waits replaces it,
  cancelling the old one the same way (a proposal shows `🚫 Not run: a newer question replaced it`). An instruction's proposal is the exception: any other message is
  first read as a follow-up (**INS-2**), which confirms, cancels, amends or leaves it. The plan that waits is not such a question: every chat and
  the terminal share it and can answer it, though only its asker sees it; the others see the status that says it waits.
  `decide` builds or changes the plan that waits. For a new project, its first `confirm` asks for the folder's name.
- **CNV-11** A command that needs words, sent alone (as a chat app's menu sends it: `/fix`), asks for them (`ask_for`:
  what it does, what to send, an example) and takes the next message without a `/` as them (`fix MESSAGE`), even one
  that starts with a command's name. A command instead (sent with its `/`, as a file sent to read is) drops the
  question, and so does a new request: a message that is a said phrase (**CNV-3**) or matches a confirmed route
  (**RTE-4**), which is then taken as usual. A command whose words are optional (`status`) runs at once. `/model` and `/model calibrate` sent alone on a
  channel with buttons (Telegram) ask with `choose(chat, question, names)` instead: a button with the name of each model
  its select box (**CLI-3**) offers, the question holding the recipe and the rows (**MOD-27**, **MOD-28**); the next
  message (a tap sends the name) is the NAME, as above. With none to show, or on a channel without buttons, they run at
  once and list the models. A command asked for in words (**CNV-18**) whose required words the person did not give asks
  for them the same way: the model never invents them, and a line it filled that still holds the command's
  placeholder (an uppercase word of its usage, such as `BUG` in `/fix BUG`, or `[@PROJECT]`) is taken as the
  command sent alone: it asks at once, with no yes asked first.
- **CNV-12** A glance (a command of kind `glance`, **CMD-1**) is answered with `glance`: the person's message goes at
  once, the answer in `GLANCE_KEPT_SECONDS`. A glance asked for in words (**CNV-18**) is answered in words instead: its
  output is turned into a short answer to what was asked, written in the channel's style (**CNV-18**); that call gets
  the command's `what` (**CMD-1**) with the output (its last `CHAT_COMMAND_OUTPUT_READ_CHARS`, cut back to a line
  start, never mid-word), keeps the output's numbers as written, and for a view of Tinker itself (`dream self`, **REF-7**) it
  writes as Tinker speaking of itself (`I`, never `you` or `your data`). `history [PAGE | #N]` lists the things shown by page
  ([State](#state)), with what was asked for each, or shows thing N again. `clear chat` (or `clear` alone) clears only where
  it was sent: from a chat it takes every message out of that chat but the status, leaving the other chats and the
  terminal as they are, and says so in a note that goes in `DONE_NOTE_KEPT_SECONDS`; from the terminal it wipes the
  terminal down to the banner and the status (or the running job's live line), with the rule and prompt kept below,
  leaving the chats as they are and saying nothing more. `clear history` is `tinker clear history`
  (**SET-9**): once confirmed, it forgets the history, clears the chat as `clear chat` does, and leaves nothing in the
  history, not even what it said.
- **CNV-13** `Desk.follow` follows a task by its tracker: its run ID, its folder (the title is named after it),
  and a plan that waits. Once the task ends, it reads the task's last state from its job.
- **CNV-14** `Desk.running_now()` lists the trackers of the jobs in the queue, in its order (**JOB-8**): the
  head as the conversation's own task shows it while that task runs here, every other job from its saved
  progress.
- **CNV-15** `Progress(snapshot)` shows a run's tracker: its title with its job (`(Job #N)`, so the person can
  stop it at once), its steps done, the step it is on as the Tinkering line (**MSG-4**, its star one frame
  further each edit), what the model writes now, the passing
  spec points and the latest line (`text`); a one-line `brief`; how long it took (`took`); and its `ending`: the
  end's headline, details and next commands, or the plan that waits with its criteria and what to send next.
- **CNV-16** `Reporter` shows one run's tracker in one message in its asker's chat. It reads the tracker every
  `PROGRESS_EDIT_SECONDS` seconds (about 1–2) and edits the message when a line changed; when only the time or the
  tokens changed, it edits at most every `CLOCK_ONLY_EDIT_SECONDS` seconds. It ends with the run's ending (with its
  `text`: a research's answer). A command that keeps no tracker shows its latest printed line, and ends with its title
  and that line, without the Tinkering line or its clock. Indented lines printed right after a line count as part of it,
  so a multi-line message shows whole.
- **CNV-17** A task run from a command line (`Attached`) reports to that terminal only; the chats see the
  status that says it works in a terminal. Stopped or pushed back
  (**JOB-1**), its last state is shown once it ends.
- **CNV-18** The chat asks the model only through the quick call (**MOD-23**); `Talk` and `Shell`
  read a JSON answer with `Reply.json()` (**PRM-2**), and take one that cannot be read as `{}`. `reply` sends
  the chat's thread (**REM-11**) and the current message only, and it says plainly when no model is in use or the model
  failed. Each prompt holds only what its message needs. The channel's class picks how replies are written
  (`STYLE`): a Telegram chat is read on a phone (brief, short lines), the console is a terminal; both render
  Markdown, with one emoji at most, and only when it says something. Tinker acts on what the person asks rather than saying what to type, in steps.
  First the learned routes are asked, with no model (**RTE-4**); a match gives the lines and no route or fill call is
  made. Only on a miss, or when they are unsure, a route call (`CHAT_ROUTE_SYSTEM`, think `off`, temperature 0, a
  short reply) gets only the message, the index and the open readings, never the thread: the commands a chat
  offers, grouped as in `help`, each with what it is for, from its `what`
  (`/skill — learn a shell command, alias, script or program as a skill, and list or forget the skills`; `/learn —
  learn a language or a domain`), then `/skill learn NAME PURPOSE — learn a tool on this computer that is not a
  skill below, to use it`, and the skills, one line
  each (`/skill NAME — purpose`, **SKL-1**; a skill of several forms gives each form's purpose, `; ` between
  them), only when there are some; then, after the index, a line `open: #N Title (kind, path)` for each reading
  the chat is inside (**CNV-25**), path the file the reading keeps, else its source. Its rules are few and plain,
  fit for a small model: a message asking Tinker to do, make or change something on this computer or with an
  open reading is the command that does it, else `/instruct`; one that wants only words (knowledge, what an open
  reading says, how to do something away from this computer) is `/answer`; an open reading is already read, so a
  question about it, or a summary or explanation of it, is `/answer`, never `/read`; a request too vague to act
  on, naming no particular file, folder, program or setting, is `/answer`, so Tinker asks what is meant. Only while
  the chat is inside a reading, one example follows the rules: with a reading open, "make a collage of these" is
  `/instruct`. It replies with only the command names, one per line, or with `/answer` alone, never both, and a reply line that
  names several commands (`/skill mgen … /instruct …`) names each of them. The words-only reply is the
  command-shaped `/answer`, never a bare word: offered a bare `none`, a small model replies it to every message. A routed `/instruct MESSAGE` enters the
  instruction like a typed one, and its proposal is the guess (**INS-2**): a `/cancel` of that first proposal
  shows `🚫 Not run` and leaves the instruction, and nothing more is said about the message: no answer in
  words follows. A message read as `new` (**INS-2**) while that first proposal waits drops it quietly (no `🚫 Not run`), leaves the
  instruction, is a no for the route (**RTE-7**), and is then taken as a new chat message; one read as `amend` stays
  in the instruction and is proposed again, and is no no for the route. A first proposal that gives no line
  (**INS-2**) leaves the instruction as `new` does, so the next message is routed, not taken as an amend. A line names the command (or
  skill) its leading words name, with or without `/`; words after the name are ignored (`skill learn mgen` names
  `/skill`, `runs` names `/runs`). The route reply is read at its edge, so a reply that reasons first and decides last is
  read by its decision: its command lines are those (backticks stripped) that start with `/` or whose first word
  names a command or skill, and it is read as its leading command lines when its first line is one, else as its
  last command line. A reply with no command line, or with a read line that names none (`/answer`), is read as
  `none`. With `none` inside a reading, **CNV-25** answers from its passages; outside, the answer call (`CHAT_SYSTEM`) holds the style and the live state only when there is some: what
  runs now and the plan that waits, and no commands but `/instruct`: it says this reply is words only and that
  Tinker runs things through `/instruct` or a task, each asking first, so the answer never claims an action and
  never gives shell commands to run, and, when the message wants something done or looked up now, offers
  `/instruct` for it without inventing its syntax, as the
  prompt's last rule, and that the answer never claims to have remembered, noted or updated anything (only a dream changes
  memory); a plain question is answered there, at the message's
  level (**RVW-3**). When it thinks, its `num_predict` is the reply budget plus a thinking budget; an empty
  answer after a stop at length is asked once more without thinking, and an answer cut off at length is shown
  but kept as no episode (**REM-1**). A named command that takes no
  words runs at once, and a named `/instruct` runs at once as `/instruct MESSAGE`, the message as sent, but when
  `/skill` is named too (a route line `skill NAME …` or a learned skill's own name names `/skill`): then only `/skill` is filled, and a `/skill learn NAME [PURPOSE]` line it gives is a
  learn-and-use plan, `/instruct MESSAGE`, the use, being held; a plan's learn with no PURPOSE takes MESSAGE as its
  purpose (**SKL-2**), so the skill is learned for that use, the plan's learn carries the open readings' paths
  (**CNV-25**) as `--files` (**SKL-2**), and a `/skill NAME …` line it gives for a NAME it
  learns is left out, as the held use is that use. A plan is proposed once (**RTE-6**), and one yes runs
  the learn (a job, **SKL-2**) and then the use with no question more: a learn that stores the skill fills the use
  against it and runs the reply's `/skill NAME …` lines at once; with none left, `/instruct MESSAGE` runs, its line
  proposed as a typed one's is (**INS-2**). The held use belongs to the chat, one per chat: first to its waiting
  proposal, then to the learn's job. It is released with `⚠️ Not done: MESSAGE` when the proposal is cancelled or
  replaced (**CNV-10**), when the learn fails or stores nothing, and when its job is removed; a message that amends
  the proposal (**RTE-6**) drops it quietly, since the re-route takes the message again and holds the use anew when
  it again gives a plan; otherwise a
  fill call (`CHAT_FILL_SYSTEM`, think `off`, temperature 0) gets the thread and the message, each named
  command's synopses and descriptions, and only the state those commands use: the channels and whether
  Tinker listens on each for `channel`, the model in use for `model`, what runs and waits for the job
  commands, the plan that waits for `confirm`, `amend` and `rename`, and the known projects (`@ID`, folder,
  task) for a command taking `@PROJECT`, and for a skill named each of its forms: its purpose, a sample use
  (`/skill NAME:N` and its slots' samples in order, each shell-quoted, in place of `WORDS`), its template and
  slots; and, when the chat is inside readings, their `open:` lines as the route call has them, so a line can
  give a reading's path as a value. It replies with only the command lines, options filled from the
  person's words (`/clear chat` for `wipe the chat`, `/channel add --kind telegram --name jarvis` for `add a
  telegram channel called jarvis`); for what a `system` check tells (**SYS-1**), only that check's line
  (`/system battery` for `am I charged?`); one command per line when several are asked for (`/system time`
  and `/system date` for `time and date`); `/skill learn mgen "generate an image from text"` alone for `I have an
  alias mgen, use it to generate images from now on`, `/skill mgen "a shark"` for `generate an image of a shark`
  once mgen is a skill (two separate examples, never one reply of both lines), `/help skill` for `how do I learn
  a skill?`; a skill's line names the form that does what the message asks and gives one value for each of its
  slots, in the slots' order, a slot the person's words do not fill taking its sample, and a value of several
  words is quoted; when no form of the skill can take what the message gives or asks for (images for a form whose
  only slot is a prompt), the reply is `/skill learn NAME PURPOSE` alone, PURPOSE what the message needs of it,
  a rule its prompt states and the code never decides. Words a
  command requires that the person did not give are asked for (**CNV-11**), never invented; a request that
  could mean two things gets one question back, and one that is fairly clear is acted on at once. A fill reply
  keeps only its lines that start with `/` and that `command_of` gives a command (or skill) for that the route
  call named, a skill's line counting as `/skill`; any other line is dropped, except that a `/skill learn NAME
  PURPOSE` line for a stored skill NAME is kept, alone, even when the route call named no `/skill`, as the fill
  found that no form serves; a reply left with no line runs the
  route call's lines as it gave them instead, each with `/` added when it has none. The lines kept are then checked
  against what Tinker knows, with no model, before any is proposed: a line still holding a synopsis placeholder (an
  upper-case word of the command's synopsis, such as NAME or PURPOSE, or a `[…]` part) gives no line, and the
  command's required words are asked for (**CNV-11**); a `/skill NAME …` line of a stored skill (**SKL-1**) is the
  use itself, and nothing is held; a `/skill NAME …` line whose NAME is no stored skill but one **SKL-2** finds (taught,
  the shell's, or a program on `PATH`) becomes the learn-and-use plan `/skill learn NAME` with `/instruct MESSAGE`
  held, as when the route names `/skill` and `/instruct`, and so does a `/skill learn NAME PURPOSE` line for a
  stored skill NAME, whose learn adds a form (**SKL-2**) that the held use then fills. A reply whose every line, with or without backticks, is one that `command_of`
  gives a command for, other than `confirm` (only the person answers what waits), is not shown, and neither is a
  glance's line inside a sentence; such a line runs without `--yes`, which only the person gives. A glance's line, a line
  from a confirmed route and a deletion's line run at once, in turn: a deletion still asks first (**SET-8**) and a
  build still waits at its plan (**CNV-9**); any other line, from the model or a candidate route, is proposed first
  (**RTE-6**). A glance asked for this way is answered in words (**CNV-12**), with one more model
  call over its output; any other command asked for in words ends with a short answer saying what was done
  (`✅ jarvis added`). Any other reply is shown.
- **CNV-19** A chat or a command line is a job at the front (**JOB-1**, **JOB-8**); while it pushes back the
  job that ran (`Talk.pausing_jobs`), its note says which job that is, and that it goes on once they have
  their answer. Behind a head that holds the memory (**JOB-8**) the answer waits until its job is the head
  (looking every `QUEUE_LOOK_SECONDS`), and the note says so instead: "⏳ Waiting for TOOL (#N), which needs the
  memory; I'll answer when it's done". The answering itself is no job that runs: neither the note, the status
  nor the model names it.
- **CNV-20** `Shell` serves an instruction: `propose` gives one command line from its thread (**INS-2**),
  checked before it is shown (**INS-3**); `take` hands the proposal over once; `run` starts it (**INS-4**); and
  `folded` shows a run's exit code and output.
- **CNV-21** `run [@PROJECT] ARGS [<<< INPUT]` runs a built project the way a person runs it: its run command,
  in its folder and environment, with the arguments quoted and the input given after `<<<`. The project is the
  one named, else the one built last. With no project built, or one with no run command, it says so.
- **CNV-22** `one_shot` says one of the conversation's commands once, in the terminal (`tinker chat`, `run`,
  `history`). `chat` needs words after it and is a job (**JOB-1**).
- **CNV-23** `knowledge graph` in a conversation makes the page (`tinker knowledge graph`) and sends it with
  `send_file`, what tinker printed as its caption; `memory graph` and `dream graph` send `memory.html` the same
  way (**DRM-9**). The terminal opens the file in the browser and says where it is; a channel that cannot send
  files sends the caption with the file's path.
- **CNV-24** `/fresh` asks the model again what this chat last asked (its last chat episode's message), with no
  answer memory looked up (**REM-12**); with no question yet, it says so. A reply from memory ends with a hint
  to send `/fresh`; on a channel with buttons (Telegram) it also gets a "🔄 Fresh answer" button whose tap
  sends `/fresh`; an edit of that reply keeps the button. The dream then updates the old answer memory with the
  new answer.
- **CNV-25** A chat is in at most one mode at a time, inside a reading, in the interview (**INT-1**), inside a
  job or inside an instruction: entering one leaves the other, and `/leave` leaves any. `/jobs #N` enters job #N while it is in the queue:
  one message shows its view (**JOB-6**) and is edited every `PROGRESS_EDIT_SECONDS` seconds while what it printed
  grows, so the job runs in front of the person; a plain message and a `/command` are answered as outside. When
  the job leaves the queue its message shows its last lines and how it ended, and the chat leaves the job; a job
  whose record is gone meanwhile shows `#N gone Title`. A job not in the queue is not entered: its view is shown once. The terminal's prompt is `⚙️ #N Title ›` while
  inside; on a channel with buttons the job's message gets a "⚙️ Leave #N" button whose tap sends `/leave`. A chat is inside a reading once it keeps one (`read FILE|URL`, a file dropped or sent, **CNV-26**,
  **CHN-9**) or the person sends `read #N`; a file already on the reading list (the same contents under another
  name) enters the reading kept from it. A reading kept with no chapters is not entered. A `read` of several
  sources (an album) enters every one kept with chapters at once, and the chat is inside them together until it
  leaves or one is deleted. Entering says so in
  one line with how to leave. The open readings are context, not a mode of their own: inside, a plain message takes
  the chat's usual route (**CNV-18**), the readings given to the route, fill and instruct calls as `open:` lines, so a
  request to do something with them (`make a collage of these`) names the command that does it with their paths.
  A message read as `none` is answered in one model call from those readings' passages
  most about it (**RDG-13**), with each image among them when the model sees (**MOD-23**), and no answer memory is
  looked up or kept for it (**REM-12**). A `/command` still runs. `/leave` leaves it,
  and so does entering another or deleting it (**RDG-15**). The terminal's prompt is `📕 #N Title ›` while
  inside; on a channel with buttons (Telegram) each answer inside gets a "📕 Leave #N" button whose tap sends
  `/leave`, as **CNV-24**'s button does. Being inside is kept per chat while Tinker runs, and a restart leaves it.
  The fourth mode is inside an instruction (**INS-1**): a plain message there is its thread's next turn
  (**INS-2**), never read as a said command (`run it` is a turn, not `/dream run`), and a `/command` still runs. The terminal's prompt is `🛠 #N Title ›` while inside; on a channel
  with buttons each proposal gets a "✅ Run" button whose tap sends `/confirm` and a "🚪 Leave" button whose tap
  sends `/leave`. Only the person changes the mode: a `/command` the model names answering a message sent
  before the chat's mode changed is not run.
- **CNV-26** A terminal message that is the path of an existing file (quoted, or with its spaces
  backslash-escaped, as a file dropped on the terminal gives it) is `read PATH`. A path followed by words keeps
  the file, enters it (**CNV-25**) and answers the words inside it.

## chat.channels (CHN)

The chat plugin: Telegram, and `tinker channel`.

- **CHN-1** `Channels` keeps each channel's settings in the home's `channels`, and its secrets apart in
  `channel_secrets`. The database is kept readable by its owner only: a file found readable by others is made
  private when it is opened. `make(name)` builds the channel of its kind, and an unknown name or kind ends with
  `SystemExit`. `enabled()` gives nothing when `TINKER_CHANNELS=off`.
- **CHN-2** `ChannelCommand.run` lists by default and rejects an unknown action. `list` shows each channel and its
  chats. `add` (from options `--kind`, `--name`, `--token` and `--chat`, or questions) checks the name, refuses a name
  taken, checks the token, and saves the channel disabled. `remove` drops the settings and the secrets, as a deletion
  (**SET-8**). `enable` and `disable` switch a channel.
- **CHN-3** `ask` gives the default when there is no terminal, or ends with `SystemExit` when it has no default.
  `ChannelCommand.check` ends with `SystemExit` on a refusal, and tries a dropped network again up to
  `FIRST_CALL_TRIES` times.
- **CHN-4** `pair` serves the chat whose sender says yes at the terminal. `start` needs an enabled channel (or
  the one named), and checks each one before listening.
- **CHN-5** `TelegramChannel.call` POSTs form fields (`None` left out) to `/bot<token>/<method>`. It gives the
  result of an ok answer, and a refusal is a `ChannelError`. A dropped connection is tried once more, and then
  it is an `OSError`. Too many requests (429) is waited out for the `retry_after` seconds Telegram gives, up to
  3 times, and then it is a `ChannelError`.
- **CHN-6** `receive` gives the text messages (and a file sent, as **CHN-9** says) and moves the offset past
  every update. A network failure gives no messages. A tapped button takes the buttons off its message, so a
  choice made no longer shows them; a failure is ignored. `offer` lists every chat command in the bot's menu
  (`setMyCommands`, so typing `/` autofills them), each description cut to 256 characters; a failure is ignored.
- **CHN-7** `send` and `edit` post Telegram HTML, and fall back to plain text when the HTML is refused. An edit of
  unchanged text is harmless. A refused edit takes the message out and sends a new one in its place. `latest` tracks the
  newest message still in the chat. `ask_for(chat, question, hint)` sends the question with the reply box open
  (`force_reply`), the hint in it cut to 64 characters. `choose(chat, question, names)` sends the question with a
  keyboard of one button per name, one to a row, hidden after a tap (`one_time_keyboard`).
  `send_file(chat, path, caption)` posts `sendDocument` as `multipart/form-data`: the chat, the file under its name, and
  the caption as Telegram HTML (at most 1024 chars). A failure sends the caption alone. `send_photo(chat, path,
  caption)` does the same with `sendPhoto`, so the image shows in the chat; a refused photo is sent with
  `send_file`.
- **CHN-8** Every message of a chat served (Tinker's, and the person's) is kept in the ledger (**LED-1**); an
  edit moves its time on. `show` keeps the thing it shows, numbered, with the person's words it answers (their
  message within `ANSWER_WINDOW_SECONDS`). `glance` (**CNV-12**) also takes out the glance before it.
  `collect` takes out the messages whose time is up, and `clear` every message but the status. A message taken
  out without a network stays in the ledger; one Telegram refuses to take out is forgotten.
- **CHN-9** A document, a photo (its largest size), a voice message or an audio file sent in an allowed chat is
  downloaded into the home (`Home.reading_file`) and taken as `read PATH`: the link Telegram gives a bot holds
  its token, so it is never passed on. Its caption is a question, answered inside the reading once it is kept
  (**CNV-25**). A file over `TELEGRAM_MAX_DOWNLOAD_BYTES`, or one that cannot be downloaded, is said to the
  person, and nothing is read. A file from any other chat is ignored. The photos of an album (Telegram sends
  each as its own message with the same `media_group_id`) are taken together once a poll of `ALBUM_SECONDS`
  brings no more of them: each is downloaded as `photo-MESSAGE_ID.jpg`, so none overwrites another, and the
  album is one `read PATH...` (each path quoted) followed by its caption. In a group chat (**CHN-12**) the
  album is taken when its caption is addressed to Tinker.
- **CHN-10** Every connection to Telegram (`TelegramChannel.connection`), in this Tinker and in the goodbye it
  hands on, gives each of the host's addresses `CONNECT_SECONDS` to connect and `CONNECT_SECONDS` for the TLS
  handshake after it, in the order the system lists them, so an IPv6 route whose connect or handshake hangs
  falls to IPv4 within that time; once the handshake is done, the call's own wait applies to its answer.
  Once a call Telegram answers, the chat's later connections try addresses of that call's family first, so
  its connections keep to one family and its state (**CHN-11**) does not flip between IPv4 and IPv6.
- **CHN-11** A chat channel's `state` is `connecting…` until its first call to Telegram ends, then
  `connected (IPv4)` or `connected (IPv6)` (the family of the address it connected to) after a call Telegram
  answers, and `unreachable: REASON` after a call the network fails. The terminal's banner (**CNV-6**) and
  the banner each chat opens with name the chats only (`chats Telegram`). When a chat's state changes after
  the banner, the terminal prints `Telegram · STATE` as a line of its own, dimmed; the banner is not drawn
  again for it.
- **CHN-12** `receive` takes every message of a private chat. In a group chat it takes only a message addressed
  to Tinker, with the address taken off: one starting with `t` and a space (`t status`), one starting with the
  bot's `@handle`, a command naming the bot (`/status@handle`, taken as `/status`), or a reply to one of the
  bot's messages. A file sent there is taken only when its caption is addressed so; every other message is
  ignored, even when Tinker is an admin of the group.

## knowledge.library (KNW)

Lessons and proven knowledge, and what every kind of learning shares. Lessons, facts, findings and rules are
kept as principles (**PRI**); where a point below names them, it holds for principles.

- **KNW-1** `Library.slug`: "Test-driven development" gives `test-driven-development`, "C++" gives `cpp`, "C#"
  gives `csharp`, and "Python 3.14" gives `python-3-14` (at most 60 chars). `read(slug)` gives `None` for a
  topic that is missing or unreadable. `topics()` gives every readable topic.
- **KNW-2** A language has one identity, `language_key(name)`: its first word, without a version or what is
  in brackets ("Python 3.12" and "Python" give `python`, "JavaScript (Node.js)" gives `javascript`, "C++"
  gives `cpp`, and "C#" gives `csharp`). `Library.language(name)` finds a language learned under any version of
  its name. A language is learned and kept under its key, with its version apart. A language never seen starts
  empty.
- **KNW-3** `Library.items(topics)` gives one item per text, as `{topic, name, phase, text}`: the summary, the tools,
  what is installed, research findings, each fact with its confidence, and each principle scoped to the topic and not
  retired (**PRI-2**), with `kind` "principle", its `id`, its `when`, and its `prompt_text` as text. A broken topic is
  left out, with a note. `shown_in(item, phases)` sends machine items to the toolchain and config prompts, tools also to
  the tests prompt, findings to the spec and design prompts, a fact or principle to its own phase, and a principle of
  phase `any` to every prompt.
- **KNW-4** Lessons are principles (**PRI-2**). `known_lessons()` gives the principles not retired, scoped to the
  language's key or `any`, of a phase in `LESSON_PHASES` or `any`, each as a lesson
  `{id, phase, text, when, status, seen, helped, history}` (`text` its `prompt_text`, `when` its `when`, `seen` its
  evidence count). `add_lessons(new, confirmed)` applies deltas (**PRI-3**) with the run as evidence: a confirmed number
  strengthens that known lesson; a new lesson is an `add` (`do` its text, `when` "", its phase, scoped to the language's
  key or `any` by its scope), so one like a kept principle strengthens it instead; lessons are not embedded, so a run's
  chat model stays loaded. It skips a lesson with no text, an unknown phase, or one that names the project (`names`). It
  gives how many were new. `lessons(phases)` gives those of the phases or of phase `any`, the best evidenced first: the
  times seen plus the times helped. Proving or retiring a lesson (**KNW-7**, **KNW-9**) changes its principle.
- **KNW-5** Toolchain fixes. `known_fix` replays only a fix for exactly this failure, not tried yet. A replay
  that fails retires that fix at once. `remember_fix` keeps the last 20, one per failure. `similar_fix` needs a
  failure alike (**KNW-11**): words at least `TOOLCHAIN_HINT_SIMILARITY` or meaning at least `SAME_MEANING`. `remember_toolchain` keeps the toolchain without its
  `run` and `check`.
- **KNW-6** `missing_checks` names the language's learned tools that check code and the toolchain that worked
  does not run: a type checker it never names, a linter or formatter where it has no command.
  `toolchain_title` asks to add them. `unavailable_tools` names the learned tools not installed here that the
  toolchain neither installs nor runs, and that are not to be added.
- **KNW-7** Every lesson (a principle, **PRI-5**) and every learned fact or finding has an ID and a status, `candidate`
  or `proven`. `prove(used)` makes the used candidates proven, lessons and topic principles among them, and copies the
  used web facts into the language's knowledge as proven facts. `disprove(used, phases)` retires every used item shown
  in those phases' prompts, whether it was proven or not. `facts(phases)` gives the language's proven facts for the
  prompts of those phases.
- **KNW-8** `Knowledge(language, run)` records each item's history as `{event, run, at}`, the last
  `EVENTS_KEPT_PER_ITEM`: a new lesson or fix is `born`, a lesson seen again is `confirmed`, every item a
  succeeding cycle used `helped` (counted in `helped`, proven before or not), a retired one `failed`, and one
  taught and checked `taught` (**TCH-7**). A lesson's events live in its principle's history. A replayed fix
  that works `helped`.
- **KNW-9** A retired principle stays in the store with status `retired`, its reason on its `failed` event.
  A retired fact, finding or fix leaves the list it was among for the `retired` list beside it, with status
  `retired`, its `reason` and the run. That list keeps the last
  `RETIRED_KEPT_PER_LIST`. Nothing retired is shown in a prompt.
- **KNW-10** `Embeddings` keeps each text's vector by its key, per embedding model, in the home database. Only missing
  texts are asked for, in batches of `TEXTS_PER_REQUEST`, keeping the model loaded for `EMBED_KEEP_ALIVE` and in
  `Ollama.embedders`. A wrong reply gives `None`, and `failed` says why. With `prune`, it keeps only the texts asked
  for. `cosine` is the cosine similarity, and 0 for a zero vector.
- **KNW-11** `Retriever.by_words` ranks the texts that hold the query's words with BM25, best first. `rank`
  fuses the word and meaning rankings and gives every index: the ones neither finds come last. When embeddings
  fail, the meaning search is turned off for the rest of the run. `Likeness(embeddings)` finds two texts alike when
  their word similarity reaches a word threshold or, with an embedding model set, their cosine reaches a meaning
  threshold. It asks for vectors without storing them; when embeddings fail, words alone decide for the rest of the run, with
  one warning.
- **KNW-12** `Learner.safe_commands` drops a command with a shell operator, a command that changes something,
  and an unsafe command.
- **KNW-13** `Learner.read_facts` keeps facts of a known phase, cut to `MAX_FACT_CHARS`, at most
  `FACTS_PER_CHUNK`. `add_facts` keeps a repeated fact once and adds the other page to its `also`.
  `relevant_chunks` gives the page's first chunk and then the ones best matching what is wanted (**KNW-11**),
  in page order. Facts about unreleased versions are dropped.
- **KNW-14** `look_at_machine(commands)` runs each command in an empty temporary folder and keeps its first
  line and version. A failing command means the tool is not installed.
- **KNW-15** `Researcher.read_frame` and `read_analysis` keep only well-formed questions, findings that cite
  known facts, contradictions of at least two facts, and gaps and checks within their limits. An analysis with
  no finding is a `ValueError`. A frame with no name takes the topic as asked.
- **KNW-16** `Researcher.cross_check` folds repeats (alike, **KNW-11**: words or meaning at least
  `REPEAT_CLAIM_SIMILARITY`) and adds support from other sites when the numbers agree.
  When they disagree, it returns the pair. `supported(stated, cited)` never rates a finding above what its
  facts allow: high only when at least half the cited facts are corroborated and none is disputed. `entry`
  sets each fact's confidence to disputed, corroborated or single.
- **KNW-17** `Researcher.research(topic)` frames the topic as questions, reads pages for each, cross-checks and analyses
  the facts, searches the gaps and checks in one more round, and keeps the topic as research: its questions, findings,
  contradictions, open gaps, and facts with their sources and confidence. The last round's analysis asks for no checks,
  since no round follows. A research induces no principles. An analysis is usable with findings or gaps: one with only
  gaps says the facts answer nothing and searches again. The first round searches the topic's name alone on `wikipedia`
  and `wikibooks` (its own article) before the frame's searches; its facts answer no question, and a check of one
  searches for none. A research reads its pages with `RESEARCH_FACTS_SYSTEM`, which keeps what its questions ask
  (definitions, key terms, how it is done, numbers, limits and standards, what is changing); a learn reads with
  `FACTS_SYSTEM`. Each excerpt a research reads is at most `RESEARCH_EXCERPT_CHARS` characters (16000, a page's
  `relevant_chunks` of that size); a learn's fills the model's room for the prompt. A round that gives no fact goes on:
  the next round searches each question as written on every engine. A research says it found nothing only when every
  round gave no fact.
- **KNW-18** `Library.save` gives each research finding `cites`: the IDs of the facts it cites by number, so
  the link holds when a fact is retired.
- **KNW-19** A topic's playbook is its principles (**PRI**): nothing condenses facts into rules. What a learn finds a
  new project declares to get the newest version is a principle for every program (`when` ""). Learning a topic again
  changes its principles only by deltas (**PRI-3**): a principle the new passages contradict counts it, and nothing is
  retired for not being found again.
- **KNW-20** `Item(kind, id, topic)` names one knowledge item: a lesson (`lesson`) or a language's proven fact
  (`known`), with no topic; a toolchain fix (`fix`: its topic the language, its ID the failure); and a topic's
  `fact`, `finding` or `rule` (its topic the slug). `key` gives it as text, `kind:id` or `kind:topic:id`, and
  `Item.of(key)` reads that back (a failure may hold `:`). A run's used items, the graph's node IDs and
  teaching name items only this way. `retire(item, language, reason, run)` retires it from its own store: a
  lesson from the language's lessons or else any language's, a proven fact or fix from the language's, a
  topic's item from its topic; it says whether it was there.
- **KNW-21** `Researcher.answer(entry)` gives a research as text: its findings by question, each with its confidence
  and the pages of the facts it cites as `[n]`, then those pages as numbered sources. A research with no finding
  says so.
- **KNW-22** `Learner.web_pages(searches)` runs the searches at once (`Internet.search_all`), takes the results in turn,
  each page once, at most `TEACH_PAGES`, and fetches them in one `Internet.fetch`; a research round searches and fetches
  its pages the same way, all at once, skipping a result whose title and snippet score at most `learn_cutoff` against
  the topic and the search's question, or hold too few of the topic's own words (as **LRN-4**), at most
  `RESEARCH_PAGES_PER_ROUND` (6, then 4) pages. A page the web could not read stands on its search snippet. Each page
  keeps its `relevant_chunks` for the searches (**KNW-13**), up to `TEACH_PAGE_CHARS`. A page with no text is left out.
  Two addresses are one page when they differ only in scheme (`http`/`https`), a leading `www.`, the host's case or a
  trailing `/`; the first one found is kept.
- **KNW-23** Every prompt that writes searches (a research's frame, gaps and checks, a learn plan's follow-ups, and a
  teaching's checks) writes each as `{query, engines, count}` (**WEB-3**), and says what each engine is good for:
  `mwmbl` the whole web, plain keywords only; `wikipedia` overviews; `wikibooks` tutorials and manuals. A query is short
  and never names an engine. Where code alone has a need (a learn's version and tool documentation searches),
  `SearchPlanner.plan(need, count, values)` turns it into searches with one quick call (**MOD-23**, no thinking) under
  that prompt, then fills the need's placeholders (`{topic}`, `{name}`, `{version}`) from `values`. With no quick model,
  a failed call or a reply with no search, the plan is the filled need as one search to every engine.
- **KNW-24** `SearchPlanner` keeps each plan in the home's `search plans`, keyed by its need before filling,
  lowercased with spaces collapsed, and plans a need found there with no call, so one plan serves every topic.
  A fallback plan is not kept. Plans stay until `tinker clear searches`.

## knowledge.principles (PRI)

What every learning keeps: patterns found in what Tinker read or did, as principles in one store.

- **PRI-1** A `Principle` is `{id, when, do, because, exceptions, scope, phase, evidence, helped, harmed, status,
  history}`: when it applies (`when`, "" for always), what to do or expect (`do`), why (`because`), when it does
  not hold (`exceptions`), its scope (`any`, a language's key, a topic's slug or a reading), its phase (one of
  `FACT_PHASES`, `book` or `any`), and what supports it (`evidence`: each a passage, page, run, check or "your
  preference", with where it came from). `prompt_text` gives it compact for prompts (`when → do; unless …`),
  `english` as a sentence ("When …, …, because …, unless …"). Both name no evidence.
- **PRI-2** `Principles` keeps every principle in one home store (**STO**), whatever learned it: a learn, a
  reading, a research, a run's lessons (**FIN**), a practice's reflect (**EXR-4**) and teaching (**TCH-7**). A
  principle may hold across topics: its scope is `any` and its evidence names each topic. Toolchains, fixes and
  commands are kept apart.
- **PRI-3** Principles change only by deltas, applied by code, never by rewriting them all: `add` (a new
  candidate, `born`), `strengthen(id, evidence)` (`confirmed`, adds the evidence), `contradict(id, evidence)`
  (`harmed` + 1, `contradicted`), `except(id, exception, evidence)` (adds the exception). A delta naming an
  unknown id, or an add with no `do` or no evidence, is dropped. An add like a kept principle in its scope
  (alike, **KNW-11**, on `when` and `do`: words `SAME_FACT_SIMILARITY` or meaning `SAME_MEANING`) strengthens that one instead.
  `merge(ids, when, do, because)` (**DRM-13**) adds a new principle with that wording, the union of their evidence
  and exceptions, their `helped` and `harmed` summed, proven when any of them was and else a candidate, and retires
  each old one "merged into <id>"; a merge naming fewer than two living ids of one scope, or with no `do`, is dropped.
- **PRI-4** `Inducer.induce(passages, scope)` makes one call (`INDUCE_SYSTEM`) with numbered passages (source
  text, never facts made from it) and, numbered after them, the kept principles of that scope most about the
  passages (**PRI-6**, at most `INDUCE_KNOWN_SHOWN`). The reply is a list of deltas, each citing the passages it
  rests on by number; a delta citing no given passage is dropped, and the cited passages become its evidence.
  `do` is cut to `MAX_FACT_CHARS`, `when` to `MAX_RULE_WHEN_CHARS`. A reply with no list is not usable.
  Passages without text are left out; with none left, it makes no call and changes nothing.
- **PRI-5** A principle is a candidate when added, and is proven, helped and retired as a lesson is (**KNW-7**,
  **KNW-8**, **KNW-9**). One with more `harmed` than evidence is retired, with the reason that it was
  contradicted. One no build shows (phase `book`) stays a candidate and is shown with its evidence; one from a
  research is proven or retired by the builds it is shown in, as any other.
- **PRI-6** A principle's `when` and `do` are embedded when it is added (**KNW-10**). `about(text, limit)` embeds
  only the text and ranks the principles not retired with `Retriever.rank` (**KNW-11**), best first.
  Build prompts (**SES-3**) show a principle scoped `any` or to the language as a lesson (**KNW-4**), and one
  scoped to a topic recall chose as a learned item of that topic (**KNW-3**, **PLN-1**).
- **PRI-7** `Item("principle", id)` names a principle (**KNW-20**), and `retire` retires it from the store. The
  graph shows each principle as a node of kind `principle`, its evidence as the node's sources (**GRF-1**).
- **PRI-8** Recalling for an ask or for memory (`Memory.about`, **TCH-1**) makes no embedding call, so the chat
  model stays loaded. It ranks the items by BM25 alone (**KNW-11** without embeddings), the items whose kind and
  language or topic the text names first; when the text names a topic, items of a topic it does not name are not
  shown. Inducing (**PRI-4**) still embeds.
- **PRI-9** The ask prompt (**TCH-2**) shows at most `ASK_ITEMS_SHOWN` (6) items, a principle as its
  `prompt_text`, each cut to `ASK_ITEM_CHARS` (240).

## knowledge.slots (SLT)

What learning a language or a tool must find out, as data, and each slot's passages.

- **SLT-1** Profiles are data. `PROFILES["language"]` is the slots installed, toolchain, fundamentals,
  this-version, limitations, best-use-cases and readiness; `PROFILES["tool"]` is installed, purpose,
  core-usage, this-version, pitfalls-and-limits, conventions, fit and readiness. Each `Slot` has an id, a
  question, a query hint, a passage count, a minimum, the section (fact phase) it fills and its source
  (`web`, `machine` for installed, `check` for readiness). `asked(plan, version)` is its question with the
  plan's hint; `search(plan, version)` is the plan's follow-up search for it, else its own query.
- **SLT-2** `Selector.select(slots, pool, plan, version)` gives each slot its passages from the one pool: its
  best `SLOT_CANDIDATE_PASSAGES` by the words of its question, the topic and the version are shortlisted, and
  only those are embedded; of them, only those that hold a keyword of its own search (`Slot.keywords`, without
  the topic) or are close to its question in meaning (`SLOT_RELEVANT_SIMILARITY`) count. They are ranked by
  words and meaning fused, taken by MMR so a near-repeat of a passage taken is passed over, at most the slot's
  count and within the digest's room. A passage may serve several slots.
- **SLT-3** `short_slots(profile, selected)` gives the web slots below their minimum, the emptiest first.
  Readiness, `missing(profile, facts, machine)`, gives installed when no version command ran and each web slot
  without a fact.

## knowledge.curriculum (LRN)

`tinker learn TOPIC` and the recall phase of a run with `--web` learn a language or a tool by its slots
(`SlotLearner`), from the pages about the version installed that its searches find, through the steps of
**LRN-7**.
A program on this computer, to be used, is learned as a skill (`skill learn`, **SKL-2**), never by `learn`.
A domain is learned like a tool; only `tinker research` researches it (`Researcher`, **KNW-17**). Own-command
learning and run lessons are apart.

- **LRN-1** `DocCache` keeps the cleaned documentation pages a learn read in the home's `sources` as
  `slug@version` (`slug@latest` when no version is known). A learn reads them from there before the web, so
  learning a version again makes none of its documentation searches. A `latest` copy is searched again after
  `docs_latest_days`; a version's own is kept until `tinker clear docs`.
- **LRN-2** `read_plan` needs a kind (language, tool or domain); a plan with no name takes the topic as asked. The plan
  and frame prompts say a topic new to the model or not about code is never refused, nor answered with a question; when
  unsure, it is a domain. It keeps safe commands only (`MAX_VERSION_COMMANDS`), a language's tools (one per role of
  `TOOL_ROLES`, each with a safe version command), and hints and follow-ups for its profile's slots only; a tool's
  language is `used_with`. `read_digest` keeps a fact only when it cites a passage given and speaks of no unreleased
  version; each keeps its slot, the passages it cites, their pages (`source`, `also`), and a known phase (else the
  slot's section); at most `FACTS_PER_SLOT`.
- **LRN-3** Fail fast. No model call (plan, digest or embedding; a search plan, **KNW-23**, may) runs until the web, or
  the documentation kept from before, has delivered usable pages. PREFLIGHT stops when there is no embedding model; GATE
  1 when the search finds nothing, or nothing on topic (**LRN-4**; when the web could not search, it has said why,
  **WEB-3**, **WEB-4**); GATE 2 when fewer than `learn_min_pages` pages give usable text (snippets never count). With a
  saved plan, GATE 2 counts the documentation's pages, and runs search 1 when they are too few. Then it raises
  `LearnStopped` (a `SystemExit`: a non-zero exit) naming the cause, what was tried and the requests made, saying
  nothing was learned or saved and what was learned before is untouched, and the next step (after nothing on topic:
  learn again later, or name the topic differently if it is ambiguous, never only more fully); nothing is written to
  Tinker's database.
- **LRN-4** A learn's version and tool documentation searches are needs planned by `SearchPlanner` (**KNW-23**). A first
  learn searches by `DOCS_SITE_SEARCH` (from the topic alone) on every engine, with no plan. It picks the results on
  topic: their title and snippet score above `learn_cutoff` (BM25) and hold at least `learn_coverage` of the topic's
  distinct words, the share rounded up (both words of a two-word topic, two of three), each address once, at most
  `learn_pages`, and fetches them in one `Internet.fetch`. Only then does the plan call run; for a language it names
  each tool's version command. A saved plan is reused with no search and no call. The version commands (each run once)
  give the version installed. That version's documentation is found by `DOCS_VERSION_SEARCH` (the topic's name, its
  version and `documentation`), its results picked as above, and a version that is one implementation's (a tool named
  otherwise than the topic, `sqlite3` for SQL) searches the topic's own documentation, by its name alone. Among the
  results picked, reference pages come before news, release notes, changelogs and downloads; those serve only the slot
  of what this version changes. And each of a language's tools by its own `TOOL_DOCS_SEARCH` (its own version, at most
  `tool_docs_pages` pages), the tools' searches all at once; their pages join the pool, and are kept (**LRN-1**). Each
  slot's passages are induced into principles (**PRI-4**, scoped to the topic), and the topic is kept only after that
  succeeds, under the language's key or the topic's slug, with its plan, machine, documentation versions, sources, cited
  passages, status (`complete` or `incomplete`), missing slots and request counts; then indexed. A summary prints the
  slots filled and missing, what is installed (each machine command and the version it found), the documentation, the
  pages by source, the principles each slot changed and the requests by kind. The topic keeps, per slot, the ids of the
  principles it changed and the passages they cite.
- **LRN-5** After the digest, each slot left without facts gets the plan's follow-up search, at most
  `learn_searches` follow-ups in all; its pages join the pool, and that slot alone is selected and digested
  again. When a follow-up fails, the learn goes on, marked `incomplete`, with a warning and a note.
- **LRN-6** A topic kept as research is researched again by `tinker research`, and kept as it is by a learn.
  Any other topic is planned by its slots first: a plan that says it is a domain hands it to `Researcher` for
  `tinker research`, and a learn learns it like a tool.
- **LRN-7** Learning's steps (`LEARN_STEPS`, **PRJ-16**) are, in order: search, plan, machine, documentation,
  digest, follow-up and keep (a domain's: frame, investigate and induce). A saved plan skips search, unless
  GATE 2 finds the documentation kept too few (**LRN-3**); PREFLIGHT, GATE 1 and GATE 2 (**LRN-3**) are checks
  within them. A learn is not saved step by step: stopped, it goes on through its job's journal (**JOB-3**),
  so nothing done is asked again. Given a tracker, learning moves it through its steps
  (`Tracker.DOING_AND_DONE`), each once in a row; without one (a run's recall phase), the run's own steps are
  left alone. The summary is kept as data too (`recap`: answered, still open, documentation, pages, facts
  kept, web requests), and a `LearnStopped` carries why it stopped and what to do next (`details`).

## knowledge.graph (GRF)

What Tinker knows as one graph, and the page that shows it.

- **GRF-1** `Graph.build()` makes one node per thing Tinker knows: each language (one for its knowledge and
  what was learned of it), any language, each topic learned, the person's commands, and each principle, lesson,
  fact, finding, rule, toolchain, fix, command and retired item. A node is
  `{id, kind, label, text, status, group, details, sources, day}`; `group` is the language or topic it belongs
  to. A fact's details name its slot, and a topic's details name the slots it is missing. An item's `day`
  (`YYYY-MM-DD`, or empty) is when it was first kept: its first history event, else its `added` or saved day,
  else the day its topic was learned. A node's `id` comes from what it is, never from where it is in a list: a
  retired item's is `retired:` and the key it had before it was retired, so it stays the same while the item
  is kept. A principle's node (**PRI-7**) is `principle:` and its id, retired or not (its status says so); its
  text is its `english`, its group its scope (a scope that names no language, topic or `any` gets a topic hub
  of that name), its details its phase, `when`, `because`, exceptions, `helped` and `harmed`, its sources its
  evidence, and its day its first history event.
- **GRF-2** Links: `belongs_to` from an item to its language, topic, any language or the person's commands; `cites` from
  a finding to its facts, and from a rule to each fact it cites, else the principle of that id; `became` from a web fact
  to the language's proven fact it was copied into; and `taught_by`, `confirmed_in`, `helped_in` and `failed_in` from an
  item to the runs in its history. A run is a node with its line from `runs`, or marked as having none.
- **GRF-3** `similar` links join lessons and principles not retired that are alike (**KNW-11**): words at least
  `SIMILAR_LESSON_WORDS`, or meaning at least `SIMILAR_LESSON_MEANING` when the embedding model gives their
  embeddings. `similar_by` says `words and meaning (NAME)`, or `words (why)` when meaning was not used.
- **GRF-4** `GraphPage.html(graph)` is one self-contained page: the graph as JSON inside it, and no script,
  style, font or image from elsewhere. It holds a plain list of every node by group (readable without
  scripts), escapes every text, and draws the graph when scripts run.
- **GRF-5** `tinker knowledge graph` writes the page to `Home.graph_page()`, prints what it holds (the counts,
  and how lessons were found similar), and opens it in the browser only when printing to a terminal. `graph`
  with other words after it is refused with the usage.
- **GRF-6** `MemoryBrowser` shows memory from one `Graph.build()` (without embeddings), never from the stores
  themselves, so the browser and the page always show the same things. It deletes nothing and changes nothing;
  `tinker teach` corrects an item and `tinker clear PART` forgets a part (**SET-9**). Every list comes a page
  at a time ([State](#state)), and every view is a glance (**CMD-1**).
- **GRF-7** An item's short ID is the first `MEMORY_ID_CHARS` (6) hex digits of the SHA-1 of its node `id`, made
  longer only when two items share it, so it names the same item for as long as it is kept, whatever is learned
  or retired around it. `knowledge show ID` takes any prefix of at least `MEMORY_ID_CHARS` digits: one that matches
  no item, or more than one (listed), is refused with why. Hubs and runs have no short ID.
- **GRF-8** `tinker knowledge [PAGE]` lists the parts of knowledge: each language, any language, each topic and the
  person's commands, one line each with the name to see it by (its group), how many of each kind of item it
  holds and how many of them are proven, and for a language how many projects built it. Then how many items are
  retired, and what to do next: `knowledge NAME`, `knowledge show ID`, `knowledge find WORDS`, `knowledge recent`,
  `knowledge graph`, `tinker ask`, `tinker teach` and `tinker clear PART`. With nothing learned, it says how to
  start.
- **GRF-9** `tinker knowledge NAME [KIND] [PAGE]` shows one part, named by its group or its label (case does not matter):
  its details (summary, when learned, the slots missing, projects built), then its items, each with its short ID, its
  status (✅ proven, 🌱 not yet), its kind and its first line, in the graph's order. Retired items are left out but
  counted, and the `retired` kind lists them alone. `KIND` (`toolchain`, `principles`, `facts`, `findings`, `rules`,
  `fixes`, `lessons`, `commands` or `retired`, singular or plural) keeps that kind; without `NAME` it lists that kind
  across memory. A last word that is a number is the page, a kind word is always the kind, and the other words are the
  name. An unknown name is refused, saying `tinker knowledge` lists the parts.
- **GRF-10** `tinker knowledge show ID` shows one item whole: its kind, status, part (and `knowledge NAME` to see it), day,
  text, details and sources; what it cites and what cites it, what it became or came from, the lessons and principles
  similar to it (each with its short ID and first line); and the runs that taught, confirmed, helped or failed it (`@ID`
  and the run's task, once per run and verb, with how many times when more than once). It ends with how to correct it
  (`tinker teach`).
- **GRF-11** `tinker knowledge find WORDS` lists the items whose text or label holds every word (case does not
  matter), retired ones too (marked ♻️), each as **GRF-9** shows it with its part. It shows at most
  `MEMORY_FOUND_SHOWN` (20) and says how many more there are; with none found, it says so.
- **GRF-12** `tinker knowledge recent [PAGE]` lists the items that are not retired by `day`, newest first, each
  with its day and its part; an item with no day is left out.

## memory.memories (REM)

What the person and Tinker did together, kept as episodes, and the memories a dream makes of them (**DRM**).
Nothing here calls the model.

- **REM-1** `Scratchpad.write(episode)` keeps one episode in `episodes` for each chat request (`Talk.answering`:
  the message, the commands it ran, their output cut to `EPISODE_FOUND_CHARS`, the /-lines the route named as
  `routed` (chosen, never counted as run), the learned route used as `route` (its id, or `""`, **RTE-4**), the reply, and `answered`,
  `remembered` (answered from memory, **REM-12**) or `failed`, and `corrects`: when the message corrects the
  chat's last episode by starting with `no` or `I meant` (**RTE-7**), that episode's message, else `""`), each instruction run once it ends (**INS-4**: the request, the line, its output cut the same way, its
  exit code), and each build when it ends (its task and status); a chat answer cut off at length is not kept
  (**CNV-18**). A routed `/instruct` is one chat request and keeps one chat episode, as a typed one does. When the
  request's lines are told in words (a glance's answer, **CNV-12**, or `✅ …`, **CNV-18**), the episode's reply
  becomes those words once they are sent (several lines' words in turn, one per line), the lines staying in
  `routed`; a dreamt episode is left as it is. An episode has the next id `eN`, its chat, its time
  and `dreamt` false. A `system` check's output (**SYS-1**) is never kept.
  A chat episode is `failed` when the model gave no reply, when its command found nothing (`No command found`),
  when its proposal was turned down (a no or an amend, **RTE-6**), when its `/instruct`, typed or routed, was
  left or cancelled before its line ran (**CNV-18**), when a line it routed or its `/instruct` proposed could not
  start or exited nonzero, or
  when the chat's next message within `ROUTE_CORRECTION_SECONDS` corrects it (**RTE-7**) or repeats it (alike as
  routes match, **RTE-4**). What comes after marks the fresh episode `failed` (`Scratchpad.fail(id)`); a dreamt
  episode is left as it is.
- **REM-2** A dreamt episode keeps only its gist: the gist the dream wrote for it (**DRM-3**), else its texts
  cut to `EPISODE_GIST_CHARS`. The dreamt episodes are kept by space, never by days: while their size (the length
  of each one's JSON) is over `EPISODES_KEPT_BYTES` (1 000 000), the oldest dreamt one is deleted. A fresh episode
  is never counted or deleted; a memory's source that is gone shows as `gone`.
- **REM-3** A memory in `memories` is `{id, kind, gist, text, sources, first_seen, last_seen, recalled,
  last_recalled, strength, retired}`: id `mN`, kind `person`, `fact`, `done`, `tool` or `answer`, `sources` the
  ids of the episodes it came from (at least one: `Memories` refuses a memory without), and `retired` empty or
  why. An `answer` memory's gist is a question asked on its own, its text the answer, and it has `lasts`: `day`,
  `month` or `always`.
- **REM-4** `Memories.recall(request)` gives the memories not retired and the fresh episodes (not dreamt) not `failed` (**REM-1**), at
  most `RECALL_SHOWN` (6), in rank order: when the embedding model is set, by meaning alone, those at least
  `RECALL_MEANING` (0.65, cosine) close to the request, closest first; with no embedding model, or when embedding
  fails, those that hold a word of the request not in `ANSWER_COMMON_WORDS` (BM25 over those words alone, so
  sharing only "the" or "in" recalls nothing), best first. Each memory recalled gets
  `recalled` one higher and `last_recalled` now. Asked for some kinds, it gives only the memories of those kinds,
  never episodes.
- **REM-5** A trait in `traits` is `{id, about, when, do, gist, status, sources, history}`: id `tN`, `about`
  `person` (who the person is: work, goals, likes) or `tinker` (who Tinker is for them: role, duties, tone, how it
  builds), `when` the situation it holds in (`""` always), `do` the trait as said, `gist` its shortest wording
  (**DRM-10**) or `""`, `sources` the episode, memory, question and teaching ids it rests on (never its own id),
  `history` its `{event, at, text}`. Its status is `candidate` (proposed by a dream, never shown to a model),
  `confirmed` or `retired` (with why). Tinker decides what is obvious itself and asks only what is unclear: a trait
  is confirmed when the person said yes, when the person stated it in their own words, or when it rests on at
  least `TRAIT_OBVIOUS_SOURCES` (3) episodes. Only the person's own words retire a trait or change a confirmed one:
  a build never does.
- **REM-6** `Talk.reply` adds "What you remember" (each recalled line; an `answer` memory as its question → its
  answer, an answer the person accepted, as a `tool` memory shows its request → its line) to `CHAT_SYSTEM` only
  when there is some; `Shell.propose` adds the recalled `tool` memories (never episodes: the instruction's thread
  holds its own history) to `COMMAND_SYSTEM` the same way. With nothing recalled, the prompt is unchanged. The model answers unless an answer memory does (**REM-12**).
- **REM-7** `tinker memory [PAGE]` lists the memories not retired, newest `last_seen` first, a page at a time,
  each as its id, kind and gist; then how many episodes are fresh, how many memories are retired, when the last
  dream was, and what to do next (`memory show ID`, `memory forget ID`, `memory traits`, `dream`). With no memory,
  it says a dream makes them from what the person does; when memories were made but all are retired, it says none
  is kept now.
- **REM-8** `tinker memory show ID` shows one memory or episode whole (a memory with its sources); an unknown
  id is refused with why.
- **REM-9** `tinker memory forget ID` deletes one memory or episode, as a deletion (**SET-8**); for a trait id it
  retires that trait "forgotten".
- **REM-10** `tinker memory traits` shows, for `person` then `tinker`: the confirmed traits, each as its id, `when`
  and `do`; the candidates with how many sources each has; then the questions that wait, each with its thought, and
  that `interact` asks them. Every `memory` view but `forget` is a glance (**CMD-1**).
- **REM-11** `thread_episodes(chat, now)` is what the chat said lately, with no model: its last `THREAD_TURNS` (4)
  chat episodes (those with a message) within `THREAD_MINUTES` (30), oldest first, one `thread_line` each: the
  episode's gist once dreamt, else its message and its reply on one line, cut to `EPISODE_GIST_CHARS`; a reply
  from memory gives only the answer, without its "💭 From memory" line and its `/fresh` hint, here and in a
  recalled episode. `Talk.reply` sends them as "Earlier in this chat" only when there are some, to both of its calls and to the
  review of its level (**RVW-1**).
- **REM-12** Before asking the model to answer a message the route reads as `none` outside a reading (**CNV-25**),
  `Talk.reply` looks for an answer memory not retired whose question means
  the same as the message: cosine at least `ANSWER_SAME_MEANING` (0.9) of the two as lowercase words with the
  punctuation dropped, so "HOW TALL…!!" means "how tall…", or word similarity at least `ANSWER_SAME_WORDS` (0.9)
  (alike, **KNW-11**); and every word of the message (lowercase, not in
  `ANSWER_COMMON_WORDS`) is in its question, so "feet" never finds "km". A match is the reply, with no model
  call: "💭 From memory (you asked "QUESTION" on DATE):", the answer and the `/fresh` hint (**CNV-24**). It counts
  as recalled. When that remembered reply fails (**REM-1**: corrected or repeated), the answer memory is retired
  "turned down".
- **REM-13** When the model answers a message (no answer memory matched, **REM-12**, or `/fresh`, **CNV-24**), it
  is told no earlier answer to that question: the thread lines, recalled episodes and recalled answer memories
  whose question (an episode's message, a memory's gist) matches the message by the **REM-12** test are left
  out, in both calls and the review, so the answer is the model's own.
- **REM-14** `Traits` changes only by deltas the code applies: `add` (a new candidate, or confirmed when the person
  said it or stated it), `support` (id, sources), `confirm` (id, sources), `reject` (retired, with why), `amend` (id, new
  `when`/`do`) and `merge` (ids, `when`, `do`; **DRM-12**). Each is added to the trait's history. A delta with an
  unknown id, or an add, support or confirm with no source, is dropped; a trait's own id is dropped from its
  sources. An add whose `when` names the present (`now`, `right now`, `currently`, `today`, `at the moment`) is a
  passing state and is dropped. A support that brings a candidate to `TRAIT_OBVIOUS_SOURCES` episode sources
  confirms it. An add like a living trait
  (alike, **KNW-11**, on `when` and `do`: words `SAME_FACT_SIMILARITY` or meaning `SAME_MEANING`) supports it instead, and a confirmed add like a candidate confirms it
  too; one like a retired trait is dropped, so nothing is asked twice. A merge makes one trait with the union of
  their sources, confirmed when any of them was, and retires the old ones "merged into tN"; a pending confirm
  question about one of them asks about the merged trait instead.
- **REM-15** A question in `questions` is `{id, kind, about, text, thought, expected, traits, sources, status, answer,
  at}`: id `qN`, kind `confirm` (of candidate `traits`) or `open`, `about` `person` or `tinker`, `thought` why Tinker
  wonders, `expected` its guess at the answer, status `pending`, `answered` or `dropped` (its answer the why,
  **REF-1**). An id the model named in its text,
  thought or expected (`e12`, `m3`, `t4`, `q2`) is taken out on keeping, with the brackets and commas left empty
  around it, since the person never sees ids; a list of ids (`e1, e2, and e3`, "or" too) goes as one, and a lead
  word left dangling before a removed id at a clause's end (`in`, `from`, `of`, `by`, `see`, `at`, `per`, `on`,
  `to`) goes with it, and so does an opening phrase of one word and a lead word before the ids (`Based on e3,`,
  `According to e1,`). One like a pending question, in words (similarity at least `SAME_FACT_SIMILARITY`) or in meaning (cosine at
  least `QUESTION_SAME_MEANING`, words alone when embeddings fail), is dropped, and the pending one gains its
  traits and sources, so the one question confirms the candidate too. An `open` one like an answered question, in
  words or meaning, is dropped too, since it was already asked (**REF-1** shows the answered ones so the model
  asks no repeat in other words); a `confirm` one like an answered question is kept.
  `next()` gives the pending ones in turn: confirms first, the best-supported candidate first, then open ones, in
  the order kept; a skipped question goes behind every pending one, still pending. A confirm question none of whose
  traits is still a candidate (each confirmed or retired) no longer waits.
- **REM-16** `Traits.relevant(text, room)` gives the confirmed traits a prompt needs, each as its gist (else its
  `do`) after its `when`: those for always first, most sources first, then the rest ranked by BM25 against the text
  (no embedding call, **PRI-8**), cut at `room` characters (`TRAITS_CHARS`, 800). With none, it gives `""`. It is the
  part "Who the person is and how they want you to be" in each prompt that serves the person: both calls of
  `Talk.reply`, an answer inside a reading (**CNV-25**), `COMMAND_TELL_SYSTEM`, `ASK_SYSTEM` and the build's phases
  (**SES-3**), each for its own text. A dream, learning, the exercise and calibration never get it.

## memory.routes (RTE)

Which message means which command line, learned from what the person says yes and no to. Nothing here calls the
model.

- **RTE-1** A route in `routes` is `{id, pattern, line, status, source, uses, misses, history, retired}`: id `rN`,
  `pattern` a masked message (**RTE-2**), `line` a command line with the same slots, `none` (answer in words) or
  `/instruct` (the message as sent), status `candidate`, `confirmed` or `retired` (with why in `retired`), source
  `seed`, `said`, `model` or `correction`, `uses` and `misses` counts, `history` its `{event, at, text}`.
- **RTE-2** `mask(text, state)` lowercases the words and drops punctuation and `SAID_FILLER` (**CNV-3**), then puts a
  slot for each value it knows: `#N` is `JOB`, `@x` `PROJECT`, a path that exists `PATH` (a bare file name such as
  `photo.jpg` too, when it exists in the instruction's folder or the current one; a missing one stays a word), a URL `URL`, and a known
  model, skill or channel name `MODEL`, `SKILL` or `CHANNEL`. An open reading (**CNV-25**) is a slot too,
  `READING`, its value the path its `open:` line gives: a line learned with a reading's path in it puts
  `READING` there, and its pattern gets one `READING` after the words for each open reading, in order, so a yes
  to `make a collage of these` teaches `make a collage of these READING READING` → `/skill mgen:2 READING READING`.
  It gives the masked words and each slot's values in
  order. A route's line gets the values back in its slots; a slot with no value is a miss: the route does not match.
- **RTE-3** At start each said phrase (**CNV-3**, with its left-out-name rule) is a seed route, confirmed, source
  `seed`, pattern the phrase and line `/PHRASE`, added only when no route (living or retired) has that pattern: a
  retired seed stays retired.
- **RTE-4** `Routes.match(text, state)` masks the message and looks among the living routes (not retired) for its
  pattern exactly, else for the most alike in content words: the masked words not in `ROUTE_COMMON_WORDS`
  (asking and showing words such as `show`, `list`, `please`, `my`, `me`, `all`), the shared ones out of all of
  both (Jaccard) at least `ROUTE_SAME_WORDS` (0.75), so `list my jobs please` finds `jobs` and `delete jobs` does
  not; no embedding call (**PRI-8**). A route whose pattern holds `READING` is compared with the message masked
  with the open readings' `READING`s after it, any other with the message masked without them. Two best routes with different lines are unsure. A match gives the route and
  its line with the values in; a miss or an unsure match goes to the model (**CNV-18**). A message that answers a
  waiting question is not matched.
- **RTE-5** `Routes` changes only by deltas the code applies, each added to the route's history: `add` (a new
  candidate, or confirmed when the person said it), `use` (uses one higher), `confirm` (a candidate confirmed),
  `miss` (misses one higher) and `retire` (with why). An add whose pattern a living route has confirms that route
  when it has the same line, else retires it and adds the new one; an add whose pattern only a retired route with
  the same line has is dropped, so nothing is asked twice. A line that deletes (**SET-8**) is never added. A
  living route's history keeps its newest `EVENTS_KEPT_PER_ITEM` (20) events.
- **RTE-6** A line from the model or a candidate route that is not a glance (**CMD-1**), `none`, `/instruct`, a
  deletion or the use of a learn-and-use plan the person confirmed (**CNV-18**) is proposed before it runs, in plain words and never as command syntax: "I think you mean NAME: WHAT
  (VALUES). Shall I?", NAME the command's name without its slash and WHAT its `what` (with no `what`, "I think you
  mean NAME (VALUES). Shall I?"); a `/skill NAME …` line of a stored skill (**SKL-1**) names the skill, not
  the `skill` command: "I think you mean NAME: PURPOSE (VALUES). Shall I?", NAME the skill's name and PURPOSE
  the purpose of the form the line names (**SKL-1**); a `/skill learn NAME PURPOSE` line is "I think you mean to learn NAME: PURPOSE. Shall I?", and a
  learn-and-use plan (**CNV-18**) is one proposal that names its use too: "I think you mean to learn NAME: PURPOSE,
  then use it: MESSAGE. Shall I?" (with PURPOSE MESSAGE itself, "I think you mean to learn NAME, then use it: MESSAGE. Shall
  I?"); a Telegram chat gets buttons ✅ Yes (`/confirm`) and ❌ No
  (`/cancel`). The chat then waits for the answer (`WaitingRoute`). Yes (or a yes in words, **CNV-10**) takes the
  proposal out of the chat, since it is answered, and runs the line; no shows `🚫 Not run`; any other plain message is an amend: the model routes again with the original message, the proposal and the amend, and its
  new lines go through this rule again, learned under the original message's pattern; any answer to the amend ends
  it. A routed `/instruct` uses its own proposal (**INS-2**). A candidate route learned from a correction
  (**RTE-7**) is proposed even when its line is a glance, so only a yes confirms it.
- **RTE-7** What the person does teaches the routes. A yes, or a quiet yes (a glance that ran with no
  correction, an `/instruct` whose first proposal was neither cancelled nor left, or whose first line ran and worked (**INS-5**)
  while it is still the chat's last route, so a
  later `/leave` takes nothing back, an amend of it being neither; a message other than a correction or `/leave` sent
  while that first line runs is no quiet yes, the run's end decides,
  **CNV-18**), adds the line as a
  candidate (source `model`) when no route gave it, and confirms the candidate that gave it; a reply from memory
  (**REM-12**) is no quiet yes and teaches no route, and neither does a `none` line or a command line that asks for
  its words (**CNV-11**): an answer in words, or a question back, carries no action to learn. A yes to a
  learn-and-use plan (**CNV-18**) teaches no route itself; the use the learn's fill runs, when it works, is added
  under the held message's pattern (its open readings as `READING` slots, **RTE-2**). A no retires the candidate that gave it (a model line keeps
  nothing), and so do an amend, a routed `/instruct` left before its first line ran and a routed line that ran and
  failed (**INS-5**; no quiet yes; for an `/instruct`, its first line, and only while it is still the chat's last route). A correction is the chat's next message within `ROUTE_CORRECTION_SECONDS` (120) that is a `/command`
  other than `/confirm`, `/cancel` or `/leave` (they answer a proposal, never correct one) or `/help` (it asks:
  no yes and no correction, so the message after it may still correct) or starts with `no` or
  `I meant`: it retires the route used
  (why: the correction), and a `/command` correction adds a candidate from the message's pattern to that line
  (source `correction`). A confirmed route's line runs at once and counts a use. A reply the model failed to give
  (the route or answer call returned an error) teaches nothing, and `/confirm` or `/cancel` with no proposal
  waiting is no yes, no no and no correction.
- **RTE-8** `tinker memory routes` lists the living routes, confirmed first, each as its id, pattern → line, status
  and uses; it is a glance (**CMD-1**). `tinker memory forget rN` retires that route "forgotten".

## memory.reflection (REF)

Tinker thinks about who the person is, who it is for them, and where it falls short. The code finds the gaps
(what went wrong, what the person turned down) and each round thinks about them: a thought leads to a candidate
trait with its question, an open question, a note Tinker keeps about itself, a route retired or a topic to learn.
Every dream reflects at its end (**DRM-11**), and the dialogue reflects live when nothing waits (**INT-2**).

- **REF-1** A round is one call of `REFLECT_SYSTEM` given, as JSON: `person` and `tinker`, each with the confirmed
  traits, the candidates, the pending questions (text, thought, expected), the last `REFLECT_ANSWERED` (20)
  answered questions (text, answer), never to be asked again in other words, and the traits the person retired
  with why; `evidence`, the person's own words (message, request or task; never Tinker's reply) of the last
  `REFLECT_EPISODES` (20) episodes that did not fail (id, words) and the living `person` memories; `gaps` (**REF-4**); `self`, the measured facts and kept notes (**REF-5**); `thoughts`, this loop's so
  far and the last `REFLECT_THOUGHTS` (10) kept from earlier loops; and `waiting`, how many questions are pending.
  Each part is there only when it holds something. It reads `{thought, add: [{about, when, do, sources, question,
  thought, expected}], questions: [{about, text, thought, expected}], notes: [text], retire: [{id, why}], drop:
  [{id, why}], learn, done}`: each drop is a pending question that repeats another or that a known trait already
  covers, set `dropped` with its why (**REM-15**), any other id dropped; each add is a candidate (**REM-14**) with its `confirm` question, each question an `open` one
  (**REM-15**), both with the thought that led to it and `expected`, Tinker's guess at the answer; each note is kept
  (**REF-6**); each retire is a `retire` delta (**RTE-5**) of a living route named in `gaps`, any other id dropped;
  `learn` is a topic queued as `learn TOPIC` (**LRN**) at the queue's back (**JOB-8**), at most one per loop, the later ones dropped. The round's
  `thought` joins the loop's.
- **REF-2** `Reflection.run()` makes rounds until one says `done`, or keeps nothing new (no question, note,
  retire, drop or learn), or `REFLECT_ROUNDS` (20) rounds are made. It gives back each round as it ends, with what that
  round kept and the loop's thoughts so far, its caller keeping the newest `REFLECT_THOUGHTS` for the next loop.
- **REF-3** The prompt holds `TINKER_PURPOSE`, what Tinker is for in the words of [The idea](#the-idea); says a trait
  is lasting, never a passing state (as **DRM-6**); tells the model `REFLECT_WAITING` (12) questions waiting is
  plenty, as a guideline and never a block; that a question like one waiting, or about a trait the person retired,
  is not to ask again, nor one that an asked question or a known trait already covers, even in other words; asks for the `thought` in two or three sentences, so a reply never spends its budget on
  a thought that goes on; and says each question's text, thought and expected are shown to the person, in plain
  words that name no id, speak to the person as `you` and never name Tinker's workings (episodes, memories,
  traits, candidates), and that a confirm question asks about the trait in Tinker's words, never the person's
  message repeated. Only when `gaps` is given does it say what a note, a retire and a learn are for: a note is
  one short lasting observation of Tinker about itself, a retire is for a route that keeps going wrong, and a learn
  is for a topic Tinker lacked.
- **REF-4** The gaps are found by code, with no model, newest first, at most `REFLECT_GAPS` (10) of each kind:
  `turned down`, the routes the person retired by no, amend or correction (**RTE-7**; id, pattern, line, why);
  `failing`, each living route with a failed chat episode (id, pattern, line, uses, failed count); and `failed`,
  the episodes that went wrong (id, gist): a chat whose `status` is `failed`, an instruction whose `code` is not 0,
  a build whose `status` is `blocked`. Both a dreamt episode and a fresh one count.
- **REF-5** The self-model's measured facts are counted by code each time they are needed, never stored: routes
  living and confirmed, those Tinker started with (source `seed`, **RTE-3**) apart from those the person taught
  (any other source), their uses, and those the person turned down; failed episodes by kind (chat,
  instruction, build) out of all of that kind; builds done out of all builds.
- **REF-6** A note is kept in `dream`/`notes` as `{at, text}`, newest first. A note alike in words (**KNW-11**, at
  least `NOTE_SAME_WORDS`, 0.6) to a kept one replaces it, but is nothing new: no dream event, and it does not count as kept for **REF-2**. The notes are kept within `NOTES_KEPT_BYTES` (20 000,
  the length of their JSON): over it the oldest are dropped. Each newly kept note is a dream event (**DRM-7**)
  of step `reflect`.
- **REF-7** `tinker dream self` (`/dream self`, a glance) shows the measured facts (**REF-5**), under the
  failed counts the newest `SELF_FAILED_SHOWN` (3) failed episodes (**REF-4**) each as its gist, the kept notes
  newest first, and the `tinker` confirmed traits, each part in plain words, or that there is nothing yet.

## memory.dream (DRM)

While nothing waits for Tinker, it dreams: the fresh episodes become memories, the memories are revised and
fade, the traits they show become candidates, and Tinker reflects on them (**REF**) into questions that wait for
the person (**INT**).

- **DRM-1** The runner (**JOB-9**) queues `dream run` once the queue has been empty for `DREAM_IDLE_SECONDS`
  (300) and a fresh episode is there, so a dream sees a quiet spell's episodes together. While a question waits
  for the person (**CNV-10**), no dream is queued until `DREAM_PROPOSAL_HOLD_SECONDS` (600) have passed since it
  was asked, so the person decides undisturbed; after that a dream may run, and the question still waits. A chat's answer and the
  exercise are jobs, so a dream never runs over them, and a dream pushed back goes on later (**JOB-2**). Only one
  dream is in the queue at a time. `tinker dream run` queues one now and, when it ends, says how many changes each
  step made (as **DRM-8**).
- **DRM-2** `Dream.run()` goes through its steps in turn, consolidate, revise, decay, traits, merge traits (**DRM-12**),
  merge principles (**DRM-13**), gists, reflect (**DRM-11**) and compact (**DRM-14**), each saved
  when done in `dream`/`state`, so a dream that goes on skips the steps done; its tracker's `doing` names the
  step. With no model in use, or Ollama out of reach when it starts, it changes nothing and ends blocked saying
  so: no model in use names `tinker model NAME` to pick one, out of reach names Ollama's URL. A model call that
  fails mid-dream ends it blocked, saying so: the steps done stay done, and the failed step and the dream's
  `last` wait for the next dream.
- **DRM-3** Consolidate takes the fresh episodes chat by chat, at most `DREAM_BATCH_EPISODES` (12) to a call,
  and fewer when more would not fit the quick model's prompt: a batch closes before the episode whose JSON would
  take it past the budget (the model's `max_prompt_tokens` × `chars_per_token`, less the system prompt), and an
  episode over the budget alone goes in a batch of its own with its texts (message, reply, task or any other)
  digested to fit, the room shared so the shorter texts stay whole and the longer split what is left, each text
  measured as sent (escapes included): each is split into segments that fit, `DREAM_DIGEST_SYSTEM` summarizes each segment keeping its numbers, names and
  conclusion, and the joined summaries are summarized again until they fit; a digest whose reply cannot be read leaves the
  text cut to fit instead. The recalled memories the batch shows count in its budget: they fill what its
  episodes leave, best ranked first; a memory whose text does not fit is shown by its gist alone, and the lowest
  ranked that still do not fit are left out. The lasts call is split the same way, its budget less
  `DREAM_LASTS_SYSTEM`. Each episode is digested at most once a dream, to the budget less the longer of the two
  system prompts, and both calls show that digest.
  Each episode of the batch keeps its id, chat and time and names who each other part came from: `person`
  holds what the person said (its message, request or task), `tinker` all Tinker said and did (its reply,
  commands, output, status), so a person memory rests only on the person's own words.
  `DREAM_CONSOLIDATE_SYSTEM` gets the batch and the memories it recalls (**REM-4**) but `answer` ones, which
  only the code changes, and answers JSON
  `{add, update, confirm, retire, gists}`, each change citing episode ids of the batch; `gists` maps each
  episode id to a short gist keeping its numbers, names and conclusion (**REM-2**); an episode answered in words
  (no command run) is gisted as what Tinker said, never as an action it took, even when its reply names a
  command (`rm …` in a reply is advice, not "Deleted"); a routed episode is gisted as the command Tinker chose,
  never as its result. The code picks the episodes that
  may become answers, a question answered in words (no command run, none routed, no instruction proposed or run
  (**INS-4**), not answered from memory, not failed), and, when there are any, asks `DREAM_LASTS_SYSTEM` in a
  call of its own, apart from the consolidate call (whose other episodes and memories make the small model say
  never to lasting answers, `experiments/lasts/report.md` at 33dba44), with only those episodes, as in the batch, and no
  memories; the model gives each only its `lasts` (`{lasts: {id: lasts}}`): always for a fact
  that does not change (a mountain's height, a date in history), month for one that changes slowly (a price, a
  version), day for news or weather, never for what is read off right now (the time, the RAM). An id or value
  the code cannot read, or an id not among those episodes, is dropped; so is a `lasts` in the consolidate
  reply. A lasts call that fails or cannot be read makes no answers. Each one with a lasts other than never becomes an
  `answer` memory whose gist is the episode's message as sent, or the message it `corrects` (**REM-1**) when it
  corrects one, so the answer the person corrected to stands under the question they first asked, and whose text
  is its reply; when a living answer memory already answers that question (**REM-12**), it is updated instead, with the new text and lasts. An add of
  kind `answer` from the model is dropped, and so is its update or retire of an `answer` memory; a plain question and answer makes no `person` memory; a change that
  cites none, or an id outside the batch, is dropped. An add starts at strength 1, a confirm adds 1 and makes `last_seen`
  now; an add like a living memory of its kind (alike, **KNW-11**: words `SAME_FACT_SIMILARITY` or meaning
  `SAME_MEANING`) confirms that one instead, with the add's sources; an update keeps its sources and adds the cited ones.
  A failed episode and an instruction run that exited nonzero are no source of a confirm (nor of an add that
  confirms a like memory): they are left out of its sources, and a confirm with none left is dropped. A `tool` memory is kept only when `shutil.which`
  finds the tool. Then the batch is dreamt; a reply that cannot be read leaves it fresh.
- **DRM-4** Revise joins similar memories (as **GRF-3**) of a group where one changed in this dream, never an
  `answer` memory (answers to near questions, feet and km, stay apart):
  `DREAM_REVISE_SYSTEM` answers `{merge: [{ids, kind, gist, text}], retire: [{id, why}]}`, the newer memory
  winning where they disagree. A merged memory has the union of their sources, the earliest `first_seen`, the
  sum of their strengths, and kind `person` when any of them was; the old ones are retired "merged into mN".
- **DRM-5** Decay, with no model, keeps the living memories within `MEMORIES_KEPT_BYTES` (1 000 000, the length of
  each one's JSON): over it, it retires "faded" the least used first (fewest recalls plus strength, then the oldest
  `last_seen`), never one of strength `DREAM_KEEP_STRENGTH` (3) or more, until they fit. An answer memory that
  lasts a day or a month (`lasts`) is among the least used once it is past that since its `last_seen`. Decay
  deletes the oldest dreamt episodes beyond the space **REM-2** allows.
- **DRM-6** Traits, only when this dream dreamt an episode that did not fail or changed a `person` memory, gives
  `DREAM_TRAITS_SYSTEM` the person's own words (message, request or task; never Tinker's reply) of the episodes
  this dream dreamt that did not fail, the `person` memories it changed and the living traits, and reads `{add:
  [{about, when, do, sources, stated, question, thought, expected}], support: [{id, sources}], change: [{id, when,
  do, sources}]}`: each add is a candidate (**REM-14**) with its `confirm` question, its thought and expected
  answer (**REM-15**), but confirmed with no question when `stated` is true (the person said it in their own
  words); each change is an `amend` delta of a living trait the person's own words now say otherwise about, with
  no question. As many as it finds.
  The prompt says a trait is lasting (work, goals, likes, ways of working), never a passing state (the folder, the
  time, one command's output), and that each add's question, thought and expected are shown to the person, in plain
  words that name no id (as **REF-3**).
- **DRM-7** Each change a dream makes (a retire too) is added to log `dream events` as `{step, change, id, gist}`
  when it is made, named as the change it made (an add that confirms a like memory is a `confirm`).
- **DRM-8** `tinker dream` (or `dream status`) says when the last dream was, how many changes each step made,
  how many episodes and questions wait, and whether a dream is queued or running. A dream's time is when it began,
  to the second; a change "since the last dream" is one at or after that time, so nothing changed while it ran is
  missed.
- **DRM-9** `tinker dream graph` (command line only) serves a live page on `127.0.0.1` at a random port
  (`ThreadingHTTPServer`), with a token in its path (any other path is 403): one self-contained page as
  **GRF-4**, the graph of episodes and memories (links: a memory's sources, `merged into`), updated by
  server-sent events from log `dream events`. It opens the browser and runs until Ctrl-C. In a conversation,
  `memory graph` and `dream graph` write the same graph as a still page to `Home.memory_page()` and send it
  (**CNV-23**).
- **DRM-10** Gists gives `DREAM_GISTS_SYSTEM` each confirmed trait without a gist or whose `do` changed since its
  gist, and reads `{gists: {id: gist}}`: the shortest wording that keeps the meaning, kept only when shorter than its
  `do`. Nothing is asked.
- **DRM-11** Reflect runs a reflection loop (**REF-2**) with the `thoughts` kept in `dream`/`state`, and keeps the
  newest `REFLECT_THOUGHTS` back there; each round's thought, and each route it retired and topic it queued, is a
  dream event (**DRM-7**) of step `reflect`. Nothing is sent to the person: the questions wait for `interact`
  (**INT-1**), and a queued learn runs as any job.
- **DRM-12** Merge traits joins similar living traits (as **GRF-3**, on `when` and `do`) of a group where one has a
  history event since the last dream (teaching and the interview change traits too): `DREAM_MERGE_TRAITS_SYSTEM`
  (given the traits newest first, and told so) answers `{merge: [{ids, when, do}]}`, keeping every detail of each
  (a tool, a name, a number) unless a newer one contradicts it, the newer winning where they disagree, each applied as a `merge`
  delta (**REM-14**). With no such group it makes no call.
- **DRM-13** Merge principles joins alike living principles (as **GRF-3**, on `when` and `do`, only within one
  scope) of a group where one has a history event since the last dream: `DREAM_MERGE_PRINCIPLES_SYSTEM` (given the
  principles newest first, and told so) answers `{merge: [{ids, when, do, because}]}`, the newer wording winning
  where they disagree, each applied as a `merge` delta (**PRI-3**). With no such group it makes no call.
- **DRM-14** Compact, with no model, keeps the retired memories, traits and routes within `RETIRED_KEPT_BYTES`
  (1 000 000, the length of each one's JSON, all three together). Over it, the oldest retired one is shrunk to a
  stub, then the next, until they fit; only when all are stubs and still over are stubs deleted, oldest first. A
  stub keeps every key with its big ones emptied (a memory's `text` "" and `sources` []; a trait's `sources` and
  `history` []; a route's `history` []) and adds `stub` true and `at`, when it was retired (a memory's
  `last_seen`, a trait's or route's last history `at`), which orders them oldest first. A stub still keeps a
  retired trait or route from being asked twice (**REM-14**, **RTE-5**). Living ones are never touched.
  Compact also keeps three more stores within their space, deleting oldest first until they fit: the ended jobs'
  documents (never a queued, running or paused one) within `JOBS_KEPT_BYTES` (5 000 000, each one's JSON), the
  instructions with their run folders and backups (never the one a chat is inside, nor one with a live run) within
  `INSTRUCTIONS_KEPT_BYTES` (2 GB, the files' sizes), and the rotated `tinker-STAMP.log.zip` files (**LOG-2**)
  within `LOG_ZIPS_KEPT_BYTES` (50 MB).

## memory.interview (INT)

The person and Tinker talk about who the person is and who Tinker should be for them, starting from the
questions the dreams left. Nothing here is shown unasked.

- **INT-1** `interact` enters the dialogue, a chat mode as a reading is (**CNV-25**); `tinker interact` opens a
  terminal chat already in it. A pending question (**REM-15**) is opened by code, with no model call: "💭 I've been
  thinking: THOUGHT TEXT My guess: EXPECTED", from its `thought`, `text` and `expected`. The terminal's prompt is
  `💬 interact ›` while in it; on a channel with buttons (Telegram) the question gets "⏭ Skip" (`/skip`) and
  "🚪 Leave" (`/leave`). A turn (the first question, or what follows an answer or `/skip`) is worked out apart from
  the chat, which keeps taking messages meanwhile: `/leave` or a command is answered at once, a plain message is told
  "💭 Still thinking, one moment." and not taken as an answer, and a turn finished after the chat left the interview
  is dropped unsaid. A turn whose model call fails says "⚠️ **The model did not answer:** FIRST WORDS" (of the
  error) and leaves the interview.
- **INT-2** With no question pending, on entering or once the current one is settled (**INT-3**) with no next, one
  reflection round (**REF-1**) is made, and the first question it kept is opened (**INT-1**) after the turn's `say`
  when there is one. A round that keeps no question says "That's all I had on my mind for now." (after the `say`)
  and leaves the dialogue. There is no limit; `/leave` ends it any time.
- **INT-3** Each message of the person is one call (`INTERACT_TALK_SYSTEM`: `TINKER_PURPOSE`, the confirmed traits
  of both sections, the current question with its `thought`, `expected` and traits, the next waiting question to
  lead into, the dialogue so far as the chat's last `INTERACT_TURNS` (6) `interact` episodes, and the message) that
  reads `{say, confirm, reject, amend, add, question, settled}`: `say` is the reply shown; `confirm`, `reject`,
  `amend` and `add` are deltas (**REM-14**), an add confirmed, an add or confirm with the turn's episode as its source
  (**INT-5**), an add's or amend's `do` a lasting habit in Tinker's own words, never the message copied; `question`
  `{about, text, thought, expected}` is a follow-up kept pending (**REM-15**), as is a request to be asked something,
  and null when the message raises none. They are applied before anything is shown, so a restart loses nothing.
  `settled` true answers the question, and the next pending one is opened after the `say` (**INT-1**); false keeps
  it current, so the talk goes on; a message that does not answer the question (off-topic) gives `settled` false,
  empty deltas and no `question`. A request about the talk itself (ask less, change the topic) is no trait: it gives
  empty deltas and `settled` true; a lasting wish for how Tinker answers (short answers) is a trait. The `say`
  never names Tinker's workings (traits, candidates, episodes, deltas). A reply that cannot be read, or a call that fails, says the answer could not be read and keeps the question. A message
  and `/skip` are to the question last shown in that chat while it is pending, even when questions kept since (a
  dream run) now come before it.
- **INT-4** `/skip` sends the question to the end of the queue (**REM-15**); its candidates stay candidates, and the
  next is opened (**INT-1**); a question skipped in this dialogue is not opened again in it, so with only skipped
  ones pending a reflection round follows (**INT-2**). A `/command` other than `/skip` and `/leave` still runs.
- **INT-5** Each turn is also kept as an episode of kind `interact` (**REM-1**), `{question, answer, say}`, already
  dreamt, so it is a source and never consolidated.

## shelf (RDG)

`tinker read FILE | URL` keeps what the person gives on the shelf: a book, a document, an image, a recording.
Keeping is not learning: the file is copied into the home, what it holds is taken out as chapters (text, an
image's description, a transcript), and it is numbered `#N`, so it is never kept twice. In a chat the person is
then inside it and asks about it (**CNV-25**). Learning from it is asked for apart (`read #N learn`): every chapter
is learned from, the core ones first, and saved as soon as it is read. What it teaches is a topic of the library
(kind `reading`, slug `read-N`); its text stays for ask and teach.

- **RDG-1** `source_bytes(source, beyond)` reads a file, or downloads a web address with `Internet.fetch` (its
  bytes as they are, **WEB-5**). A missing file or a failed download is an error that says so (the page's `why`).
  One larger than `READ_MAX_BYTES` is refused unless `beyond`: the command asks once to keep it anyway, and a yes
  reads it whole.
- **RDG-2** `formats.opened(data, name)` gives the `Format` of a source by what its bytes hold, never by its name:
  a zip with the EPUB mimetype is `Epub`, a zip holding `word/document.xml` is `Docx`, `%PDF` is `Pdf`, a PNG,
  JPEG, GIF or WebP is `Image`, a WAV, MP3, OGG, FLAC or M4A is `Audio`, other text is `Markdown` or `PlainText`
  (its title: a lone top heading, else the file's name). A web page is refused, saying a share link needs its
  download link. Any other file is `Unsupported`: it is kept, with no chapters, and the person is told it cannot
  be read. Each format gives its kind (`book` for an EPUB, `image`, `audio`, else `document`), title, author when
  it has one, and chapters. Nothing is installed for any format.
- **RDG-3** An EPUB is read in its spine's order. Its contents (EPUB 3's navigation document, else EPUB 2's
  NCX) mark where each chapter starts (an entry's fragment, else its document's start), at the shallowest
  depth that gives `READ_MIN_CHAPTERS` chapters (else the deepest); what comes before the first is the opening
  pages. Its title and author come from its metadata. An EPUB with no usable contents is split at its
  headings.
- **RDG-4** A Markdown text is split at its headings, at the depth `chapter_depth` gives (a lone top heading
  is the title, not a chapter). A plain text is split at its chapter lines ("Chapter 3", "Preface"), else into
  parts of `READ_WINDOW_CHARS`. A DOCX is its paragraphs in order, split at its heading paragraphs as Markdown
  is, its title from its core properties, else its file's name. A piece that holds no more than its heading is
  no chapter; any piece with text after its heading is one, however short.
- **RDG-5** `kind_of(title)` gives a chapter's kind: `index`, `raw` (front or back matter: contents,
  copyright, acknowledgements ...), `front` (foreword, preface, introduction ...: what the source says about
  itself) or `body`. A title has a kind other than `body` only when the whole title, its numbering and case
  aside, is one of that kind's names: "Index" is the index, "An Index of Patterns" is a body chapter.
  `index_terms(book)` gives the index's terms with how many pages each refers to, the most first, at most
  `READ_INDEX_TERMS`.
- **RDG-6** `kept(source)` keeps the source before anything is learned: the file is copied to the home's
  `reading/FINGERPRINT.EXT` (`Home.reading_file`, the fingerprint of its bytes), and the shelf (`Readings`, the
  home's `readings`) gets it as the next number, with its kind, title, author, file, source, size, fingerprint,
  the day it was added, `learned` false and each chapter with its text, kind and state (`unread`; `raw` for an
  index and front or back matter: kept, never read). A file kept before is that one: it says its number, and
  nothing else is done. An entry kept before these fields is a book with no file.
- **RDG-7** A PDF's text is taken with the standard library alone: each page's content streams (inflated when
  `FlateDecode`), the strings of their text operators in order, a page break between pages; then it is split as
  a plain text is. A PDF with no text (a scan) gives its pages' JPEG images (`DCTDecode`) to the quick model to
  read when its senses hold `vision` (**MOD-23**), one call a page, the text it reads being the page's; with no
  such model or no such image, it is kept with no chapters and the person is told why.
- **RDG-8** An image is one chapter: its description and any text it shows, from the quick model when its senses
  hold `vision`, the image sent with the prompt; with no such model it is kept with no chapters, and the person is
  told it needs a model that sees. A recording (any format) is one chapter: its transcript (**MOD-30**). It is first
  turned into 16 kHz mono WAV by `ffmpeg`, found on the system's path and never installed by Tinker; with no
  `ffmpeg` it is kept with no chapters, and the person is told audio needs ffmpeg, with the install command for
  the system (`brew install ffmpeg` on macOS, `sudo apt install ffmpeg` on Linux). An `ffmpeg` that fails keeps it
  with no chapters too, and the person is told the last line of its error, not all of it. With `ffmpeg` but no model that
  hears, the person is offered one (**MOD-30**); a no keeps it with no chapters and says so. `read #N` of a
  recording kept with no chapters tries its transcript again.
- **RDG-9** The survey, made once per reading and kept with it, sees the contents (each chapter's kind and
  length), the front chapters and the index terms. `read_survey` needs a summary; at most `READ_KEY_TERMS`
  terms; `software` is true only when the reply says so; each chapter is `core`, `supporting` or `other` (left
  out: other). It orders the reading and never skips a chapter: `in_order` gives the core ones, then the
  supporting, then the others, each in the source's order.
- **RDG-10** `Reader.read(N)` reads every unread chapter in that order, each in parts that fit the prompt
  (`READ_CHAPTER_TEXT_SHARE`), one call per part, each shown what was learned from the reading before (the
  latest kept when the prompt is full). Each chapter is saved as soon as it is read: its deltas are applied
  (**PRI-3**), the chapter keeps the ids of the principles they changed, and it is marked read; so a reading
  stopped goes on with the chapters not read yet. With every chapter read, the entry is `learned`, and a learn
  says so and asks nothing.
- **RDG-11** `read #N learn "WHAT"` reads again the chapters WHAT names ("chapter 7"), then those most about it by
  its words, `READ_FOCUS_CHAPTERS` in all, never a raw one: each shows its `excerpt`, its `relevant_chunks` for
  WHAT (**KNW-13**, `READ_FOCUS_CHUNKS` parts), and the prompt says what the person asks to look for. What it
  finds that is new joins the topic.
- **RDG-12** Each chapter part is induced into principles (**PRI-4**, scoped to the reading), at most
  `READ_FACTS_PER_CHAPTER` deltas a chapter. A principle from a source about building software keeps its phase
  when it is one of `FACT_PHASES`; every other has the phase `book`, which no build is shown.
- **RDG-13** `Readings.about(text, items)` gives the readings the text names by title, then those whose items
  were shown. `passages(numbers, query)` gives their passages (`MAX_PASSAGE_CHARS`) most about the query by its
  words, at most `BOOK_PASSAGES_SHOWN`, each with its title and chapter.
- **RDG-14** `tinker read FILE | URL` keeps the source (**RDG-6**) and says its number, kind, title, how many
  chapters it holds, and what to do next (ask about it in a chat, `read #N learn`); it is no job and learns
  nothing. `read #N learn ["WHAT"]` is the job that learns: it needs a model in use (**MOD-1**) and a known reading with
  chapters, so a stopped or pushed-back learn goes on with what is not read, and nothing is fetched again. Its
  tracker moves through its steps (`READ_STEPS`, **PRJ-16**): survey, chapters, and ends with what was read now
  (chapters and principles changed), the chapters read, the principles kept in its scope, whether builds use it,
  and what to do next. `tinker read #N` on the command line is `read show #N`. `read SOURCE SOURCE...`, whose
  words are each an existing file or a URL, keeps each source in turn as `read SOURCE` does; otherwise the words
  are one source (a path with spaces).
- **RDG-15** `read list [PAGE]` shows the shelf by page ([State](#state)), one line each: `#N`, the kind's icon (📕
  book, 📄 document, 🖼 image, 🎧 audio), the title, how much is read (`N of M chapters read · K principle(s)`),
  its size, the day it was added (the day alone, no time), ✓ when learned, and in a chat `← inside` on each one the
  person is inside. `read show #N` shows its kind, source, file, size, the day it was added, its summary (before a
  learn: that there is none yet and `read #N learn` writes one) and each chapter with its state and principles. `read rename #N TITLE` gives it a new title. All three are glances
  (**CMD-1**). `read forget #N...` and `clear read [#N...]` delete those readings (every one with no number for
  `clear read`): their entry, their file and their topic, as a deletion (**SET-8**); a chat inside one leaves it.

## knowledge.tutor (TCH)

`tinker ask QUESTION` answers from what Tinker keeps. `tinker teach WHAT` corrects it, and nothing changes
until what was taught is checked: the model turns it into claims and the change it asks for, the claims are
checked on this machine, on the web and in what Tinker read, the model weighs that evidence alone, and only
then is anything changed.

- **TCH-1** `Memory(embeddings).items` are the memory graph's toolchains, fixes, principles (in `english`)
  and commands, without the retired. `about(text)` gives at most `MEMORY_ITEMS_SHOWN` of them, the most
  related first: first the items whose kind and language (or topic) the text names. A language's toolchain
  counts as named with its language, however the text calls it ("toolset"). Ranking makes no embedding call
  (**PRI-8**): when the text names a topic, an item of a topic it does not name is not shown.
- **TCH-2** `Asker.answer(question)` gives the model at most `ASK_ITEMS_SHOWN` items (the first of `about`) and the
  passages numbered, and the version installed here of each topic shown (its machine's version), of no other topic: only
  the commands that found one, and a topic with none says it is not installed. The model replies JSON: `answer`, and
  `uses`, the numbers it rests on. The answer comes from them first, says things as they are (never what Tinker keeps or
  notes) and names the version when it depends on it. Tinker marks it, never the model: an answer with no number it was
  given in `uses` is marked as not from what Tinker learned. With nothing kept and no passage, the model is still asked,
  and its answer is marked. It says the answer alone: no steps and no sources, then the time taken (a terminal shows one
  status line while it thinks). It changes nothing but **TCH-10**. Like `teach`, it reports through a tracker.
- **TCH-3** An ask also sees the passages most about the question from each passage source: the readings (`Readings`; a
  reading named by its title or whose items are shown) and the documentation kept for the topics shown (**LRN-1**, any
  version), so it answers from the source's own words. Each source ranks its passages by words alone (BM25, **KNW-11**
  without embeddings): an ask makes no embedding call (**PRI-8**). A passage whose text is one already given (the same
  page at another address) is given once. The ask gets at most `ASK_PASSAGES_SHOWN` passages in all, taken in turn from
  each source's best.
- **TCH-4** `read_plan` keeps at most `TEACH_CLAIMS` claims, each a fact or a preference (the person's own
  choice). A preference is only what the person marks with the word prefer: a teaching without it (`marked`)
  has facts alone, whatever the model says. It keeps at most `TEACH_CHECK_COMMANDS` commands and
  `TEACH_CHECK_SEARCHES` searches, and the changes: each rests on the claims it names and retires items shown,
  replaces toolchain commands of `TEACHABLE_TOOLCHAIN_KEYS`, keeps a lesson with a known phase or keeps a fact
  in place of an item shown (**TCH-8**; any other is dropped). Setup given as one line is split at `&&` into
  its commands; any other command given as a list is joined with `&&`. A plan with no claim, facts that nothing
  checks (no command, no search, and no reading it is about), no change, a toolchain key in two changes, or a
  toolchain key or value it cannot use is a `ValueError` (the model is asked again with why).
- **TCH-5** `Teacher.teach` checks the facts first. It runs only the commands that show what is installed (each other
  one is skipped, and said; a tool not found here may be in a project's own environment), and reads the pages the
  searches find (**KNW-22**). A preference is honored, never checked: with only preferences, nothing is run or searched
  and the judge is not asked. Facts with no evidence are unsure, and the judge is not asked.
- **TCH-6** `Verdict.read` needs a verdict for every fact (`holds`, `wrong` or `unsure`; one that holds with
  no evidence it can cite is unsure), and whether each change a fact is for follows. Each change is made on
  its own: when every claim it rests on holds or is a preference, and it follows. Each other one is said with
  why. When no change is made, nothing changes.
- **TCH-7** A change that is made retires the items it shows wrong (the reason names what was taught), replaces the
  commands of the language's toolchain (only when it has one, and the result is usable), and keeps its lesson as a
  proven principle (or its fact, **TCH-8**), with a `taught` event, evidence of kind `taught` and its sources: the
  evidence its facts cite, and "your preference" for a preference. A lesson like a known one proves that one instead of
  being added. A made change whose claims are all preferences keeps its lesson instead as a confirmed `tinker` trait
  (**REM-14**) whose `do` is the lesson and whose source is the teaching.
- **TCH-8** A teaching about a reading is checked against its text: its passages most about each fact are evidence, and
  a plan needs no command or search for its facts. A change may keep a `fact` in place of an item shown (`about`): that
  item is retired, and the fact kept in its topic as proven (`Library.taught_fact`), with its phase, chapter and
  section, a `taught` event and its sources.
- **TCH-9** The first ask call may propose one check (its kind, code and what it shows). Tinker runs it (**SBX**) and a
  second call answers with what it printed ("I ran …, it printed …"); with no check there is one call. The second call
  goes on the first one's conversation: the same system prompt and messages, the first reply, then what the check
  printed, so the model reuses what it already read. A `sql` check runs in the standard library's SQLite in memory,
  statement by statement however they sit on lines, with attaching databases and loading extensions refused. A `command`
  check runs its code from a new empty folder with a tool learned and found on this machine; a tool with a package
  manager or installer anywhere in it (pip, npm, brew, apt, gem, `python3 -m pip` and the like) or an install word right
  after its program (`cargo install`, `go get`, `poetry add`) is refused. A check fails when it does not run, runs out
  of time, or one of its `sql` statements errors; a `command` check's exit code is part of what it printed. A refused or
  failed check is told to the model with why, once, on the same conversation, and the check it gives back runs instead.
  When that one is refused or fails too, or none is given, it is said, and the first answer stands.
- **TCH-10** An answer a check ran and confirmed is kept in its topic as a candidate fact, with a `checked` event and
  its sources (the check and what it printed). One like a fact the topic keeps (alike, **KNW-11**: words
  `SAME_FACT_SIMILARITY` or meaning `SAME_MEANING`) adds its sources
  and a `checked` event to that fact instead, whose status stays. `tinker teach` confirms or corrects it (**TCH-7**).

## sandbox (SBX)

A check from an ask runs only in a sandbox. Nothing is ever installed.

- **SBX-1** `Sandbox.here()` picks the backend once, by platform: `MacSandbox` on macOS, `LinuxSandbox` on Linux,
  `NoSandbox` anywhere else, or when the backend's probe fails. No other part asks which platform it runs on.
  `NoSandbox` fails closed: it runs nothing and says why.
- **SBX-2** `Sandbox.run(command, folder, timeout)` runs from a new empty temporary folder with a timeout and
  limits on CPU time, file size and processes. It reaches no network and writes only inside that folder.
- **SBX-3** `MacSandbox` runs the command under `sandbox-exec` with a profile that denies the network and every
  write outside the folder. `LinuxSandbox` cuts the network with a new user and network namespace and allows
  writes only in the folder with Landlock (and no new privileges). Both let the command write to `/dev/null`.

## practice (EXR)

`tinker exercise LANGUAGE` practises a language on its own, to write better code faster: practice projects one
after another, each built and given a feature, measured, and turned into lessons, until the person stops it.
It is a job like any other, so the person always comes first.

- **EXR-1** `identified(model, words)` gives a learned language's name with no call. Otherwise one call says
  whether the words name one language, could be several (`ambiguous`, with the likely ones), or none
  (`other`, with why). For anything but one language, it says so and ends (`SystemExit`, "Nothing done"): no
  build starts, no exercise is kept, and no folder is made. `read_verdict` needs a known verdict, and a
  language needs its name.
- **EXR-2** `knows(name)`: a language Tinker has not learned is learned first (`tinker learn`, as a build of
  the exercise). A language whose learned machine commands all failed is not installed here: it says so and
  ends before anything is practised.
- **EXR-3** `read_choice` needs a task and a feature, rejects a task like an earlier project's
  (alike, **KNW-11**: words `SAME_PRACTICE_TASK_SIMILARITY` or meaning `SAME_MEANING`), adds the language to a task that does not name it, and makes a folder name
  from the task when the one given does not fit. `free_folder` gives a folder of the exercise folder
  (`EXERCISE_FOLDER` in the projects folder) that no project has yet.
- **EXR-4** `practise` goes through a practice project's steps, `build → feature → measure → reflect → done`,
  saving each as it ends, from the step it reached (a new project is chosen only when none is open). `build`
  runs `tinker task TASK --workdir FOLDER`, and `tinker resume --workdir FOLDER` once the folder keeps a run.
  `feature` runs `tinker add FEATURE`, and resume once its cycle exists, only for a project that built
  (`done`). `reflect` makes one call, keeps its lessons through `add_lessons` (**KNW-4**), and keeps its
  `focus` for the next choice.
- **EXR-5** `measured(folder)` reads the project's own database: its status, its minutes (every session's wall
  time), its model calls, the retried ones (attempt 2 and later), reply tokens, spec points passing, parked and
  in all, README examples that failed, and the `slowest` steps (a step is its call's first word, so no file is
  named). `problems` lists, at most `REFLECTION_PROBLEMS`: what nothing made pass, failed README examples,
  failed, unusable and cut replies, and the warnings the runs said.
- **EXR-6** The exercise gives way as every job does (**JOB-8**): pushed back, it stops its build as Ctrl-C stops it (it
  saves itself), and goes on from where it was when it is the head again. A run an exercise started (its build) is not a
  job (**JOB-1**): its tracker goes in the exercise's job as `build` (**PRJ-14**), which only the exercise reads, so it
  is never among what runs, and the conversation's status shows the exercise when nothing else runs (looked at every
  `STATUS_LOOK_SECONDS` seconds, so it moves on by itself). The exercise's tracker shows its build's: its step after the
  exercise's, what the model writes now, the spec points passing and the latest line, and a practice project's steps
  only. As a conversation starts (`adopt_exercise`), it keeps up the message of an exercise whose job runs and whose
  tracker does not say it `reports` by itself (`Attached` says so), in the conversations its message is in (none: they
  see only the status), and an exercise whose job ended without being stopped (`Jobs.lost`: killed, the computer
  restarted) goes on as `resume #N`; either way its message is taken out and sent anew at the bottom. While it listens,
  it adopts again an exercise that went on by itself.
- **EXR-7** Ctrl-C or `stop #N` stops an exercise's build, keeps everything, and ends `stopped` with how to go on
  (`resume #N` or `tinker exercise LANGUAGE`). `tinker exercise` takes a language or `status`. `exercise status` shows
  each exercise: its job's state (running, queued or stopped), its focus, each recent project's measures, and what it
  does now. In the conversation, `exercise LANGUAGE` (or `resume #N` of an exercise's job) starts it as a tinker of its
  own that outlives the conversation, its progress in its one message, in the conversation that started or resumed it:
  every exercise has the same one (its ids kept in the home's `activity`), started, stopped (`stop #N` shows only there)
  or resumed, and the person's `exercise LANGUAGE` message is taken out; an exercise pushed back by another hands it its
  message, and gets it back when it goes on (the conversation adopts it again). One that ends before it keeps a tracker
  shows the last lines it printed.

## build.session (SES)

- **SES-1** `Session` is what every phase works through: the model, the project, its workspace and toolchain,
  the knowledge, the web plugin, the run's options (`web`, `confirm`) and its tracker. `Worker` and
  `Phase` take it, and nothing else, from the run, and reach the model, the project and its files
  only through it.
- **SES-2** `Session.setup` runs setup only when the setup commands or config files changed (or when forced), and it
  prepares `.env`. `run_all_tests` runs the suite once per state of the project's files. `note` keeps the last 30
  problems. `ask_until_usable` gives the value, and ends with `SystemExit` when no reply was usable. `format_code` drops
  a formatter that fails. `save` keeps the project and gives the tracker the passing count.
- **SES-3** `knowledge_parts(*phases)` gives as optional parts the lessons (principles scoped `any` or to the language)
  and the learned items: the language's proven facts and the chosen topics' facts and principles, plus the person's
  commands for the toolchain, and first the person's traits (**REM-16**) for the request and the spec. A lesson for code the project lacks stays out like a learned item (**PLN-3**), and a
  principle shown as a lesson is not shown again among the learned items. It records each item it shows in the cycle's
  `used`, with the prompt phases it was shown in; a learned principle as `Item("principle", id)` (**PRI-7**), so the
  build proves or retires it (**PRI-5**). A prompt that writes code or tests is also told the checks they must pass: the
  toolchain's lint command, when it has one. `failed_phases(phase, stopped)` names the prompt phases whose knowledge a
  failure in that phase disproves: toolchain and config for setup, the final review or a tooling problem (`stopped` of
  kind `tools`); code and config when the project did not build (kind `build`); code, tests, design and spec for verify;
  none otherwise.
- **SES-4** `Session.knowledge` is for the project's language. Before the spec names it, it is for the
  language the request names (`Knowledge.named_in`: the first it names of the languages Tinker knows), and
  Python only when it names none.
- **SES-5** A `Phase` says for itself what the cycle shows of it: its `NAME` (the phase it does), its
  `title(cycle)` (the spec phase adds `project` or `feature ID`), its `outcome(cycle)` once done (the points to
  test, the files, the tests and files written, the spec points passing; empty for the others), its
  `after(cycle)` (verify formats the code, review shows the plan) and whether the cycle waits for confirmation
  after it (`confirms`: review and reproduce).

## build.plan (PLN)

Recall, the spec, the design and the contracts where files meet, and their review.

- **PLN-1** `Recaller`. With nothing learned and no web, it makes no call and uses no topic. Without the web, it uses
  the topics the request names or is close to. It keeps the chosen topics' items (**KNW-3**) in the project: tools and
  machine facts first, then a language's rules, then the other facts and principles. The project's learned language is
  always used.
- **PLN-2** With the web, recall makes one call that names the learned topics to use and up to
  `learn_missing` new topics to learn (one per slug). Those are learned first, and they come first in the
  cycle's topics. When the call fails, the cycle goes on without learned topics.
- **PLN-3** A topic is used when the request names it, by its name or by its language without a version, or is close to
  it in meaning (`TOPIC_RELEVANT_SIMILARITY`, when embeddings are there). What the project does not need stays out of
  its prompts (`inapplicable`), proven or not: a rule, principle or lesson for some code (its `when`) until the spec
  reply names that code among the listed `situations`, and anything that names a tool `unavailable_tools` gives.
- **PLN-4** `Working.mistakes(text)` checks each chain of plain arithmetic (`=`-joined; `× ÷ − x` allowed). It
  reports each part whose value is not the chain's last value, within that value's rounding. A chain that goes
  on (`…`) may be truncated.
- **PLN-5** `SpecWriter.traced(source, request)` is true for `"setting"`, or when at least 60% of the source's
  words of 3 or more letters are in the request. Brackets in the source are ignored.
- **PLN-6** `SpecWriter.runs_program(text, entry, run)` is true when a criterion calls `main(` or the entry
  module, names the run command, reads as a command line that prints, or speaks of running, input, output or
  the exit code.
- **PLN-7** `SpecWriter.read_spec` drops a criterion not traced to the request, and needs at least one. It
  sends back wrong working (at most twice). It needs each test in a test file of its own, an entry that is one
  of the files, and (for the project itself) a criterion that runs the entry program and a toolchain without
  problems. A test file the plan does not list is taken as the one it lists with the same stem, or as the only
  one it lists. It defaults the language to Python. It leaves out a planned settings file (`.env.example`)
  when no criterion is about a setting. The spec's prompt shows what was learned for the spec, the design, the
  config files (which it plans) and the toolchain.
- **PLN-8** `SpecWriter.take` adds the criteria, puts the files into the design in build order (a new project
  gets a `README.md`), sets the toolchain and the entry, keeps the cycle's non-goals, constraints and data, and
  marks the cycle specified. When a user starts a file but the toolchain has no run command, the toolchain is
  asked for again. A cycle already specified is not planned again. A plan the person will confirm is a quick
  draft.
- **PLN-9** `SpecWriter.amend` replaces the cycle's criteria with the amended spec, numbered from where they began,
  records the amendment and what changed (`+ ~ -`), and leaves the spec as it was when the model gives nothing usable.
  The cycle then plans its design and review again. `asked(cycle)` is the request, followed by each amendment the person
  made.
- **PLN-10** `Designer.order` puts config files first, then templates and code, each after what it uses, and
  tests and docs last. `read_toolchain_data` needs a run command when a user starts a file, and rejects a
  toolchain that has problems. `give_templates_a_renderer` gives an unused template to the code file whose role
  names it, or else to the entry. `drop_adapter_criteria` removes the criteria about an adapter.
- **PLN-11** `ContractWriter.order` puts each code file after the code it uses. `needed` is true for a file
  another code file or template uses, or one that renders a template. A file nothing uses, with no criterion,
  that is not the entry, is a marker. `write` sets the contract and adds the files it says it uses.
- **PLN-12** `InterfaceReviewer` checks only the files that use two or more contracted code files. It applies
  the corrections, checks the changed files again, and keeps its findings in the cycle's `review`.
- **PLN-13** `after_what_they_use(starts, uses, known)` orders the paths so that each comes after the paths it
  uses. It goes depth first from the starts, in their order. A cycle is broken where it closes. A path that is
  not known is left out.
- **PLN-14** `groups_fitting(items, room, size)` keeps the items in order, in groups that each fit `room` (each
  item takes `size + 1`). An item larger than the room is a group of its own.

## build.code (BLD)

Setup, the tests, the code, and fixing until every test passes.

- **BLD-1** `TestWriter` writes the missing tests, `TESTS_PER_CALL` per call. A test file that already holds
  tests is never rewritten: new tests go in a new file next to it (`test_x_2.py`), and their criteria follow
  them. A rewrite that loses a test is reverted. A corrected criterion updates the spec. A test that could not
  be written counts against its criterion.
- **BLD-2** `TestTool.ran_empty` is true when a test command, run before any test exists, exits 0, or says it
  found no test, or prints nothing that looks like an error. It is false for exit codes 126 and 127 and for a
  timeout. `works()` is true when setup, the test command and the linter run. A linter that is not installed
  is a tooling problem, and so is a one-test command that answers a made-up test name the same way as a real
  one.
- **BLD-3** `ToolchainRepair` replays a fix learned for exactly this failure, with no model call. Otherwise one
  model call may change only config files and the commands, and a fix that only made new files and commands is
  kept to replay.
- **BLD-4** `CodeWriter` writes the missing config files first, in one call. Then it writes one call per code
  or template file, in design order. A marker file is written empty, with no call. A new file goes where the
  design says. A file more than twice `MAX_FILE_LINES` long is asked for again, once. `wiring_problems` names
  each used file the code never mentions.
- **BLD-5** `Verifier.make_it_build` runs setup and the toolchain's check, and while the project does not build it asks
  `BuildFix` for a fix, up to `BROKEN_BUILD_FIXES` times. `BuildFix` may change only the existing files it showed, and
  never a test.
- **BLD-6** `Verifier.run` gives True when every criterion passes. A failing criterion gets fixes until they
  stop making progress, then a review against the plan (`ladder`); a test file that does not load, or fixes
  that broke other tests twice, go straight to the review. A criterion that still fails is parked, and its files
  go back to how they were. A criterion that fails the same way as one already parked is parked at once.
- **BLD-7** A run stopped in the middle of a criterion leaves a restore point in the project's database. The
  next run puts the files back from it. `failure_key` ignores the test's own name. `roll_back` also drops the
  files created since.
- **BLD-8** `FixAttempt`. A fix changes only existing files that are shown, and never a test. A review may
  change the test and add new files next to it. A reply of `TEST WRONG` blames the test and changes nothing. A
  change that breaks a passing test is reverted, and that test is kept.
- **BLD-9** `BugReproducer` needs a new test file, given as `<file>::<name>`, and a test that fails now. It
  writes the test for the report and each amendment (`asked`). A report no test can show is dropped with its
  test, and the cycle closes as not reproduced.

## build.finish (FIN)

Tidy, the README, the final review and the lessons.

- **FIN-1** `Tidy.findings(output, path)` counts the problems located in a file. `said_about` keeps the
  output's blocks that name the file. `reported` lists the files with findings, the most first.
- **FIN-2** `Tidy` gives each file the linter reports one call, with the file as numbered lines. A change
  stays only when the linter finds less in that file, every passing test still passes, and every test is still
  there.
- **FIN-3** `ReadmeWriter.examples(text)` gives `(command, expected lines)` for each `$ command` in a console
  block of the Usage section.
- **FIN-4** `ReadmeWriter.compare(expected, output)` ignores whitespace and skips lines with `...`. A `<placeholder>`
  matches any value, and the value is kept. An expected line matches only a whole output line: `80.33` does not match
  `80.33000000000004`, and `7` does not match `17`.
- **FIN-5** `ReadmeWriter.read` needs features and at least one usage example. It keeps at most
  `MAX_USAGE_EXAMPLES` examples. A run command is served when the reply says so, or when an example talks to
  localhost.
- **FIN-6** `ReadmeWriter.text` writes: the title, the overview, the features, getting started (the `use`
  commands, how to run it), usage as console sessions, the settings (from `.env.example`), and development
  (setup, activate, tests, format, lint).
- **FIN-7** Every README example runs as a person runs it: after the `use` commands, with a server started
  first when the app serves. A failing example gets up to `EXAMPLE_FIX_ROUNDS` fixes, to the code or to the
  README. A fix stays only while every passing test still passes. What still fails is kept in the cycle's
  `readme_failures`.
- **FIN-8** `FinalReview` passes only when: setup runs afresh, the whole suite passes twice, the suite ran
  tests, and every criterion's test is there and passes. Otherwise it says what is wrong.
- **FIN-9** `LessonWriter` proves the knowledge the cycle used, and counts a finished project and keeps its
  toolchain once. With no problems noted, it makes no call. Otherwise it keeps at most 3 new lessons
  (**KNW-4**), giving the project's files and folder as the names a lesson must not have, and clears the noted
  problems.

## build.cycle (CYC)

- **CYC-1** `CycleRunner.run` runs the phases of the cycle's kind from the saved one, in order, saving after
  each, each by its phase class (`PHASE_CLASSES`, one per name in `PHASES` and `FIX_PHASES`), and runs a done
  phase's `after` (**SES-5**). A run with `--web` that is past recall recalls first. It gives `blocked` when a
  phase stops, and then disproves the knowledge used in that step. A phase that stops for a reason gives it as
  its result, `Stopped(kind, reason)`: the tools do not work (`tools`), the project does not build (`build`),
  the bug was not reproduced (`unreproduced`) or the final review failed (`review`). The runner keeps it, and
  the run's end says why from it. A phase that stops with parked criteria gives False. It gives `awaiting`
  after a phase that `confirms` when the cycle waits for confirmation (**CLI-8**), and `done` otherwise. Each
  phase done says its `outcome` to the tracker.

## tinker (TNK)

- **TNK-1** A subsystem has `COMMANDS`, the command words it serves, and `handle(words, voice)`: given the
  command word and the words after it, it parses them, decides, works and reports through the voice (**MSG-11**),
  its jobs through `TrackedWork` (**PRJ-19**). The subsystems are `Shelf` (`read`, **RDG-14**), `Mind`
  (`memory`, **REM-7**–**REM-10**, and `dream`, **DRM-8**, **DRM-9**), `Skills` (`skill`) and `Practice`
  (`exercise`, **EXR**); each is a `Subsystem`, built with `yes`, the person's `--yes`, which a deletion it asks
  for takes (**SET-8**), and the command's start time (now by default), from which its tracked work is timed. An exercise's job attaches its tracker to the chat (**CNV**) after its setup, before its work.
- **TNK-2** `Tinker(yes)` maps each command word to the subsystem whose `COMMANDS` holds it, and
  `handle(words, voice)` hands the words to that subsystem. `Commands` hands `read`, `memory`, `dream`, `skill`
  and `exercise` to it with a `TerminalVoice`; what the person sees is unchanged.

## logger (LOG)

The trace of what Tinker does, for performance work and spec corrections. It wraps chosen methods from outside;
no other module imports it or changes for it, and deleting it with its one call in `cli` leaves Tinker as it was.

- **LOG-1** `Home.tinker_log()` is `tinker.log` in the home. `TraceLog.write(text)` appends one line of plain
  text in a single write, under a lock, so threads and processes never mix lines. The path is asked of `Home`
  at each write. Before the first line of a day in `tinker.log`, from any process, it writes the day line
  `── YYYY-MM-DD ──`: a log missing or last written on another day gets one, any other none.
- **LOG-2** Before a write, a `tinker.log` of `LOG_ROTATE_BYTES` (20 MB) or more is renamed to a unique name
  and zipped as `tinker-STAMP.log.zip` in the home (STAMP `YYYYmmdd-HHMMSS-PID`), and the renamed file deleted;
  the next write starts a new `tinker.log`. A process that loses the rename to another skips the rotation.
- **LOG-3** A line is `HH:MM:SS.mmm [PID] `, two spaces for each watched call of this thread it runs inside,
  then a sentence. Values in a sentence are given in full, never cut.
- **LOG-4** `WATCHED` lists the watched methods, each with its sentence in `logger`. A step writes a line when
  it starts and one when it ends, with its seconds; a fact writes one line when it ends, with its result and
  seconds. A step or fact that raises ends with `failed: Type: message` and its seconds. Steps:
  `Commands.run` and `ProjectRun.execute` (the command and its arguments), `run` of every subclass of `Phase`
  (the phase), `Model.ask` and `Ollama.chat` (the model asked, the messages, options, think and keep_alive;
  the reply at the end), `Ollama.loading` and `Talk.warm` (the model loaded), `Workspace.run` and
  `Workspace.start` (the project command), `Internet.search_all` and `Internet.fetch` (the query or address),
  `channels.connect_by_address` (the host; at the end the address reached and whether by IPv4 or IPv6),
  `Desk.run` (the conversation), `Desk.handle` (the channel and what the user asked), `TelegramChannel.send`
  (the chat and the text), `Desk.close_channels` and `Desk.unload_models`. Facts: `Store.get`, `Store.put`
  and `Store.append` (the table, the key, found or not, and the value; none for the `embeddings` table), and `dreaming.reply_read` (the object read
  from a quick reply of a dream or interview, so a reply that cannot be read ends `failed` with why, and a note `Quick reply unread` keeps the error and
  the raw reply). A value of `channel_secrets` is
  masked: a dict keeps its keys with each value written `***`, any other value is written `***`.
  A `Store.get` whose line, but for its seconds, is the one this process last wrote for that table and key
  writes nothing, so a value read again and again unchanged is written once.
- **LOG-5** `install()` writes `Tinker is starting: tinker ARGS`, wraps each watched method once, follows `say`
  so each message is written as `Said: TEXT`, and writes `Tinker stopped` when the process exits; installing
  again changes nothing. `uninstall()` puts every original back and stops following and the exit line. A
  wrapped method returns and raises exactly as the original.
- **LOG-6** A failure to write the log never stops Tinker: the call's result or error is kept and the line
  dropped.
- **LOG-7** Opening the home installs the logger, always, so every command that opens it logs: the
  conversation, talk commands, channels and every other command.

## cli (CLI)

The main system: the command line, one run, and the cycle of phases.

- **CLI-1** `Cli.parse`. Every command is a word (`tinker task …`). An unknown command is an error. `confirm`
  runs as `resume` (of the plan that waits, **JOB-5**). A project is named only as `@ID` or `@folder`, before
  the command's words. `--workdir` defaults to `.`, except for `task`. A task's words are joined, and a last
  word that is an existing `.md`/`.txt` file is its spec. `rename` needs a valid folder name. A learn's
  words are joined into one topic, unless `taught_command(words)` reads them as a command of the person's: one
  word, then `=` and the definition (`gs = git status`, no quotes needed), or two words whose second is quoted
  (it has a space) or `none`. An option a command does not take is an error.
- **CLI-2** `tinker help` lists every command by group, the options, and examples. With `TINKER_FORMAT=markup`, it lists
  what a chat can send, each command with its `/`. `tinker help COMMAND` shows that command's arguments, and an unknown
  command is an error.
- **CLI-3** `Commands`. `model NAME` of a model that does not embed uses it for every build at once, saying
  `Model in use: NAME`; one never measured runs on `STANDIN_SETTINGS` (**MOD-1**) and adds
  ` (measured when Tinker is idle)`, and is measured then (**MOD-31**); of an embedding model, it checks the model gives a vector and makes it the embedding model.
  `model calibrate NAME` measures a model that does not embed again, and changes no model in use. `model recipe` prints
  the recipe, and `model recipe all` measures the models it lacks first (**MOD-29**). A NAME Ollama does not have is
  refused, with `tinker model` to list them. `model` and `model calibrate` with no NAME, on a terminal, print the recipe
  (**MOD-28**) and open a select box (**MSG-8**) on the rows (**MOD-27**), and the one chosen is taken as the NAME; a
  cancel changes nothing. `model` offers every model, the measured ones plain, the rest dim, starting at the one in use;
  `model calibrate` only the general ones, all plain, starting at the one in use, and picks before its job starts. Not
  on a terminal, they print the recipe and the rows; a chat with buttons asks with them (**CNV-11**). `runs` lists the
  runs, newest first. `status [@PROJECT]` shows the project's criteria and its open phase (in a chat, `status` alone
  shows what runs, **CNV-9**). `rename` renames the folder of a project whose plan waits, and its pointer. `config`
  shows the settings, and `config KEY VALUE` sets one.
- **CLI-4** `Doctor` checks Ollama, the model, the embedding model, the web and the command. It exits 1 only
  when a required check fails.
- **CLI-5** `tinker log [@PROJECT]` shows what the project's last runs said. `--calls` shows its model calls
  and details instead.
- **CLI-6** `tinker learn NAME = DEFINITION`, `tinker learn NAME "DEFINITION"` (or an alias in the person's
  shell) keeps the command, with no model. `tinker learn WHAT` needs a model in use (**MOD-1**), checked before anything
  is loaded, and an embedding model (PREFLIGHT, **LRN-3**). Learning nothing ends with an error. However it
  ends, it prints the time it took (`Time taken: 8m 34s`). It keeps a `Tracker` as a run does: its messages,
  what the model is doing (in plain words), its steps and its end (learned, with the summary, or why it
  stopped), so a chat that started it shows them; its last state stays in its job. `tinker research TOPIC` is
  the same, with its own steps: it researches the topic (**KNW-17**) and ends with its answer (**KNW-21**) as
  the ending's `text`.
- **CLI-7** `ProjectFolder.make(task)` makes a new folder in the projects folder. Its name comes from the model
  (when it is valid) or from the task's words, and it gets `-2`, `-3` … when the name is taken.
- **CLI-8** A run works on one cycle. For `add` or `fix`, that is a new feature or fix cycle, recorded in the
  run's `features`. Otherwise it is the unfinished cycle, or else the project's own (`base`). A new cycle waits
  for confirmation only when the run was given `--confirm`, and keeps that for the runs that go on with it.
- **CLI-9** `tinker task` builds straight through ([The cycle](#the-cycle)). Given `--confirm`, it prints the
  plan to confirm and ends `awaiting` (**CLI-8**, **PRJ-13**). A run that stops (`blocked`) says why and how
  to go on.
- **CLI-10** `main()` ends a run cleanly: Ctrl-C ends with `Interrupted.`, and Ollama and file errors end with their
  message, never a traceback. A closed terminal and `SIGTERM` end it as Ctrl-C does. However it ends, it unloads no
  model: a model stays loaded until its `keep_alive` idle time is up. A chat, however it ends, unloads the model in use
  and the embedding model, so none of its jobs' models stays in memory after it.
- **CLI-11** Built end to end: `tinker task` with a model that answers like a real one builds a project in its
  folder. Each spec point gets a test, the code passes them (a wrong first version is fixed by the verify
  loop), the README's examples run, the final review passes, lessons are kept, SPEC.md is written, the run is
  pointed to from the home and the exit code is 0.
