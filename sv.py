import json, os
from flask import Flask, render_template, request
from flask_socketio import SocketIO, emit
from cryptography.fernet import Fernet
from datetime import datetime

app = Flask(__name__)
app.config['SECRET_KEY'] = 'secure_key_haui_2026'
socketio = SocketIO(app, max_http_buffer_size=25 * 1024 * 1024)

KEY = b'u7M7X6JkLpQv9A_8p_Gv7XhE6jW6nN5mH-W9fL-X5o8='
cipher = Fernet(KEY)

USER_FILE = 'users.json'
HISTORY_FILE = 'chat_history.json'


def load_data(file, default):
    if os.path.exists(file):
        with open(file, 'r', encoding='utf-8') as f:
            try:
                return json.load(f)
            except:
                return default
    return default


def save_data(file, data):
    with open(file, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=4)


users_online = {}


@app.route('/')
def index():
    return render_template('giaodienchat.html')


@socketio.on('register_account')
def handle_reg(data):
    user, pwd = data.get('user'), data.get('pwd')
    db = load_data(USER_FILE, {})
    if user in db:
        emit('auth_response', {'status': 'error', 'msg': 'Tài khoản đã tồn tại!'})
    else:
        db[user] = pwd
        save_data(USER_FILE, db)
        emit('auth_response', {'status': 'success', 'msg': 'Đăng ký thành công!'})


@socketio.on('login')
def handle_login(data):
    user, pwd = data.get('user'), data.get('pwd')
    db = load_data(USER_FILE, {})
    if user in db and db.get(user) == pwd:
        users_online[user] = request.sid
        emit('login_success', {'username': user})

        # Đồng bộ cấu trúc dữ liệu mới lên giao diện người dùng
        emit('load_all_history', load_data(HISTORY_FILE, {"all": {"messages": [], "deleted_by": []}}))
        emit('update_user_list', list(db.keys()), broadcast=True)
        emit('update_online_status', list(users_online.keys()), broadcast=True)
    else:
        emit('auth_response', {'status': 'error', 'msg': 'Sai tài khoản hoặc mật khẩu!'})


@socketio.on('message')
def handle_message(data):
    user, msg, target = data.get('user'), data.get('msg'), data.get('target')
    chat_key = 'all' if target == 'all' else "-".join(sorted([user, target]))
    now = datetime.now().strftime("%H:%M")

    history = load_data(HISTORY_FILE, {"all": {"messages": [], "deleted_by": []}})

    # Chuẩn hóa dữ liệu sang cấu trúc từ điển mới để quản lý deleted_by độc lập
    if chat_key not in history:
        history[chat_key] = {"messages": [], "deleted_by": []}
    elif isinstance(history[chat_key], list):
        history[chat_key] = {"messages": history[chat_key], "deleted_by": []}

    msg_obj = {"type": "text", "user": user, "msg": msg, "target": target, "time": now, "status": "sent",
               "is_revoked": False}
    history[chat_key]["messages"].append(msg_obj)

    # Có tin nhắn mới phát sinh -> Tự động khôi phục trạng thái hiển thị cho cả hai người
    history[chat_key]["deleted_by"] = []

    save_data(HISTORY_FILE, history)
    enc = cipher.encrypt(f"[{target}] {user}: {msg}".encode())
    print(f"[*] AES Log: {enc.decode()[:70]}...")
    if target == 'all':
        emit('render_msg', msg_obj, broadcast=True)
    else:
        if target in users_online: emit('render_msg', msg_obj, to=users_online[target])
        emit('render_msg', msg_obj, to=request.sid)


@socketio.on('file_upload')
def handle_file(data):
    user, name, target, file_data = data.get('user'), data.get('name'), data.get('target'), data.get('data')
    chat_key = 'all' if target == 'all' else "-".join(sorted([user, target]))
    now = datetime.now().strftime("%H:%M")

    history = load_data(HISTORY_FILE, {"all": []})
    if chat_key not in history:
        history[chat_key] = {"messages": [], "deleted_by": []}
    elif isinstance(history[chat_key], list):
        history[chat_key] = {"messages": history[chat_key], "deleted_by": []}

    file_obj = {"type": "file", "user": user, "name": name, "data": file_data, "target": target, "time": now,
                "status": "sent", "is_revoked": False}
    history[chat_key]["messages"].append(file_obj)

    # Tự động hiển thị lại hộp thoại nếu có tệp tin mới gửi đến
    history[chat_key]["deleted_by"] = []
    save_data(HISTORY_FILE, history)

    if target == 'all':
        emit('render_file', file_obj, broadcast=True)
    else:
        if target in users_online: emit('render_file', file_obj, to=users_online[target])
        emit('render_file', file_obj, to=request.sid)


@socketio.on('mark_seen')
def handle_seen(data):
    user, target = data.get('user'), data.get('target')
    if target == 'all': return
    chat_key = "-".join(sorted([user, target]))
    history = load_data(HISTORY_FILE, {"all": []})

    if chat_key in history and "messages" in history[chat_key]:
        changed = False
        for msg in history[chat_key]["messages"]:
            if msg['user'] == target and msg.get('status') != 'seen':
                msg['status'] = 'seen'
                changed = True
        if changed:
            save_data(HISTORY_FILE, history)
            if target in users_online: emit('update_seen', {'seen_by': user}, to=users_online[target])


# --- SỬA TÍNH NĂNG: CHỈ ẨN TIN NHẮN PHÍA NGƯỜI BẤM XÓA (ZALO STYLE) ---
@socketio.on('clear_chat')
def handle_clear(data):
    user, target = data.get('user'), data.get('target')
    chat_key = 'all' if target == 'all' else "-".join(sorted([user, target]))
    history = load_data(HISTORY_FILE, {"all": []})

    if chat_key in history:
        # Nếu dữ liệu cũ là dạng mảng phẳng, chuyển đổi sang cấu trúc đối tượng
        if isinstance(history[chat_key], list):
            history[chat_key] = {"messages": history[chat_key], "deleted_by": []}

        # Thêm tên tài khoản người vừa bấm nút xóa vào danh sách loại trừ
        if user not in history[chat_key]["deleted_by"]:
            history[chat_key]["deleted_by"].append(user)

        # Điều kiện xóa vĩnh viễn dữ liệu: Nhóm chung HOẶC cả hai người cùng bấm xóa
        if target == 'all' or len(history[chat_key]["deleted_by"]) >= 2:
            history[chat_key]["messages"] = []
            history[chat_key]["deleted_by"] = []

        save_data(HISTORY_FILE, history)

        # Chỉ phát lệnh xóa cục bộ tới đúng máy người bấm nút, máy bên kia giữ nguyên dữ liệu
        emit('chat_cleared', {'target': target}, to=request.sid)


@socketio.on('revoke_message')
def handle_revoke(data):
    chat_key = data.get('chat_key')
    index = data.get('index')

    history = load_data(HISTORY_FILE, {"all": []})
    if chat_key in history and "messages" in history[chat_key] and index < len(history[chat_key]["messages"]):
        msg_obj = history[chat_key]["messages"][index]
        msg_obj["is_revoked"] = True
        msg_obj["msg"] = "Tin nhắn đã được thu hồi"
        if "data" in msg_obj: del msg_obj["data"]

        save_data(HISTORY_FILE, history)
        emit('message_revoked', {'chat_key': chat_key, 'index': index, 'msg_obj': msg_obj}, broadcast=True)


@socketio.on('disconnect')
def handle_disconnect():
    for user, sid in list(users_online.items()):
        if sid == request.sid:
            del users_online[user]
            break
    emit('update_online_status', list(users_online.keys()), broadcast=True)


if __name__ == '__main__':
    # Hỗ trợ chạy mạng nội bộ trường HaUI và chạy test qua đường truyền public
    #socketio.run(app, host='0.0.0.0', port=5000, debug=True)
    socketio.run(app, host='127.0.0.1', port=5000, debug=True)



