# My Lord

**A local coding assistant with an optional theatrical palace interface.**

My Lord brings two local models together to work on your code: a Planner organizes the task and delegates work to a Coder. Use it in the terminal, or watch the work unfold as a miniature performance in a king's palace.

## Your palace, your workflow

You are the **king**, giving orders from your seat. The **Lord** is the Planner: he receives your request, examines the workspace, and directs the work. The **slaves** represent the Coder, carrying out assignments and bringing their results back to the Lord. The scene is a theatrical simulation of the models' work, handoffs, retries, and reports.

Local models can take time on home hardware. The animated interface gives you something engaging to watch while the models work, so waiting feels less tedious. It also keeps the conversation and activity visible: inspect tool calls and results, follow the active role, queue requests, and review the final report.

![The My Lord desktop interface showing an invoice review, its output, and the animated palace](docs/images/invoice-review.png)

*The invoice example in the desktop interface. Expand a tool result to inspect its output, or copy the final answer from the conversation.*

## Built to plan, test, and review

My Lord uses dedicated system prompts for the Planner and Coder to guide the models through a structured development workflow. The Planner breaks a task into small, testable steps, defines functional cases for each one, and includes a final integration step. The Coder is instructed to implement and test the work, including normal and edge cases for Python modules.

After execution, the Planner reviews the test output before marking a step complete; failures can trigger another attempt. This process is designed to catch problems before delivery, though results still depend on the models, the tests, and the task. Running generated scripts may require your approval.

## Use the terminal or the palace

The GUI is optional: the terminal interface runs on its own with `--cli`. Both interfaces use the same controller and local models. The controller also emits versioned events, providing a starting point for building another frontend; a replacement interface needs to implement the appropriate input and event handling described in the [event protocol](docs/event-protocol.md). You can use a different interface in the future, or simply stay in the terminal.

- **Persian and English in the CLI.** Bidirectional RTL/LTR display, Persian shaping, and a live RTL input preview make mixed-language terminal work more usable. Install the dependencies in `requirements.txt` for enhanced rendering and interactive input; rendering also depends on your terminal.
- **Usage at a glance.** In the desktop interface, follow reported token usage and an expandable memory readout alongside your work. Token counts appear when the backend provides them.
- **A visible workflow.** See approvals, tool output, model handoffs, retries, queued requests, and final answers as the task progresses.
- **Two models, one workspace.** Choose separate Planner and Coder models through LM Studio.

## Get started

On Windows with Python 3.12, run these commands from the repository root to try the palace preview. The preview runs without LM Studio or a model download.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m my_lord.gui.preview
~~~

Type `/demo` for a tour. To work with your own models, follow the [local setup guide](docs/getting-started.md), then open the included workspace with the GUI:

~~~powershell
.\.venv\Scripts\python.exe -m my_lord --gui --workspace .\examples\invoice
~~~

Or run the same workspace in the terminal:

~~~powershell
.\.venv\Scripts\python.exe -m my_lord --cli --workspace .\examples\invoice
~~~

Try asking: **“Run the invoice checks. How many cases pass, and what is the discounted total for three units?”** The approval prompt shows the Python command before it runs; the report gives the results.

## Use workspace tools over MCP

In the CLI or GUI, `/mcp` lets you choose which MCP tools the Planner can use. These tools read files, search text, inspect metadata, extract document text, and optionally read a Chrome tab you select. Other local clients can also run the workspace server independently. See the [MCP setup guide](docs/mcp.md).

[Getting started](docs/getting-started.md) · [Event protocol](docs/event-protocol.md) · [Invoice example](examples/invoice/check_invoice.py) · [Sound credits](docs/credits.md)
