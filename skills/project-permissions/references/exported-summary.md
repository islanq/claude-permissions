# Working with an exported summary

Details for "When the user gives you an exported summary" in SKILL.md: what `compare` prints, the messages to use, and an example.

## What `compare` prints

| Name | Meaning |
| - | - |
| `message` | What was found, in one sentence |
| `project`, `folder`, `exported` | Which project the summary is about, and when it was made |
| `compared_with` | The older state: `earlier export`, `this session` (before the changes since the app opened), `last change` (before the last save) or the file given with `--old`. `null`: there is none |
| `stale` | Whether the settings on this computer still match. `true`: no, or it is another project (see `why`, `differences`). `null`: could not be checked |
| `changes` | Every rule, folder or general setting that was `added`, `removed`, `moved` (`from` one state `to` another) or changed (`general`, with `before` and `now`). `still_in`: another scope still has the same rule, so removing it changed little |
| `lost` | Places where Claude can do less than before, with all scopes taken together |
| `opened` | Places where Claude can do more. A new folder inside one that was already open is not here: see `new` in `folders_now` |
| `likely_moves` | A guess: a lost folder with new ones that could replace it, and `why`. `certainty` is `likely` or `weak`. `usable: false` means a rule still blocks the new one |
| `mentions` | Files and line numbers that still name a lost folder, or the system's temp folder in general, such as `%TEMP%` or `tempfile` |
| `conflicts` | Facts that can get in the way. See below |
| `folders_now` | All additional folders and what Claude can do there now |
| `asked_paths` | The answer for each `--path` |
| `not_checked` | What the comparison could not see. Mention what matters |

What Claude can do in a place, from least to most:

| Word | Meaning |
| - | - |
| `blocked` | Never. No answer from the user in the chat changes that |
| `asks first` | Only after the user agrees, each time |
| `mode decides` | As in the project itself: the permission mode decides whether an edit needs a question |
| `allowed` | Without asking |

`everywhere else outside the project` stands for all places that no rule or folder names.

| Conflict | What it usually needs |
| - | - |
| `new folder is still blocked` | The user. Often the old folder was blocked as a whole, and the new one is inside it. Blocked always wins, so the user must remove that rule. Without it, the old folder asks first again, unless they block narrower places in it |
| `new folder still asks first`, `part of the new folder is blocked`, `part of the new folder asks first` | Check whether the work needs exactly that part |
| `new folder does not exist` | Usually nothing: it appears with the first file written there. Check for a typing mistake in the path |
| `new folder is a link` | Tell the user where the summary says the folder is. Its target can need its own permission |
| `old folder still has files` | Ask what should happen to them. Leave them alone until then |
| `removed, but still open` | The user may believe that it is closed. Say which rule keeps it open |
| `removed, but still blocked`, `removed, but still asks` | The user may believe that it is open. Say which rule still applies |
| `rule never matches` | Show the user the corrected rule |

## Briefing for the main agent

Fill in and send, with at most about ten points. Number them, so that answers are short. Leave out empty parts.

```text
PERMISSIONS CHANGED in <project>, exported <time>, compared with <older state>.
These are facts from the settings, except where it says "probably".

No longer available:
1. <folder>: was <before>, now <now>. Because: <rule or setting, scope>.
Probably replaced by:
2. <old> -> <new>. A guess, because <reasons>. The user did not say so.
New:
3. <folder or permission>.
Still names the old place:
4. <file>:<lines>
Unclear or in conflict:
5. <conflict>

Please stop using the places under "No longer available" now. Then check what
you, your running tasks, scripts, notes and planned steps use, and answer each
number with:
  accept | needs something else | unclear, and the reason in one line.
Name anything you use that is missing here. Do not change settings, use another
way around a block, or move or delete old files.
```

## Example

The user removed `C:\Temp` from the additional folders and added `C:\Temp\claude\shop`. `compare` lists `C:\Temp` under `lost` (`allowed` to `asks first`), a likely move, three mentions, and two files left in the old folder.

Answer from the main agent:

```text
1. accept. I saved screenshots there. Nothing is running that uses it.
2. accept. It fits: I only kept drafts and screenshots there.
4. accept. CLAUDE.md:5 and scripts/report.js:3 can use the new folder.
   needs something else: scripts/clean.ps1:1 deletes *.html in the old folder.
   With the new path it would delete my new reports.
5. unclear: I do not know whether the two old files matter.
```

Round two settles `clean.ps1`: it stays unchanged for now and goes into the report as a question, because only the user knows what it should clean.

Report to the user, once the two lines are changed:

> **The switch worked, with one question left.** You removed `C:\Temp` and added `C:\Temp\claude\shop`, so I take it that temporary files belong in the new folder now. New ones go there from now on.
>
> - Changed to the new folder: `CLAUDE.md` line 5 and `scripts/report.js` line 3.
> - Not changed: `scripts/clean.ps1` line 1 still deletes `.html` files in the old folder.
> - Two files are still in `C:\Temp`. I left them there.
>
> **Question:** Should `clean.ps1` clean the new folder, or can it go?

If `C:\Temp` was blocked instead, the new folder inside it is blocked too, and the report starts with that:

> **I can't switch yet: the new folder is blocked too.** You added `C:\Temp\claude\shop`, but the global rule `Read(//c/Temp/**)` blocks everything in `C:\Temp`, and Blocked always wins. Until this is solved, I save no temporary files in either folder.
>
> - After that, `CLAUDE.md` line 5 and `scripts/report.js` line 3 need the new folder.
> - `scripts/clean.ps1` line 1 also names the old folder.
>
> **Question:** Do you want to remove that rule, or choose a folder outside `C:\Temp`? Without the rule, Claude has to ask before it uses the rest of `C:\Temp`.
