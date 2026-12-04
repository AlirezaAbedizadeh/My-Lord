# My Lord

**Two local models work on your code. A miniature Roman court shows who has the floor.**

Give My Lord a task and watch it pass between two local models. The Planner receives your order, inspects the workspace and decides what to delegate. The Coder takes the assignment to the workbench. When the result comes back, the commander carries a report to your seat. Open the log at any point to see what the models read, what ran, and where a task got stuck.

![The My Lord desktop interface showing invoice test output, the final answer and the animated court above the command line](docs/images/invoice-review.png)

*The invoice example in the desktop interface. Expand a tool result to inspect its output, or copy the final answer from the conversation.*

## What it feels like to work with

Ask **“Run the invoice checks. How many cases pass, and what is the discounted total for three units?”** The approval prompt shows the Python command before it runs. The tool log gives you each test result. The final report says that four checks passed and the discounted total is **3,375 cents**.

Longer jobs use the same interface. You can see which model has the floor, queue another request while it works, and inspect a failed operation without losing your place in the conversation. The court shows a handoff when the Coder reports back and a different scene when a retry guard fires. After delivery, you can rate the report or move straight to the next task.

## Take a seat

On Windows with Python 3.12, run these commands from the repository root to try the animated court. The preview runs without LM Studio or a model download.

~~~powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m my_lord.gui.preview
~~~

Type `/demo` for a tour. When you want to use your own models, follow the [local setup guide](docs/getting-started.md) and open the included workspace:

~~~powershell
.\.venv\Scripts\python.exe -m my_lord --gui --workspace .\examples\invoice
~~~

## Inside the court

- **Two models, one workspace.** Choose separate Planner and Coder models through LM Studio. The terminal and desktop interfaces share the same controller.
- **An inspectable run.** Tool output, approvals and final answers have distinct places on screen. The status bar follows the active role; measured token usage and an expandable memory readout help you follow local execution.
- **English and Persian input.** The desktop interface handles bidirectional text, command history, slash completion and Markdown answers.
- **An interface you can extend.** The controller emits versioned events for planning, tool calls, questions, queue changes and delivery. A different frontend can follow the same [event protocol](docs/event-protocol.md).

[Getting started](docs/getting-started.md) · [Invoice example](examples/invoice/check_invoice.py) · [Sound credits](docs/credits.md)

