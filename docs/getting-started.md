# Running My Lord locally

The tested environment is Windows, PowerShell and Python 3.12 with Tkinter. Run the commands below from the repository root.

## Install

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
~~~

For the connected agent, install LM Studio and download your models. The Planner needs tool-calling support. In a new PowerShell window, run `lms ls` to confirm that the LM Studio CLI is on PATH and that it lists your model keys. The agent starts the local server. When switching models it invokes `lms unload --all`, which also unloads models used by other local sessions.

## Choose a workspace

~~~powershell
.\.venv\Scripts\python.exe -m my_lord --gui --workspace .\examples\invoice --planner-ctx 8192 --coder-ctx 8192
~~~

Enter the requested model numbers when prompted. To skip selection, add `--planner MODEL_KEY --coder MODEL_KEY` using the keys from your installation. Replace the workspace path to work on another project. The agent can edit files and execute scripts there.

Use `--language en` for English prompts and status messages, or `--language fa` for Persian (the default). The **Language** button switches these messages in the live desktop interface. Text direction follows the text itself, and CLI rendering can still be adjusted with `--rtl auto|reshape|native` or `/rtl`.

## Try the invoice example

Ask the agent to run `check_invoice.py` once and report the first discounted total. Review the command next to the approval buttons. The example has four passing cases; the first total is 3,375 cents. To run the same checks directly:

~~~powershell
.\.venv\Scripts\python.exe .\examples\invoice\check_invoice.py
~~~

## Controls

| Action | Control |
| --- | --- |
| Discover commands | Type `/`; use Tab to complete |
| Recall an earlier command | Up / Down |
| Queue a request during work | Type the request and press Enter |
| Rate a delivered report | `/rate 0` through `/rate 5` |
| Continue without rating | Type the next request or use `/skip` |
| Switch between Persian and English | **Language** button in the GUI |
| Enter / leave full screen | F11 / Esc |

## Other entry points

~~~powershell
# Terminal interface
.\.venv\Scripts\python.exe -m my_lord --cli --language en --workspace .\examples\invoice

# Standalone animation preview
.\.venv\Scripts\python.exe -m my_lord.gui.preview

# All runtime options
.\.venv\Scripts\python.exe -m my_lord --help
~~~
