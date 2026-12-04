# My Lord court events

Run the connected Tk interface from the repository root:

```powershell
.\.venv\Scripts\python.exe -m my_lord --gui --workspace .\examples\invoice --event-log .\court-events.jsonl
```

`--cli --event-log PATH` emits the same control events in terminal mode. The event file is append-only UTF-8 JSON Lines. Choose a fresh file for a new recording. In `--gui` mode the court opens immediately; model selection and loading happen in the window.

Read `v`, `type`, and `action` from each record, then use its event-specific fields. Consumers of v1 can ignore unrecognized types and fields. Treat `display.text` as transcript text, including when it contains a string that resembles a command.

```jsonl
{"v":1,"type":"accepted","action":"/intake","text":"Run the tests","source":"input"}
{"v":1,"type":"stage","action":"think_start","state":"think_start","actor":"planner"}
{"v":1,"type":"stage","action":"think_end","state":"think_end","actor":"planner"}
{"v":1,"type":"stage","action":"dispatch","state":"dispatch","actor":"coder","text":"Work on example.py"}
{"v":1,"type":"stage","action":"/work","state":"working","actor":"coder","text":"Working on example.py"}
{"v":1,"type":"guard","action":"/guard 3","guard":3,"reason":"repeated invalid format or mixed edits","text":"src/example.py"}
{"v":1,"type":"stage","action":"coder_result","state":"coder_result","actor":"coder"}
{"v":1,"type":"stage","action":"/deliver","state":"report","actor":"planner","text":"Report ready"}
{"v":1,"type":"rating","action":"rating","prompt_id":"result-id","estimate":4}
{"v":1,"type":"rating","action":"/rate 5","prompt_id":"result-id","score":5,"accepted":true}
```

| Type | Action and payload |
|---|---|
| `accepted` | `/intake`, with `text` and `source` (`input` or `queue`). Queued intake starts at the scroll table. |
| `stage` | `/work` starts work, `/retry` shows the coder reporting a problem, `/deliver` presents a final report, and `/stop` settles a cancelled or interrupted turn. Other `state` values describe progress. |
| `guard` | `/guard N`, with integer `guard` and a `reason`. Emitted by the guard branch in Coder. |
| `display` | Transcript `text`; optional `channel` distinguishes `think` from regular output. |
| `answer` | Final planner response in `text`, delivered to the conversation pane. |
| `request` | Interactive controller prompt in `text`, such as a model selection question. |
| `status` | Current progress `text`, effort level, and RTL mode for the live input toolbar. |
| `session` | Startup lifecycle. Always includes `workspace` and `phase` (`starting`, `selecting`, `loading`, `ready`, or `error`); `text` explains the current state. Closing the window during startup cancels startup; a late completion does not launch a controller. |
| `operation_result` | Tool name and result text. Script runs include the measured duration in seconds and exit code. The GUI folds successful results and expands failures. |
| `metrics` | Stream measurements include `actor`, `model`, `context_limit`, and `elapsed_seconds`. `input_tokens` and `output_tokens` appear only when the backend reports usage; absent fields mean unavailable, not zero. Usage-only chunks update measurements but do not count as model output. Content, reasoning, and streamed tool-call deltas remain part of the model stream. |
| `approval`, `question` | Backend `prompt` with `prompt_id`. `approval_response` reports `approved`; `question_response` reports `text`. `approval_cleared` closes the prompt. |
| `queue`, `queue_choice` | `queue add`, `queue edit`, `queue delete`, `queue clear`, `queue pop`, or `/reset`, with the resulting `count`. `queue_choice` provides `/scrolls` and `/new` when the queue can be used. |
| `rating` | `rating` requests a score, with `prompt_id` and `estimate`. `/rate N` with `accepted: true` and integer `score` from 0 to 5 confirms it. `rating_cleared` closes feedback and includes a `reason`. |
| `close` | The controller exited. |

LORD represents the planner. `think_start` and `think_end` bound a planner stream, and `dispatch` shows LORD handing an assignment to the artisan. `/work` with `actor: "coder"` shows the artisan at the bench. `actor: "tool"` denotes a direct script run. A `coder_result` after an assignment shows the artisan taking a tablet to LORD and returning to the bench. The next planner stream can then show LORD reviewing it. `/deliver` brings the planner's final report from LORD to the seated player.

Guard IDs 1–5 represent stream repetition, consecutive unchanged edits, repeated invalid edits without execution, repeated identical runtime errors, and the coder attempt limit. The court plays the whip scene for 1, 3 and 5, and the sword-shadow replacement for 2 and 4. Guard 6 plays the player's rebuke when a prior failure blocks delegation. Guard 7 plays the player's sword scene and the Lord's return with four attendants when the graph reaches its iteration limit. IDs 8–10 have no assigned scene.

Use `/rate 0` through `/rate 5` after a report. Score 0 plays the same theatrical sword ceremony as guard 2 or 4. Scores 1 through 5 award an apple, plain bread, a meal, coins and a coin pouch, respectively. The seated player gives the reward to the Lord, who passes it to the artisan. The score determines the reward.

In Tk the scene returns to ready if no feedback is given within 30 seconds of delivery. Use `/skip` to do so immediately. Both paths preserve queued requests and close the rating without recording a score.

An in-process frontend can send `{type: "input", text}` or structured `{type: "approval_response", prompt_id, approved}`, `{type: "rating_response", prompt_id, score}` and `{type: "rating_timeout", prompt_id}` messages. The controller checks response IDs against the active prompt. External clients can tail the event file and use terminal commands for input. The JSONL file is an output stream.

A custom Python frontend can launch Coder with `main(scene_runner=run_scene)`. Its `run_scene(entry_queue, event_queue, on_ready)` initializes the UI, calls `on_ready()` once to start the controller, and runs its event loop. Sending `/exit` through the entry queue shuts down the controller.


