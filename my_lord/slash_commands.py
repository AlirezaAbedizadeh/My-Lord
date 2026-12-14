"""Command suggestions shared by the terminal and the court input."""

from .i18n import current_text, tr

VALID_EFFORTS = ("none", "low", "medium", "high")

SLASH_COMMANDS = (
    ("/help", tr("نمایش فهرست فرمان‌ها", "Show available commands")),
    ("/effort", tr("تغییر سطح تفکر پیش‌فرض؛ none، low، medium یا high", "Set default reasoning effort: none, low, medium, or high")),
    ("/think:none", tr("ارسال همین پیام بدون تفکر", "Send this message without reasoning")),
    ("/think:low", tr("ارسال همین پیام با تفکر کم", "Send this message with low reasoning effort")),
    ("/think:medium", tr("ارسال همین پیام با تفکر متوسط", "Send this message with medium reasoning effort")),
    ("/think:high", tr("ارسال همین پیام با تفکر زیاد", "Send this message with high reasoning effort")),
    ("/think", tr("روشن یا خاموش کردن نمایش زندهٔ تفکر پلنر", "Toggle live Planner reasoning")),
    ("/queue", tr("نمایش صف پیام‌های در انتظار", "Show queued messages")),
    ("/qedit", tr("ویرایش صف؛ /qedit <شماره> <متن جدید>", "Edit a queued message: /qedit <number> <new text>")),
    ("/qdel", tr("حذف از صف؛ /qdel <شماره>", "Remove a queued message: /qdel <number>")),
    ("/qclear", tr("خالی کردن صف", "Clear the message queue")),
    ("/next", tr("ارسال قدیمی‌ترین پیام صف", "Send the oldest queued message")),
    ("/scrolls", tr("برداشتن قدیمی‌ترین پیام از صف", "Run the oldest queued message")),
    ("/new", tr("دادن فرمان جدید با حفظ صف", "Enter a new command and keep the queue")),
    ("/rate", tr("امتیاز به گزارش فعلی از ۰ تا ۵", "Rate the current report from 0 to 5")),
    ("/skip", tr("رد شدن از امتیازدهی", "Skip rating the current report")),
    ("/stop", tr("توقف اجرای فعلی", "Stop the current run")),
    ("/plan", tr("نمایش وضعیت پلن فعلی", "Show the current plan")),
    ("/rtl", tr("تغییر نمایش فارسی بین auto، reshape و native", "Change bidirectional rendering: auto, reshape, or native")),
    ("/models", tr("تغییر مدل‌های Planner و Coder", "Change the Planner and Coder models")),
    ("/mcp", tr("انتخاب ابزارهای MCP؛ /mcp all یا /mcp off", "Choose MCP tools: /mcp all or /mcp off")),
    ("/reset", tr("پاک کردن پلن، صف و حافظهٔ گفتگو", "Clear the plan, queue, and conversation history")),
    ("/exit", tr("خروج از برنامه", "Exit My Lord")),
)


def slash_completions(text_before_cursor):
    """Yield (value, help text, number of characters to replace)."""
    prefix = text_before_cursor.lstrip().lower()
    if not prefix.startswith("/"):
        return
    command, separator, argument = prefix.partition(" ")
    if not separator:
        for value, description in SLASH_COMMANDS:
            if value.startswith(command):
                yield value, current_text(description), len(command)
        return
    if command == "/effort":
        choices = VALID_EFFORTS
    elif command == "/rate":
        choices = tuple(str(score) for score in range(6))
    else:
        return
    for value in choices:
        if value.startswith(argument):
            yield value, "", len(argument)
