# Power BI Report Server Agent Skill

An [Agent Skill](https://agentskills.io/) and command-line toolkit for editing legacy Power BI Report Server reports. It is designed to reduce token use in coding agents by inspecting PBIX structure, applying model edits with the Tabular Object Model (TOM), and returning short diffs and validation results. Power BI Desktop for Report Server handles native Save As and changes that require the visual editor.

## What the skill supports

| Task | Method |
| --- | --- |
| Inspect report pages, visual IDs, field bindings, filters, and interactions | Read the legacy PBIX package with Python |
| Preview and plan repeatable changes | Pass a JSON request to the command line |
| Create or update a measure, DAX expression, format, or description | Connect with TOM to the working report's local Desktop model |
| Duplicate a classic single-value card or reorder adjacent matrix value fields | Use reusable steps in the Desktop RS visual editor |
| Save and validate the result | Save As in Desktop RS, reopen, then compare layout, evaluate measures, and verify hashes |

The toolkit targets OnPrem PBIX packages that contain legacy `Report/Layout`. It uses a separate working copy and a separate saved output. It binds the model connection to the specific Desktop process launched for the working report. The toolkit also records UI calls, returned images, and observation text size in bytes. Use these counters to compare equivalent runs. They are proxies for interaction cost.

## Install

### Requirements

- Windows and Windows PowerShell 5.1 for model editing and native Save As.
- Python 3.11 or newer. The Python CLI uses only the standard library.
- Power BI Desktop for Report Server from the same release as the destination Report Server. The toolkit loads TOM and ADOMD libraries from that Desktop installation.

The package inspection and offline preview commands use Python alone. Agents with local shell access can run the CLI. The included UI automation uses Codex Windows Computer Use and `node_repl`. In other agents, run the planned visual steps and Save As manually in Desktop RS, then continue with the CLI verification.

The full workflow was tested with Codex on Windows using PowerShell 5.1, Python 3.13, and Desktop RS 2.158.1602.0. The Claude Code and GitHub Copilot installation paths below follow their documented skill directories. Full workflows in those agents remain untested. Use the executable and package versions for your own Report Server deployment.

### Set up the toolkit

Open PowerShell and run:

```powershell
git clone https://github.com/BehnamZare96/powerbi-rs-edit.git
Set-Location .\powerbi-rs-edit
Copy-Item -LiteralPath .\config.example.json -Destination .\config.json
```

Open `config.json` and set the following values:

| Key | Value |
| --- | --- |
| `desktop_exe` | Absolute path to the matching `PBIDesktop.exe` |
| `desktop_version` | Exact executable file version |
| `server_release` | Destination Report Server release as `YYYY.MM` |
| `package_version` | The PBIX package version written by that Desktop RS release |
| `reference` | Optional path to a known-good legacy PBIX for that release. Relative paths are resolved beside the config file. |

Read the server release from the Report Server portal's **About** screen. To obtain the package version from your reference report, run `inspect` and read the `version` in the JSON output. `doctor` checks the configured Desktop file version and required DLLs. When you provide a reference, it also checks the reference package against the profile.

```powershell
$tool = (Resolve-Path .\powerbi-rs-edit\scripts\rs.py).Path
$config = (Resolve-Path .\config.json).Path
python -I $tool --config $config doctor
python -I $tool inspect 'C:\Reports\KnownGood.pbix'
```

### Install the skill for your agent

Run the command for your agent from the cloned repository. The skill directory includes `SKILL.md`, scripts, and the workflow reference.

| Agent | PowerShell command |
| --- | --- |
| Codex | `.\install.ps1` |
| Claude Code | `.\install.ps1 -SkillRoot "$env:USERPROFILE\.claude\skills"` |
| GitHub Copilot in VS Code | `.\install.ps1 -SkillRoot "$env:USERPROFILE\.copilot\skills"` |

The default installer location is the `skills` directory under `CODEX_HOME` or the current user's `.codex` directory. For other Agent Skills hosts, pass a skill directory recognized by that host using `-SkillRoot`. Use the CLI directly from the clone for terminal-only workflows. Keep your machine's `config.json` outside the installed skill directory and pass its path explicitly.

See the host documentation for personal and project skill locations. [Claude Code](https://code.claude.com/docs/en/skills) · [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agent-customization/agent-skills)

### Upgrade or uninstall

Pull the repository and run `.\install.ps1` again to upgrade the installed skill. Run `.\install.ps1 -Action Uninstall` to remove the installed copy. If you installed with `-SkillRoot`, pass the same value when upgrading or uninstalling.

## Use from an agent

Start a local agent session with access to the report folder. Select `powerbi-rs-edit` using your agent's skill picker, then provide the report path, configuration path, and requested change.

> Use the powerbi-rs-edit skill with C:\Tools\powerbi-rs-edit\config.json. In C:\Reports\Operations.pbix, add a measure named Example Score to the Demo table with DAX 21 * 2 and number format 0. Preview the changes, save to a new PBIX, then reopen it and validate the result.

In Codex, invoke `$powerbi-rs-edit`. In Claude Code, use `/powerbi-rs-edit`. In Copilot, select the skill from the chat's `/` menu. If your agent does not resolve the name, include the full path to the installed `powerbi-rs-edit\SKILL.md` in the message.

## Use from the command line

Start with an inventory of a local report. Replace the paths and page name with your own.

```powershell
$source = 'C:\Reports\Operations.pbix'
New-Item -ItemType Directory -Path .\work -Force | Out-Null
python -I $tool inspect $source
python -I $tool inspect $source --page 'Overview' --out .\work\inventory.json
python -I $tool preview $source .\examples\measure.json
```

The example requests use synthetic names. For a small test, create a blank report in matching Desktop RS, use **Enter data** to add a table called `Demo`, and save it as a legacy PBIX. The measure sample creates `Example Score` in that table and asserts its value is 42. To try the other examples, use a page called `Overview`, a classic card bound to a measure called `Revenue`, and a matrix with adjacent `Revenue` and `Cost` measures. Adjust selectors, coordinates, and field references to match your test report inventory.

| Example | Result |
| --- | --- |
| [measure.json](examples/measure.json) | Add or update a measure and verify its numeric value |
| [card.json](examples/card.json) | Copy the formatting of a classic card and bind it to another measure |
| [matrix.json](examples/matrix.json) | Specify the desired order of two adjacent matrix fields |

To apply a request, choose a fresh run directory each time:

```powershell
$request = '.\examples\measure.json'
$run = '.\work\change-001'
python -I $tool --config $config prepare $source $request --run $run
python -I $tool open $run
python -I $tool model $run
```

Follow the [Desktop workflow](powerbi-rs-edit/references/workflow.md#desktop-steps) for any pending visual edit. Use **File → Save as → Browse** to save the PBIX to the `output` path in the run's `plan.json`, then close the report. Finish with:

```powershell
python -I $tool open-output $run
python -I $tool verify $run
# Review the report in Desktop RS, then close it without saving the review.
python -I $tool finalize $run
```

Review the verification summary before using the output. The Report Server status remains `[NV]` until the file is uploaded and rendered on the target server. For troubleshooting on the tested Desktop build, see [Desktop notes](DESKTOP-NOTES.md). The [workflow reference](powerbi-rs-edit/references/workflow.md) explains the request schema, UI helpers, and available validation steps.

## Keep report data local

Use `work/` for run folders, inspection output, and any test PBIX files. This repository includes source, documentation, and synthetic JSON examples. Keep real reports, your local profile, and run artifacts out of commits. The package reader and Desktop tools operate on local files and the local Desktop engine.
