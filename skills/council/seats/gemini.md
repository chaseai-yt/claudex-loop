# Seat: gemini (Google Antigravity CLI, `agy`)

Verified live on Windows 11 with agy 1.5.20 and 1.5.21. Other platforms are covered by the fake-CLI tests only: the permission rules below are Antigravity's own and should behave the same, but that has not been checked on macOS or Linux.

This is the seat with the most traps. Read this card through before the first call.

## How `ask.py` calls it

- **Model:** Antigravity's own default unless you pass `--model` (`agy models` lists them) or the user saved one. The run records the model Antigravity itself reports.
- **The brief is a file the guest reads.** `agy` takes no prompt on standard input, and a long prompt on the command line breaks on Windows at about 32,000 characters, so the script passes a short instruction pointing at the brief.
- **Limits are deny rules in a permission file written for each round.** In Antigravity a deny rule beats every allow rule in every mode, so that is what the script relies on.
- **Plan mode is not used.** It adds its own instructions on top of the brief (write a plan file, ask clarifying questions, do not repeat the plan in the answer), which fight a review brief.
- **It never passes `--agent` and never asks for a swarm.** Both can cost several times the usual quota, and swarm workers do not show up in the usage the CLI reports.

A refused call comes back to the guest as an error and the round goes on, so the guest can say what it could not do. The result's `warning` field tells you when calls were refused.

## Read rounds

- **It cannot write, and it cannot run commands.** The round runs in `accept-edits` mode with deny rules on file writes (which covers its edit tool), every command, connector (MCP) tools and URL fetches. Verified: an edit was refused, a command was refused, and so was a command that asked to bypass the sandbox.
- **Why no shell.** Antigravity runs commands in a terminal sandbox, and it is tempting to leave that on so a reviewer can search and read git history. It is not a boundary: a command can ask to run outside the sandbox. In testing, with file writes denied and the shell left on, a command with the bypass set wrote a file into the project. So commands are denied outright.
- **So it can only open files by path.** It cannot list a folder, search, or use git. It can follow paths it finds inside files it reads, as long as they stay inside the folders it was given: the project (`--cwd`), any `--read` folders, and its run folder.
- **It can research.** Web search, page reads and its research helper stay on in a read round, on purpose: a reviewer that can look things up is more useful. None of them write to disk (a helper agent told to create a file did not produce one). A web search is an outbound request, so do not send this seat material that must not leave the machine.
- **The user's Antigravity skills and plugins are still loaded into its instructions**, along with a rule telling it to read any skill that looks relevant. The script tells it to ignore them.
- **Plugin hooks are not switched off.** Antigravity has no per-run switch for them. If the user has a plugin that defines hooks, whether they run for a headless guest is not known. They are the user's own plugin scripts, not something the guest controls, but this seat is not hook-free the way the other two are.

A brief to this seat must give the full path of every file to read, and paste in anything a command would produce: the diff, the git log, a folder listing, test output, error text.

Gemini describes its file reader as also opening images, PDFs, video and audio directly. That is its own description of its tool and has not been verified here.

## Write rounds

**Antigravity cannot be limited to one folder inside a project it trusts.** Inside a trusted workspace or any git repository its file tools write anywhere in it, whatever the allow rules say. The limit only holds when it runs from a folder outside every project.

- **`--write auto` (the default choice).** The script makes a folder under `~/.council/out/`, runs the guest from there, and denies writes to the project and to every folder the conversation was given to read. Verified, including the hard cases: a conversation that first read the project and was then continued as a write round was refused when it tried to write into the project, and one moved from one write folder to another was refused when it tried to write back into the first. Afterwards you copy what is wanted into the project yourself.
- **`--write <folder in the project> --allow project-writes`.** It works in place and can write anywhere in the project that contains the folder, meaning the outermost trusted workspace or git repository around it. The script refuses to start unless `--cwd` is exactly that project root, so the scope is stated before the guest runs, and the result reports it as `writable_area`. Only with the user's OK in this conversation, naming that project, and only when you are not editing it at the same time.

A confined write folder cannot sit inside any folder the conversation may read, and cannot overlap the run folder; the script refuses both before creating anything.

What it has in a write round (`guest_setup` in the result):

- **`standard` (the default) and `locked`:** its file tools only. Commands, connector tools and URL fetches are denied, so it cannot build or run tests; run those yourself and paste the output into the next round. For a build that has to compile or test as it goes, use the `codex` seat.
- **`own`:** what it would have in its own window: its skills, its helper agents (including the image generator), web, and its shell. **In this setup the write folder binds its file tools only.** Its shell can step outside the sandbox, as described above, so the result carries a `note` saying so. Use it when the job needs its tools (a creative own-version, an image), with a brief that says exactly where to save, and look at what changed afterwards.

Extras, each added with `--allow` and each needing the user's OK:

- `shell` (write rounds): turns its shell on in a `standard` round. Not held to the write folder, for the reason above.
- `project-writes` (write rounds): see above.
- `web`: web search and page reads. Not verified here.
- `images` (write rounds): its helper agents, for image generation. The permission is not limited to the image helper, and nothing limits where a helper saves a file, so the brief must say to use only that helper and give exact paths in the write folder.

A conversation can move between reading and writing: add or drop `--write` on the next call. Verified both ways; in a later read round the guest can read what it wrote.

## Speed and cost

On its highest reasoning setting this seat is slow and thorough: expect several minutes for a review that reads a few dozen files. Always run it in the background. The usage the run reports counts the main agent only.
