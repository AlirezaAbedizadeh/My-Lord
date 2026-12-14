"""Command suggestions shared by the terminal and the court input."""

VALID_EFFORTS = ("none", "low", "medium", "high")

SLASH_COMMANDS = (
    ("/help", "نمایش فهرست فرمان‌ها"),
    ("/effort", "تغییر سطح تفکر پیش‌فرض؛ none، low، medium یا high"),
    ("/think:none", "ارسال همین پیام بدون تفکر"),
    ("/think:low", "ارسال همین پیام با تفکر کم"),
    ("/think:medium", "ارسال همین پیام با تفکر متوسط"),
    ("/think:high", "ارسال همین پیام با تفکر زیاد"),
    ("/think", "روشن یا خاموش کردن نمایش زندهٔ تفکر پلنر"),
    ("/queue", "نمایش صف پیام‌های در انتظار"),
    ("/qedit", "ویرایش صف؛ /qedit <شماره> <متن جدید>"),
    ("/qdel", "حذف از صف؛ /qdel <شماره>"),
    ("/qclear", "خالی کردن صف"),
    ("/next", "ارسال قدیمی‌ترین پیام صف"),
    ("/scrolls", "برداشتن قدیمی‌ترین پیام از صف"),
    ("/new", "دادن فرمان جدید با حفظ صف"),
    ("/rate", "امتیاز به گزارش فعلی از ۰ تا ۵"),
    ("/skip", "رد شدن از امتیازدهی"),
    ("/stop", "توقف اجرای فعلی"),
    ("/plan", "نمایش وضعیت پلن فعلی"),
    ("/rtl", "تغییر نمایش فارسی بین auto، reshape و native"),
    ("/models", "تغییر مدل‌های Planner و Coder"),
    ("/mcp", "انتخاب ابزارهای MCP؛ /mcp all یا /mcp off"),
    ("/reset", "پاک کردن پلن، صف و حافظهٔ گفتگو"),
    ("/exit", "خروج از برنامه"),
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
                yield value, description, len(command)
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
