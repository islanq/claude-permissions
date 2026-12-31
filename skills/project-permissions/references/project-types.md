# What fits each type of project

Starting points, not rules to copy. Keep a line only if this project's scan or key files support it. The advice per type is practical judgement. The facts it builds on are in Claude Code's own docs, linked at the end.

Many projects are a mix: combine the rows that fit, and let the stricter one win.

## Fits every project

- **Block reading of real secret files**, each by its exact path. Files that Claude has read become part of the conversation.
- **Allow editing where people work every day** (source, tests, docs) if the project is in git, so that a mistake is easy to undo. Without git, prefer leaving edits at Default.
- **Ask first where a change has effects elsewhere:** automatic builds, deployment, database migrations.
- **Keep file access inside the project** unless it needs a folder outside.
- **Allow commands narrowly.** `npm run test *` is fine. `npm *`, `python *` or `npx *` can run almost anything.
- **Ask first before `git push`** and anything else that publishes.
- **More rules are not safer.** Too many questions teach people to click Yes without reading.

## By type

| Type | How to recognize it | Often allowed (Edit) | Often asks first | Often blocked | Commands worth approving |
| - | - | - | - | - | - |
| Web app or API | `package.json`, a web framework, `docker-compose` | `src`, `app`, `components`, `tests` | Migrations, CI, deployment | Read: `.env` files. Edit: built files | Tests, linter, type check, build |
| Library or package | Manifest with a name and version, no app to start | `src`, `tests`, `docs`, `examples` | CI, release scripts, the public version or changelog | Read: registry tokens (`.npmrc`, `.pypirc`) if they hold any | Tests, linter, build. Not publishing |
| Data or machine learning | Notebooks, `data` folder, `.csv` or `.parquet` files | Code and notebooks | Processed data, model files | Edit: raw data. Read: data about people | Tests and named scripts, not `python *` |
| Infrastructure | Terraform, Kubernetes, Ansible, Helm | Little or nothing. Reviewing matters more than speed | All definitions of live systems | Read: `*.tfstate`, `*.tfvars`, kubeconfig files | `terraform fmt`, `validate`, `plan`. Not `apply` |
| Mobile or desktop app | Xcode, Gradle, `pubspec.yaml`, `.csproj` | Source, tests, resources | Signing and release settings, CI | Read: keystores, `.p12`, provisioning files | Tests, linter, debug build |
| Game | Godot, Unity or Unreal project files | Scripts | Scenes and project settings, which are hard to merge | Edit: imported assets and caches | Tests, if there are any |
| Several packages in one repository | Workspaces, `go.work`, many manifests | The packages this person works on, not all | Shared packages, root settings, CI | As for each package | Tests per package |
| Documents or website content | Mostly `.md`, MkDocs or similar | Content folders | Site settings, CI | Edit: the built site | Preview and link check |
| Personal scripts | A few scripts, often without git | Usually none: leave at Default | Scripts that delete, move or send things | Read: files with passwords | Few. Ask each time |

## Situations that change the advice

- **Someone else's code, or code you do not trust yet:** allow nothing. Its files can hold text that tries to mislead Claude. A sandbox, container or virtual machine protects better than rules.
- **Data about customers, patients or money:** block reading of the data itself, keep everything inside the project, and mention that the organization may have its own rules.
- **A team shares the project:** put what everyone needs in the shared settings and keep personal preferences in the personal ones. Blocks protect everyone only when they are shared.
- **Work without someone watching:** file rules are not enough. Recommend an isolated computer or container.

## Official docs

- How rules work, and what they do not cover: https://code.claude.com/docs/en/permissions
- Security advice: https://code.claude.com/docs/en/security
- Permission modes: https://code.claude.com/docs/en/permission-modes
- Limits that also cover shell commands: https://code.claude.com/docs/en/sandboxing
