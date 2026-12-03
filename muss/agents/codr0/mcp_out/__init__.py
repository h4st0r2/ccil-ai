from fs_web_ops import file_list, file_read, file_write, web_fetch
from queue_ops import mark_answered, queue_read
from sys_ops import dbg_history, health, nullclaw_dispatch, uac_request
from tg_ops import telegram_send, telegram_send_document, telegram_send_photo

DISPATCH = {
    "queue_read": queue_read, "mark_answered": mark_answered,
    "telegram_send": telegram_send, "telegram_send_photo": telegram_send_photo, "telegram_send_document": telegram_send_document,
    "uac_request": uac_request, "web_fetch": web_fetch,
    "file_list": file_list, "file_read": file_read, "file_write": file_write,
    "nullclaw_dispatch": nullclaw_dispatch, "dbg_history": dbg_history, "health": health,
}
