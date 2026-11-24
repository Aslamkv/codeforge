# tinker

> Build, fix and run small projects with a local Ollama model: a spec, a test per point, just enough code.
> Projects go in `~/Projects`; name one with `@ID` or `@folder`.
> With no command, starts a conversation that takes every command and plain chat.

- Talk with Tinker (every command works here too; `exit` ends it):

`tinker`

- Build something new in its own folder, letting it learn from the web:

`tinker task --web "{{a calculator in Python}}"`

- Build from a spec file, waiting for a confirm of the plan first:

`tinker task --spec {{path/to/plan.md}} --confirm "{{what to build}}"`

- Add a feature to, or fix a bug in, a built project:

`tinker {{add|fix}} @{{project}} "{{keep a history of results}}"`

- Show a project's spec points and whether they pass, or what its runs printed:

`tinker {{status|log}} @{{project}}`

- Run the last built project with arguments and input:

`tinker run {{arguments}} <<< "{{input}}"`

- Learn a language or tool, research a topic, or ask what was learned:

`tinker {{learn|research|ask}} "{{topic or question}}"`

- Do something on this computer with shell commands, each confirmed before it runs:

`tinker instruct "{{free up disk space}}"`

- List the long-running jobs, stop one or resume it:

`tinker {{jobs|stop #1|resume #1}}`

- Check what is missing or wrong, and show one command in full:

`tinker {{doctor|help task}}`
