# Tinker 🔧

Tinker is how CodeForge builds software today.

> 🌱 **This will change.** Today Tinker builds with AI, because that is the best tool of our time.
> Tomorrow the best tool may be something else, and Tinker will change with it. Our values will not.

Tell Tinker what you want. Tinker plans it, builds it, tests it, and learns something new every time.

- 🧠 **Plans first.** Every detail is thought through before any work starts.
- 🧱 **Builds small.** Simple pieces that work well together.
- ✅ **Tests the goal.** Checks the result the way a person would use it.
- 📒 **Remembers.** Each run makes the next one faster.
- 🔁 **Any model.** Switch the AI whenever you like.
- 💬 **One conversation.** The terminal and a chat app are the same Tinker.
- 🗣️ **Speaks plainly.** Every command says what it does in plain words, the same in the terminal and
  in a chat. The technical details (tokens, timings, settings tried) go to the log.

## What You Need 🧰

- Python 3.15 or newer (check with `python3 --version`; on a Mac, `brew install python`)
- macOS or Linux (on Windows, use [WSL](https://learn.microsoft.com/windows/wsl/))
- [Ollama](https://ollama.com)

## Install 📦

```sh
git clone https://github.com/Aslamkv/codeforge
cd codeforge
./install.sh
```

This links `tinker` into `~/.local/bin`, so you can run it from any folder.
To update later, just `git pull`. The link always points at the latest code.

## Web Search 🌐

Tinker searches open search engines that need no account and no key:
[Mwmbl](https://mwmbl.org) for the web at large, and [Wikipedia](https://en.wikipedia.org) and
[Wikibooks](https://en.wikibooks.org) for overviews and tutorials. The model plans each search (its words,
engines and number of results) and the plan is kept, so the same need is not planned twice; a learn's first
search, from the topic alone, asks every engine. The engines are asked at once and their results mixed by
rank, so one that is down does not stop the others. Pages are read straight from their sites, in parallel.

Tinker uses the web as you would: a few searches at a time, a small limit for each engine, only the pages
its searches found, never a crawl. It only goes on the web when you ask: `tinker learn`,
`tinker research`, `tinker teach`, a run with `--web`, `tinker read` of a link, or `tinker exercise` of a
language it has not learned yet. Offline, it says so once and goes on with what it has.
`tinker doctor` shows the engines it searches.

## First Steps 🚀

Check that everything is ready (it tells you how to fix what is missing):

```sh
tinker doctor
```

Pull a model and use it. It works at once, on safe stand-in settings, and is measured the next time Tinker is
idle, in a few minutes: how fast it reads and writes, how much it takes in and replies, and 8 test tasks from
easy to hard, the same for every model (up to 3 tries in 2 minutes each, stopping at a level where it solves
neither). Its ending, a plain summary with exact figures in brackets, kept in its history, shows in every open
chat. If the measurement fails, the model stays in use on the stand-in settings until you measure it again:

```sh
ollama pull qwen3
tinker model qwen3
```

Measure a model again, without changing the one in use:

```sh
tinker model calibrate qwen3
```

To learn (`tinker learn`, `--web`), Tinker also needs a small embedding model. `model` checks that it gives a
vector, then uses it for embeddings:

```sh
ollama pull qwen3-embedding:0.6b
tinker model qwen3-embedding:0.6b
```

Leave out the name to list Ollama's models, general ones before embeddings, each with what was measured
(`in use · writes ~19 words/s · reads ~225 words/s · solved 5 of 8 · 1 after a retry · ~40s an answer`), and,
with two or more measured, the smartest and the fastest above. On a terminal or typed alone in the chat, it is
a select box (up, down, Enter, Esc) starting at the model in use, unmeasured models dimmed:

```sh
tinker model
tinker model calibrate
```

Plain `tinker` with no model in use opens that select box at once; with none pulled yet, it shows how to get
one (`ollama pull NAME`, then `/model NAME`).

See the recipe alone, from the models that solved a test task: the smartest (most solved, then fewer
retries, then quicker answers) and the fastest (shortest time to a correct answer), as `🧠 Smartest: qwen3 (solved 7 of 8 · ~80s an answer)` and `⚡ Fastest: gemma3 (~20s an answer · solved 5 of 8)`:

```sh
tinker model recipe
```

Measure every unmeasured model in turn, then print the recipe. A model measured on older test tasks reruns
only the tasks. The model in use stays, and a failed measurement goes on to the next:

```sh
tinker model recipe all
```

## Build 🔨

Build something new. It gets its own folder in `~/Projects`, named after the task (`calc-py`), and
Tinker builds it straight through:

```sh
tinker task a calculator in Python
```

It says each step as it goes, and how long it took. While the model works, one line is redrawn in place with
what Tinker is working on and for how long:

```text
📝 Plan: the spec (project)
   📋 Language: Python; 3 criteria; files: calc.py, test_calc.py, README.md
   ✅ Spec written (42s)

🔁 Verify (until every test passes)
   🎯 C2 (2/3 pass): calc.sub(5, 3) is 2
      ⠋ Making C2 pass: calc.sub(5, 3) is 2… 1m 4s (64s)
   ✅ C2 passes (3/3 pass)
```

See the plan first (in the conversation, `tinker` alone, it always waits). Build it, or change it
first (it waits again). Name the project with `@` and its folder or ID:

```sh
tinker task a calculator in Python --confirm
tinker confirm @calc-py
tinker amend @calc-py also handle negative numbers
```

Give its folder another name before it is built:

```sh
tinker rename @calc-py calculator
```

Build from a spec you wrote:

```sh
tinker task a calculator in Python --spec plan.md
```

Look up the web while building (every run takes `--web`: `add`, `fix`, `amend`, `restart` and `resume` too):

```sh
tinker task a weather app --web
```

Forgot a project's name? List every project, newest first:

```sh
tinker runs
```

Add a feature, or fix a bug (inside the project's folder, `@calc-py` can be left out):

```sh
tinker add @calc-py a history of past results
tinker fix @calc-py typing 2/0 crashes, it should say "cannot divide by zero"
```

See how a project is going, and what its runs said (or its model calls and the details):

```sh
tinker status @calc-py
tinker log @calc-py
tinker log @calc-py --calls
```

Go on with a project's run that stopped, or build a project again from scratch (it asks first):

```sh
tinker resume @calc-py
tinker restart --workdir ~/Projects/calc-py
```

## Talk 💬

Talk with Tinker. Every command works here, and anything else is a normal chat. A command starts with `/`,
as in `/status`; words that ask for one (`clear the chat, please`, `show recipe`) run it at once, though a
deletion still asks first and a build still waits at its plan. The same goes for skills: `I have an alias mgen,
use it to generate images` learns it, and `generate an image of a shark` then runs it. A question about what
Tinker has, like `which model is in use?`, is answered in words, and so is how to use one of its commands
(`how do I learn a skill?`). A chat answer is words only: when you ask for something done or looked up now, it
offers `/instruct` for it, which asks first. `/exit` (or Ctrl-D) ends it; `/reboot` swaps in a fresh Tinker at
once, so code changed since it started takes effect, while jobs go on:

```sh
tinker
```

On a colour terminal it opens with a banner: the model, the embedding model (`embedding none` when none is
set), the projects folder and the chats it listens on. Each chat opens cleared, with the same lines as a
message above the status, and is cleared again when Tinker ends, leaving only the `not listening` status.
`/model NAME` clears the chats and the terminal and shows the banner anew. The prompt, with a rule over it (redrawn when the window resizes),
follows the output down to the bottom row; then older lines scroll into the scrollback.
The prompt edits like a shell: left and right, a word at a time with Alt (or Ctrl on Linux), Home and End
(or Ctrl-A and Ctrl-E), Backspace and Delete, Ctrl-U and Ctrl-K to clear to the start or the end, and Ctrl-W
to delete the word before. Up and down bring back the lines you typed before, even from an earlier session.
Ctrl-C clears the line, or quits on an empty one. When Tinker prints while you type, your line and the menu are drawn again under it.

Typing `/` lists the commands under the prompt, narrowed as you type (names starting with what you typed
first, then names holding it):

```
› /re
› /restart [--yes]  build this folder's task again from scratch (asks first)
  /rename [@PROJECT] NAME  rename the folder of a project whose plan waits
  /research TOPIC  the web researched in depth, its facts checked across sites, and kept: slow
  /read FILE | URL  keep a book, an article or a document on the reading list
```

Up and down pick one, Tab fills it in, Enter sends a command that takes no words or is fully typed (or fills
one that does take words), and Esc closes the list. A command's next word is offered the same way:

```
› /model r
› /model recipe  the models Ollama has, and the one every build uses
```

Your lines show again highlighted and Tinker's messages are marked with a steel blue `●`. While it works, a
`✻ Tinkering…` line above the prompt, a glow moving across the word, shows the time, the tokens, how long
the model thought and the current step:

```
✻ Tinkering… (1m 4s · ↓ 1.2k tokens · thought for 12s) · 🧠 Learning about purpose (1 of 6)
  📊 3 page(s) read · 12 fact(s)
  … Read 2 of 6 page(s) found
```

The time counts from the job's start, matching the `Done in` at the end. Before its own steps, a job says
how it gets started: `🚀 Getting Tinker ready`, `🧭 Working out how much thought your request needs`, and
`📦 Loading the model into memory` only when the model isn't loaded yet.

The dim lines under it (the tally and the latest news) update in place; each finished step appears once.
Only the one who asked for a job, here or in a chat, follows it this way; everyone else sees Tinker's
status, such as `working on X`. `NO_COLOR=1 tinker` turns all of that off.

Or say one thing at a time:

```sh
tinker chat what makes a good unit test
tinker research the newest Python release
```

Ask about this computer and the answer comes at once, with no model: `time`, `date`, `disk`, `ram`,
`battery`, `uptime` or `network`, each one fixed command that changes nothing, giving one short line:

```sh
tinker system ram
# 🧠 RAM: 21 GB available of 24 GB (14% used)
tinker system
```

`tinker system` prints every check, one line each; a check this computer can't answer says
`⚠️ Battery: couldn't check on this computer`. In the conversation or a chat, `time`, `/system disk`,
`ram usage` or `what is the time now?` answer the same way, and the model asks for a check when your question
needs one. `ram` is the computer's RAM; `knowledge` is what Tinker learned.

Run a project you built (the last one, by default) with its arguments:

```sh
tinker run add 5 2
tinker run @calc-py add 5 2
```

In the conversation or a chat, give it input after `<<<`: `/run @calc-py <<< 2+2`.

### Instruct 🛠

Ask Tinker to do something on this computer, in the conversation or a chat:

```
› /instruct list the biggest files in Downloads
● I think you meant to do it like this:
    du -ah ~/Downloads | sort -rh | head -20
  Am I right?
```

`/instruct WHAT` makes instruction #N and goes inside it; the prompt becomes `🛠 #N Title ›`. Asking in plain
words (`how much space do my photos take?`) goes there too, and so does a message that could be either a
question or something to run. A program you name that Tinker doesn't know yet is looked up first (its
`--help`). Each proposal is one command line, shown with what it does, what it touches and how to undo it (a
line that only looks has nothing to undo). Asked about open readings (`collage these photos`), it uses their
real paths; a line that spans several lines, names a program not installed, a sample path (`path/to/…`) or a
file that isn't there is asked for once more before you see it. `/confirm` (the "✅ Run" button on Telegram) or a `yes` in words runs
it, `/cancel` or a `no` drops it; anything else you send either changes the request and gets a new proposal, or
drops it quietly and is taken as your next request. A read-only line shaped like one that worked before (or one of Tinker's
starters: free disk space, a folder's size, the biggest files) runs at once. A problem with no clear fix
(`my downloads folder is a mess`) gets a line that only looks.

Inside, the instruction stays open after a run: a follow-up can use the last output, and each instruction keeps
the folder its last run ended in (it starts in `~`). `/leave` (or "🚪 Leave") goes out, `/instructions` lists
them with their last run's state, and `/instructions #3` goes back inside #3. A run that worked after you
corrected the request is remembered, so the next one like it is right the first time.

A run is a process of its own: Tinker stays free while it runs, and it goes on if Tinker quits. Its result is
posted to the chat that confirmed it when it ends, even after a restart. A run that worked and printed only the
paths of files it made (an image generator, say) sends those files to that chat too. Each run's files are in
`.tinker/instruction/N/R/`: `run.sh` (runnable by hand), `output.log` and the backups. A line that needs a
terminal or typed input fails, and Tinker says why.

While a job runs, just ask: a chat or a command line pauses it (it saves itself), answers you, and the job
goes on (see [Jobs](#jobs-)). A skill that needed the whole memory isn't paused: your chat waits for it, and
says so.

## Chat Channels 📡

Talk to Tinker from Telegram, and follow there every task you start from it.

1. Make a bot with [@BotFather](https://t.me/BotFather) and copy its token.
2. Add it. Tinker asks for the token, then asks you to send the bot a message, to pair your chat:

```sh
tinker channel add
```

3. Turn it on, then listen (plain `tinker` in a terminal listens too):

```sh
tinker channel enable telegram
tinker channel start
```

Only your paired chat is listened to. Each of the bot host's addresses gets a second to connect and one for
TLS, so a broken IPv6 route falls to IPv4 at once; the family that answers is tried first after that. The
terminal's banner names each chat (`chats Telegram`), and each change of its state prints a dimmed
`Telegram · STATE` line (`connected (IPv4)` or `unreachable: REASON`).

In a group, Tinker answers only messages addressed to it: starting with `t ` (`t status`) or `@handle`, a
command like `/status@handle`, or a reply to one of its messages; pairing a group needs `t hi` too. A bot that
is not the group's admin sees `t ` messages only with privacy mode off (BotFather's `/setprivacy`). Manage your channels (removing one
asks first; `--yes` skips that):

```sh
tinker channel list
tinker channel disable telegram
tinker channel remove telegram
```

At plain `tinker`'s prompt, `/channel add`, `/channel remove` and `/channel start` run in place too, and a
channel enabled or started there is listened to at once. Asking there in words, like `add a telegram channel
called jarvis`, adds, enables and starts it in one go. A chat answers them with the command to run in a
terminal: a channel's token would land in the chat's history, and pairing needs the terminal.

Type `/` in the chat to pick any command from the bot's menu. A command starts with `/`; anything else is a
chat, and a `/` with a name Tinker doesn't know is answered with a pointer to `/help`:

```text
/status
/runs
/model qwen3:8b
```

Send `/model` or `/model calibrate` alone and Tinker answers with the models' rows and a button for each;
tap one to choose it.

Attach a book, an article or a document to the chat, and Tinker reads it: see [Read](#read-).

The chat stays tidy. Tinker's status is one message at the bottom of the chat, replaced by each new one,
even after a restart. Each task the chat asked for has one message; a task started elsewhere shows only in
the status. Quick looks like `/jobs` or `/help` go after two minutes, your question once Tinker answers it,
everything else after a day. Nothing is lost: Tinker keeps a history of what it showed.

```text
/history         # what the chat showed, newest first, with what you asked
/history 2       # the next page
/history #12     # show #12 again
/clear           # empty this chat, or the terminal, now (the history stays); /clear chat too
/clear history   # forget the history too (asks first)
```

`tinker history` shows the same list in a terminal. For privacy, `/clear history` deletes everything Tinker
kept of the chat. Your projects, runs and jobs stay.

## Learn 🧠

Teach Tinker a language, a tool, or a whole domain (it reads the web, and keeps what it learns). No quotes needed:

```sh
tinker learn rust
tinker learn Python 3.14
tinker learn food bank inventory
```

A domain is learned like a tool, and any topic is taken, even one the model does not know or that is not
about code: learning is how it finds out. To research one, its facts checked across sites, use the slower
`tinker research`. Its first round reads the topic's own article first; each round skips results off the
topic and reads 6 pages, then 4, keeping what its questions ask. A round that finds nothing searches each
question again as written, so a research finds nothing only when every round did. The model works at the
request's thinking level (see Settings). A research is kept as facts and findings, not principles.

A language or a tool is learned mainly from its own documentation, for your installed version (a
language's tools too: its test runner, formatter, linter). The first time takes a search for what it is,
one for your version's documentation, one for each tool, and a few for what the documentation leaves
unanswered. The cleaned pages are kept per version, so learning it again searches for none of them. When the
web finds nothing (offline, nothing about the topic), it stops before the model does any work, says why and
keeps what it knew. Every web search and fetch is logged in `.tinker/web-requests.log`. The summary at the
end shows the versions installed here.

What it learns is kept as principles: when one applies, what to do, and why, each citing the pages or runs it
came from. Learning, reading, exercising and every build feed the same store, and only change it a step at a
time: a new principle, more evidence for one it has, one contradicted (retired, with why), or an exception. A
new principle is 🌱 until a build that used it goes well, and is retired when builds that used it go wrong.

Forget what learning keeps:

```sh
tinker clear docs        # the kept documentation: it is fetched again on the next learn
tinker clear searches    # the kept search plans: the model plans them again on the next search
```

Teach it a command of yours, which builds may then use (`=` says it is a command; a quoted definition works
too), and forget it again:

```sh
tinker learn serve = python3 -m http.server
tinker learn serve "python3 -m http.server"
tinker learn serve none
```

See what it has learned, a part at a time: `knowledge` lists the parts (each language, any language, each
topic, your commands) with what each holds, and every list comes 10 to a page. Each item has a short ID
that stays the same while it is kept, and ✅ when a build proved it, 🌱 when not yet:

```sh
tinker knowledge                      # the parts, and how many items are retired
tinker knowledge python               # one part: its details, then its items
tinker knowledge python principles 2  # its principles, the second page
tinker knowledge flask facts          # a topic's facts
tinker knowledge principles           # every principle, across all parts
tinker knowledge any retired          # what did not hold, and was retired
tinker knowledge show 5b94dc          # one item whole: details, sources, links, the runs that used it
tinker knowledge find pytest toml     # every item that holds all the words, retired ones too
tinker knowledge recent               # what was learned, newest first
```

Browsing changes nothing: `tinker teach` corrects an item, and `tinker clear PART` forgets a part.

See it as a graph you can explore in the browser: each principle, fact and fix linked to its language, and to
the runs that taught it, proved it or found it wrong (what did not hold is kept, greyed, with why). In a
chat, `knowledge graph` sends the page as a file to open on your phone:

```sh
tinker knowledge graph
```

Ask what it has learned. It answers just what you ask, from what it keeps first: its items, the kept
documentation and reading passages most about your question, and the installed versions of those topics.
What it adds from the model's own knowledge is marked "Not from what I learned", and an answer that depends
on your version names it:

```sh
tinker ask what is your current toolchain for python
tinker ask which lessons do you have about tests
tinker ask does sqlite support RETURNING
tinker ask how do I list a cargo project's dependencies
```

To be sure, it may run one check first and answer with what it printed ("I ran …, it printed …"): SQL in an
in-memory SQLite, or a command with a tool it learned and found on your machine, run in a [sandbox](#safety-)
from a new empty folder. Installers (pip, npm, brew, cargo install and the like) are refused, and without a
sandbox nothing runs. A refused or failed check is told to it once and its fixed check runs; if that fails
too, its first answer stands. An answer a check confirmed is kept in its topic (a tool or domain it learned;
a language keeps none) as a 🌱 fact, for `tinker teach` to confirm or correct. Asking changes nothing else.

Correct it when you know better, as many things at once as you like. Your own choices, marked with
**prefer** ("I prefer no mypy"), are honored as they are. Everything else is a fact, checked first with
commands that only show what is installed and with web pages about them. Once its facts hold, a change is
made: what you showed wrong is retired (kept, with why), the toolchain is corrected, and your lesson is kept
with its sources. A change whose facts do not hold is not made, and Tinker says why:

```sh
tinker teach use ruff and not black for python, ruff already does what black does
tinker teach I prefer no mypy, our spec tests already catch what matters
```

In zsh, a `?` in a command is a wildcard, so leave it out or quote the question.

### Read 📚

Give Tinker a book, an article, a document, a picture or a recording, and it keeps it on your reading list,
numbered (#1, #2 ...), so you never send it twice. Keeping learns nothing yet: ask about it in a chat, or have
Tinker learn from every chapter, the core ones first (the contents, the foreword and the index's most mentioned
terms tell which). Each chapter is saved once learned, so you can ask about it while Tinker goes on.

```sh
tinker read ~/Books/clean-architecture.epub          # a file: EPUB, DOCX, PDF, Markdown, text, image or audio
tinker read https://example.org/files/my-book.epub   # a link that downloads it
tinker read notes.md slides.pdf                      # several files or links: one reading each
tinker read list [PAGE]                              # the reading list, a page at a time: kind, size, day added, ✓ when learned
tinker read show #1                                  # one reading: its summary, each chapter, read or not, and what it taught
tinker read rename #1 Clean Architecture             # give it a new title
tinker read #1 learn                                 # learn from the chapters not read yet
tinker read #1 learn "the chapter on retries: when to give up"   # look again, with that in mind
tinker read forget #1                                # delete it: its file and what was learned from it
```

Nothing is installed for any format. A PDF's text is read directly; a scanned one is read page by page by a
model that sees, as is a picture. A recording is turned into text by a model that hears, after `ffmpeg`
converts it (Tinker tells you the install command when it is missing, and offers a model that hears when you
have none). A file it cannot read is kept anyway, and Tinker says why.

In a chat, keeping a file takes you inside it until `/leave`, entering another, or deleting it. While inside,
the open readings are what "this" and "these" mean: a question about them is answered from their passages, and
work on them ("make a collage of these") goes to a skill or a command that gets their paths. The prompt shows `📕 #1 Title ›` while inside, and on Telegram each answer has a
"📕 Leave #1" button. `/read #1` goes back inside. On a terminal, drop a file to keep it; a path followed by a
question keeps it and answers. On Telegram, send a document, photo, voice note or audio, with the question as its
caption. Several photos sent together (an album) become one reading each, and the chat goes inside all of
them at once: the prompt names each (`📕 #1 A · #2 B ›`), `/read list` marks each `← inside`, and a question is
answered from all of them together, or work is done on all of them. Telegram lets a bot download files of up to 20 MB, so send a link for a bigger one. A share link (Google
Drive, Dropbox, iCloud) must be its download link (Dropbox's ends in `?dl=1`).

Learning is a [job](#jobs-) with its own job number (`tinker jobs` shows it, apart from the reading number): it
gives way to you like any job, `tinker stop #J` stops it with everything read so far kept, and `tinker resume #J`
(or `tinker read #N learn`) goes on with the unread chapters, downloading nothing again.

Ask about what it read, and correct it when it is wrong. A correction is checked against the text, and the
corrected fact replaces the wrong one:

```sh
tinker ask what does Clean Architecture say about the dependency rule
tinker teach Clean Architecture says entities never depend on use cases, not the other way round
```

What teaches how to build software also guides builds, like anything else Tinker learned: its principles are shown
to a build whose request needs them, and kept or retired by how the build goes. Anything else is for asking only.

### Exercise 🏋️

Let Tinker practise a language on its own, to write better code faster. It builds small practice projects one
after another in `~/Projects/tinker-exercise`, each built and then given a feature. It measures each (time, model
calls, retried replies, fixes, what failed) and keeps lessons from its mistakes and slow steps; the next projects
prove or retire them. A language not learned yet is learned first (this needs the web). Words that are not one
language are said so, and nothing is done:

```sh
tinker exercise rust           # start, or go on from where it stopped
tinker exercise status         # how it is going: each project's measures, and what it practises next
```

An exercise is a [job](#jobs-), and each language keeps its own projects and lessons. `tinker stop #N` stops it
with everything kept, and `tinker resume #N` goes on. Anything you start (another exercise, a chat, a command
line) pauses it: its build saves itself and waits in the queue until its turn comes again.

It runs until you stop it. In a chat, `/exercise rust` starts it in the background, so it outlives the
conversation. It keeps one message through start, stop and resume, showing what its build is doing right now, as
a task's does, in the chat that started or resumed it. A later conversation picks that message up again, and an
exercise that was killed (or the computer restarted) goes on by itself.

### Skills 🪄

Turn a command of yours (an alias, a shell function, a program) into a skill Tinker runs for you. It finds out
for itself how the command works (your shell, the program behind it, its `--help`), writes one fixed command
line with slots for what changes, and tries it once on a sample in a folder of its own. The trial never deletes:
an `rm` becomes `trash` first, and a line that would still do something irreversible, or needs root, is not
learned. A trial that fails is shown to the model, which drafts again (twice at most), and a learn that
still fails saves nothing and shows what the command printed. A skill keeps several forms, one per purpose:
learning it again for another purpose adds a form, and `--files` hands it files to try that form on (a chat
passes the open readings this way). With fewer words than slots, the words fill the last slots and the first
ones keep their samples:

```sh
tinker skill learn mgen "generate an image from text"   # the purpose is optional
tinker skill learn mgen "make a collage" --files a.jpg b.jpg   # a second form, tried on these files
tinker skill mgen a shark      # the words fill form 1's slots in order, the last slot takes the rest
tinker skill mgen:2 a.jpg b.jpg a beach collage   # form 2
tinker skill list              # the skills it knows
tinker skill forget mgen       # asks first
```

Only the slot values change when a skill runs, each safely quoted: the model never writes shell. A skill
gives back the files it wrote (in a chat, an image is sent as a photo, any other file as a file; in a
terminal, the file is opened) or the text it printed. If the skill and the loaded model don't both fit in
memory, the model is unloaded first and loaded again after, as it was. Until then a chat waits for the skill
instead of pausing it, and says what it waits for. Learning a skill and running one are each a [job](#jobs-).

In a chat, say it in your own words: "I have an alias mgen, use it to generate images from now on" learns
it, and "generate an image of a shark" then runs it. "Learn mgen and use it to make a shark", or "use mgen to
make a shark" before mgen is a skill, does both: Tinker proposes it once ("I think you mean to learn mgen, then
use it: …. Shall I?"), and one yes learns the skill and then uses it with no further question. If you say no or
learning fails, the use is dropped with `⚠️ Not done: …`.

## Remember 💭

Tinker remembers what you do with it: each chat answer, command and build is kept as an episode. When a chat
or command comes, it recalls the memories and fresh episodes that share a word with it (or are close in
meaning, with an embedding model) and tells the model what it remembers. A fresh episode that went wrong (you
corrected it, asked again or turned it down) is never recalled.

A chat also keeps its thread: the last few turns of the past minutes go with each message, so `and in km?`
follows the question before it. Asked the same question again, Tinker answers from memory without the model,
marked `💭 From memory`; `/fresh` (or the 🔄 Fresh answer button on Telegram) asks the model again, without
showing it the earlier answer, and the next dream keeps the new answer. An answer that only holds for a day or a month is let go once it is that old.

While nothing waits for it, Tinker dreams: five minutes after the queue empties (but not within ten minutes of
asking you something, such as a proposal waiting for `/confirm`, which a dream never cancels), it turns the fresh episodes
into memories (about you, what you did, the tools you use, facts), joins the ones that say the same thing,
lets fade what was never recalled or seen again, and notices traits: how you work and how you want Tinker to
be, for good rather than for the moment. It joins traits that say the same thing into one, in the newer words,
and principles the same way. It keeps what it let go within a fixed space, never by age: past that, the oldest
retired memories, traits and routes shrink to a stub that still keeps a question from being asked twice, and the
oldest dreamt episodes are deleted.
A dream only learns from what you said in chats that went well, never from its own replies. It confirms a trait
on its own only when you said it in your own words or it shows in at least three chats; any other waits as a
question for you. At the end of every dream Tinker
reflects on who you are and who it should be for you, from what it kept, and each thought it keeps becomes a
question with its guess at your answer. It also reflects on itself, starting from what went wrong: readings
you turned down or that keep missing, failed chats, instructions and builds. It keeps short notes about itself
(a note like one it has replaces it), retires a reading that keeps failing, and may queue one `learn` for a
topic it found it lacks. A dream sends the quick model only what fits its prompt: a long episode is summarized
first, keeping its numbers, names and conclusion. With Ollama out of reach, a dream changes nothing and ends
blocked, naming Ollama's URL; if Ollama fails partway, the dream ends blocked and the next one picks up from
the step that failed. A dream is a job, so it never runs over a chat or a build:

```sh
tinker memory                # the memories, newest first, and when the last dream was
tinker memory show m3        # one memory with the episodes it came from, or one episode
tinker memory forget m3      # delete a memory or an episode; for a trait (t2), retire it
tinker memory traits         # who Tinker thinks you are and should be, and the traits still in doubt
tinker memory routes         # which messages Tinker has learned mean which command, confirmed first
tinker memory forget r4      # stop reading messages that way (retire route r4)
tinker dream                 # the last dream, what it changed, and what waits
tinker dream run             # dream now
tinker dream self            # what Tinker knows about itself: readings, failures and the newest ones, builds, notes, traits
tinker dream graph           # watch the episodes and memories change, live in the browser
```

In a chat, `memory graph` and `dream graph` send the graph as a page to open on your phone.

Tinker learns how you talk to it. When it isn't sure what a message means, it asks in plain words ("I think you
want me to … Shall I?", with ✅ Yes and ❌ No buttons in Telegram). Each yes teaches it that kind of message, so
next time it runs the command at once with no model call. A no, or a correction right after ("no, I meant …" or
the /command you wanted), makes it unlearn that reading; `/help` right after only asks: it
neither confirms nor corrects, so the command you send after it still counts as the correction.

`interact` (or `tinker interact` for a terminal chat already in it) opens a dialogue about the questions the
dreams left, one at a time: Tinker says what it has been thinking, the question and its guess at your answer.
Answer in your own words; Tinker replies, keeps what you confirm or correct, and moves on once the question is
settled, and never asks it again, even in other words. `/skip` comes back to it later; `/leave` ends it. When no question waits, Tinker reflects and finds a
new one, or says that is all it had on its mind. On Telegram, Skip and Leave are buttons. What you confirm goes
with every chat, `tinker ask` and build from then on; a preference you teach (`tinker teach`) becomes a trait
too.

## Jobs ⏯

Everything that takes a while is a job: a task (and `restart`, `confirm`, `amend`, `resume`), `add`, `fix`,
`model calibrate` (also queued by itself when Tinker is idle and the model in use was never measured), `learn`, `ask`, `teach`, `read`, `research` and
`exercise`. Each gets a number (`#1`, `#2` ...).

Jobs wait in one queue, and only the first runs. Start another job, or chat with Tinker, and it goes to the front:
the running one saves itself and waits second, and you are answered at once. When a job ends, the next goes on
where it was. What Tinker starts by itself (an idle dream, a calibration, a dream's `learn`) joins the back
instead, behind your jobs, and pushes nothing back. A job runs on its own, its output kept in the home's `jobs/` folder, so Ctrl-C on a job command, or
quitting a chat, leaves it running; only `tinker stop` stops it. The next job starts while a Tinker is open (a
chat, or a job command in a terminal, which ends once its own job leaves the queue), and again whenever Tinker
starts.

List them, newest first, 10 to a page:

```sh
tinker jobs              # the running one, then the queued ones in queue order, then the stopped ones
tinker jobs queued       # only the queued ones (or running, stopped, finished, archived)
tinker jobs finished 2   # the second page
```

Every numbered list (jobs, readings, the chat history) names the command for its next page. In a chat, an empty
line right after a page's dim `↵ next page` sends it, and on Telegram a "Next page ›" button does.

See what one job printed: its last 40 lines, after a line saying how many earlier ones were left out:

```sh
tinker jobs #3
```

In a chat, `/jobs #3` enters a job that is still in the queue: one message shows its output and keeps up as it
grows. Anything else you send is answered as usual. `/leave` (or the "⚙️ Leave #3" button on Telegram) leaves it,
and so does the job's end, whose message says how it ended. A job no longer in the queue is shown once.

See the queue, first job first, and take jobs out of it:

```sh
tinker queue list
tinker queue stop #3     # as tinker stop #3
tinker queue stop all    # stop the job that runs and empty the queue
```

Stop one, or the running one (a chat's answer too). What it did is kept; a stopped job leaves the queue and never
goes on by itself:

```sh
tinker stop #3
tinker stop
```

Go on where it stopped, even days later. What it already asked the model and the web is answered from the job's
journal, so no search or model call is made twice; it works live from the first new step:

```sh
tinker resume #3         # back to the front of the queue, so it goes on at once
tinker resume            # the job stopped last (with none stopped, this folder's run)
```

`tinker confirm` is not a job's resume: it always builds the plan that waits in its folder.

A job that was killed (or the computer restarted) stays in the queue and goes on when its turn comes. A
finished job's journal is deleted. In a chat, the same commands work
with a `/`: `/jobs`, `/stop #3`, `/resume #3`, `/queue list`, `/queue stop all`.

An instruction's run ([Instruct](#instruct-)) is not a job and never waits in the queue, but `/jobs` lists the
live ones after the jobs. Inside its instruction, `/stop` stops it, `/pause` pauses it and `/resume` goes on;
a run that is gone is never started again by itself: `/resume` shows its line and waits for `/confirm`.

Clear the jobs you are done with (it asks first). They are archived, not deleted: only `tinker jobs archived`
shows them. An archived job cannot be resumed, and its journal and model call log are deleted:

```sh
tinker clear jobs #3 #5     # archive these two (stop a running one first)
tinker clear jobs           # archive every stopped and finished job
tinker jobs archived        # list them
```

## Settings 🔧

See the settings, or change one:

```sh
tinker config
tinker config test_timeout 90
tinker help config                  # every setting you can change, with what it takes
```

A value that does not fit is refused, with what the setting takes, and the old value stays.

How hard the model thinks is not a setting: each request (a build, a fix, a question, each chat message) gets one
level, `off`, `low`, `medium` or `high`, used by all its calls. A chat message that asks for a command is
picked out and filled in at `off`. Greetings and short questions get `off` and answer
in a second or two; a bug, a design question or a long request with many parts or files gets `high`; anything
else is weighed by one short model call. `learn`, `research`, `teach`, `read` and `exercise` never go below
`medium`: they plan, extract and judge from pages, however short the topic. A model without that level gets its
nearest one. The call log shows each request's level and why.

Choose where new projects go, and how long the model stays loaded after a call (other loaded models are unloaded
before each call):

```sh
tinker config projects ~/Code       # new projects (and the exercises) go here
tinker config keep_alive 10m        # keep the model loaded 10 idle minutes (30m by default; 0 unloads it at once)
```

Tinker always tells what it does in `.tinker/tinker.log`, one plain sentence per line: when it starts and stops,
each command, phase, model call and load, project command, web request, connection, Telegram send and database
call, with its details, result or failure and seconds taken, indented by how deep it ran, and each message it
said. Channel tokens are written as `***`. A database value read again unchanged is written once. A day line opens each new day, once whichever process writes first. At 20 MB it is zipped as `tinker-STAMP.log.zip` and a new log starts.

Tune how `tinker learn` uses the web:

```sh
tinker config learn_searches 1      # at most one follow-up search
tinker config learn_pages 4         # pages read from each search
tinker config learn_coverage 0.8    # keep a result only when it holds 80% of the topic's words (60% by default)
tinker config tool_docs_pages 2     # pages read about each of a language's tools
tinker config web_timeout 60        # wait up to 60 seconds for each search engine
```

Delete parts of Tinker's own records, or all of them (your projects and files stay; to delete your own files,
such as old logs, ask in a chat). Each shows what it deletes and asks first
(`--yes` skips that; with nothing to delete it asks nothing). `jobs` and `read` each go on their own;
`tinker help clear` lists every part:

```sh
tinker clear memory runs            # what tinker memory shows, and the list of projects
tinker clear read #2                # one reading: its text and what was learned from it
tinker clear history                # what the chats showed
tinker reset                        # everything
```

Get help:

```sh
tinker help
tinker help task
```

## Safety 🛡️

Tinker runs the code it writes: setup commands, tests and the app itself, as you, on your computer.
It never writes outside the project folder, but the code it writes can do anything you can.

- 📦 The checks an `ask` runs are walled off: no network, writes only in a new empty folder, limited time,
  file size and processes (`sandbox-exec` on macOS; namespaces and Landlock on Linux). Elsewhere they do not run.
- 🧪 Want builds walled off too? Run Tinker as a separate user, or in a VM or container.
- 🌐 With `--web`, pages can steer the model. Read the plan before you `confirm`.
- 🛠 An instruction shows every line with what it does, touches and how to undo it, and runs it only on
  `/confirm`, except a read-only line shaped like one that worked before. Nothing runs as root (`sudo` isn't
  supported yet). A line that can't be undone (`rm`, `dd`, `git reset --hard` and the like) is marked ⚠️.
  What a run touches is copied first, and `/undo` inside puts it back, last run first, after its own `/confirm`.
- 💬 A paired chat can run commands on your computer. Anyone in a paired group who addresses Tinker
  can run them, so pair only your own private chat or a group you fully trust.
  Keep the bot token secret.

## Specification 📜

[SPEC.md](SPEC.md) says exactly what Tinker is and does, one numbered point at a time.
The tests in `tests/` enforce every point. Run them from the repository root:

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m pytest
```

Ruff keeps the code in one style. Format and lint before you commit:

```sh
ruff format . && ruff check --fix .
```
