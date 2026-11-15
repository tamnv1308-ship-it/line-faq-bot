"""Read-only Google Sheets FAQ commands after the existing Telegram access gate.

No worker control, broadcasts, CO creation, or changes to the LINE dispatcher.
"""
import unicodedata


RESERVED = {'co', 'bot', 'gom', 'mokhoa', 'listadm', 'tongket', 'ketqua',
            'xacnhan', 'huy', 'sua', 'xem', 'taoco', 'gia', 'congcu', 'start',
            'say', 'sendall', 'test', 'testreport'}


def normalize(text):
    return ' '.join(unicodedata.normalize('NFC', str(text or '')).split()).casefold()


def parse(text, username):
    text = str(text or '').strip()
    if not text.startswith(('!', '/')):
        return None
    head, _, tail = text[1:].partition(' ')
    name, mention, target = head.partition('@')
    if mention and normalize(target) != normalize(username):
        return None
    name = normalize(name)
    if name == 'faq':
        return 'lookup', normalize(tail)
    if name in RESERVED:
        return None
    if name in {'list', 'reload'} and not tail.strip():
        return name, ''
    return 'lookup', normalize(name + ' ' + tail)


def install(reply, sheet, *, owner, admins=(), username='', logger=None):
    allowed_admins = {owner, *admins}

    def handle(event):
        if getattr(event, 'platform', None) != 'telegram':
            return False
        request = parse(event.message.text, username)
        if request is None:
            return False
        action, query = request
        if action in {'list', 'reload'} and getattr(event.source, 'user_id', None) not in allowed_admins:
            reply(event.reply_token, 'Lệnh này chỉ dành cho tài khoản ADM đã được cấp quyền.')
            return True
        if action == 'lookup' and query in {'', 'help'}:
            reply(event.reply_token,
                  'Tra cứu Google Sheets: !demo hoặc /demo.\n'
                  'Dùng /faq <từ khóa> với các tên trùng lệnh BOT, ví dụ /faq co.\n'
                  'Trong nhóm, có thể dùng /demo@' + username + '.\n'
                  'ADM: /list xem từ khóa · /reload đọc bản mới. Tự cập nhật sau tối đa 5 phút.')
            return True
        try:
            data = sheet.reload() if action == 'reload' else sheet.load_sheet()
            if action == 'reload':
                answer = '✅ Đã đọc lại Google Sheets: ' + str(len(data)) + ' từ khóa.'
            elif action == 'list':
                answer = '📚 Từ khóa Google Sheets\n\n' + '\n'.join('• ' + key for key in sorted(data))
                if not data:
                    answer = 'Chưa có từ khóa trong Google Sheets.'
            else:
                # Exact lookup first: a shorter keyword must not shadow !demo.
                result = {normalize(key): value for key, value in data.items()}.get(query)
                answer = ('✅ Em tìm được thông tin:\n\n' + str(result) if result is not None else
                          'Chưa có từ khóa “' + query + '” trong Google Sheets. Gõ đúng tên lệnh cũ, ví dụ !demo.')
        except Exception as error:
            # Google responses can include private sheet IDs or credentials.
            if logger:
                logger.warning('Telegram FAQ source unavailable (%s).', type(error).__name__)
            answer = 'Tạm thời chưa đọc được Google Sheets. Em gửi lại lệnh sau ít phút nhé.'
        # Let the existing Telegram delivery ledger handle failed/duplicate sends.
        reply(event.reply_token, answer)
        return True

    return handle
