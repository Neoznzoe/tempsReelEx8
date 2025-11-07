import base64
import hashlib
import http.server
import json
import logging
import os
import secrets
import socket
import sqlite3
import threading
import time
from datetime import datetime
from http import HTTPStatus
from typing import Dict, List, Optional
from urllib.parse import parse_qs, urlparse

DB_PATH = "app.db"
PUBLIC_DIR = os.path.join(os.path.dirname(__file__), "public")
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
MAX_CONTENT_LENGTH = 280
MAX_ITEMS_PER_USER = 50
LOG_LIMIT = 40

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")


def utc_ts() -> float:
    return time.time()


def utc_iso(ts: Optional[float] = None) -> str:
    return datetime.utcfromtimestamp(ts if ts is not None else utc_ts()).isoformat() + "Z"


class Database:
    def __init__(self, path: str):
        self.path = path
        self.lock = threading.Lock()
        self._ensure_schema()

    def _ensure_schema(self) -> None:
        with sqlite3.connect(self.path) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    username TEXT UNIQUE NOT NULL,
                    password_hash TEXT NOT NULL,
                    salt TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL,
                    content TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    FOREIGN KEY(user_id) REFERENCES users(id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS logs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message TEXT NOT NULL,
                    created_at REAL NOT NULL
                )
                """
            )
            conn.commit()

    def _execute(self, query: str, params: tuple = (), fetch: bool = False, one: bool = False):
        with self.lock:
            with sqlite3.connect(self.path) as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.execute(query, params)
                if fetch:
                    rows = cur.fetchall()
                    if one:
                        return rows[0] if rows else None
                    return rows
                conn.commit()
                return cur.lastrowid

    def add_log(self, message: str) -> None:
        trimmed = message[:200]
        self._execute(
            "INSERT INTO logs (message, created_at) VALUES (?, ?)",
            (trimmed, utc_ts()),
        )
        # keep only latest LOG_LIMIT*3 entries to bound size
        self._execute(
            "DELETE FROM logs WHERE id NOT IN (SELECT id FROM logs ORDER BY id DESC LIMIT ?)",
            (LOG_LIMIT * 3,),
        )

    def get_recent_logs(self) -> List[sqlite3.Row]:
        return list(
            self._execute(
                "SELECT message, created_at FROM logs ORDER BY id DESC LIMIT ?",
                (LOG_LIMIT,),
                fetch=True,
            )
        )[::-1]

    # User management
    def create_user(self, username: str, password: str) -> None:
        salt = secrets.token_bytes(16)
        hashed = self._hash_password(password, salt)
        try:
            self._execute(
                "INSERT INTO users (username, password_hash, salt, created_at) VALUES (?, ?, ?, ?)",
                (username, hashed, salt.hex(), utc_ts()),
            )
        except sqlite3.IntegrityError as exc:
            raise ValueError("username_taken") from exc

    def _hash_password(self, password: str, salt: bytes) -> str:
        digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, 120000)
        return digest.hex()

    def authenticate(self, username: str, password: str) -> Optional[int]:
        row = self._execute(
            "SELECT id, password_hash, salt FROM users WHERE username = ?",
            (username,),
            fetch=True,
            one=True,
        )
        if not row:
            return None
        salt = bytes.fromhex(row["salt"])
        hashed = self._hash_password(password, salt)
        if secrets.compare_digest(hashed, row["password_hash"]):
            return int(row["id"])
        return None

    def get_user(self, user_id: int) -> Optional[sqlite3.Row]:
        return self._execute(
            "SELECT id, username FROM users WHERE id = ?",
            (user_id,),
            fetch=True,
            one=True,
        )

    def get_user_by_token(self, token: str) -> Optional[sqlite3.Row]:
        row = self._execute(
            "SELECT sessions.user_id, users.username FROM sessions JOIN users ON users.id = sessions.user_id WHERE token = ?",
            (token,),
            fetch=True,
            one=True,
        )
        return row

    def create_session(self, user_id: int) -> str:
        token = secrets.token_hex(32)
        self._execute(
            "INSERT INTO sessions (token, user_id, created_at) VALUES (?, ?, ?)",
            (token, user_id, utc_ts()),
        )
        return token

    # Item management
    def get_items(self) -> List[sqlite3.Row]:
        return self._execute(
            """
            SELECT items.id, items.content, items.user_id, users.username, items.created_at, items.updated_at
            FROM items JOIN users ON users.id = items.user_id
            ORDER BY items.id ASC
            """,
            fetch=True,
        )

    def get_item(self, item_id: int) -> Optional[sqlite3.Row]:
        return self._execute(
            """
            SELECT items.id, items.user_id, items.content, items.created_at, items.updated_at, users.username
            FROM items JOIN users ON users.id = items.user_id
            WHERE items.id = ?
            """,
            (item_id,),
            fetch=True,
            one=True,
        )

    def count_items_by_user(self, user_id: int) -> int:
        row = self._execute(
            "SELECT COUNT(*) as count FROM items WHERE user_id = ?",
            (user_id,),
            fetch=True,
            one=True,
        )
        return int(row["count"]) if row else 0

    def add_item(self, user_id: int, content: str) -> sqlite3.Row:
        now = utc_ts()
        item_id = self._execute(
            "INSERT INTO items (user_id, content, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (user_id, content, now, now),
        )
        return self.get_item(item_id)

    def update_item(self, item_id: int, content: str) -> sqlite3.Row:
        now = utc_ts()
        self._execute(
            "UPDATE items SET content = ?, updated_at = ? WHERE id = ?",
            (content, now, item_id),
        )
        return self.get_item(item_id)

    def delete_item(self, item_id: int) -> None:
        self._execute("DELETE FROM items WHERE id = ?", (item_id,))


db = Database(DB_PATH)


class JSONResponseMixin:
    def parse_json_body(self):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0:
            return None
        data = self.rfile.read(length)
        try:
            return json.loads(data.decode("utf-8"))
        except json.JSONDecodeError:
            return None

    def send_json(self, payload: Dict, status: int = 200):
        data = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def send_error_json(self, status: int, message: str):
        self.send_json({"error": message}, status=status)


class AppHandler(JSONResponseMixin, http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=PUBLIC_DIR, **kwargs)

    def log_message(self, format: str, *args):
        logging.info("HTTP %s - %s", self.address_string(), format % args)

    def _extract_token(self) -> Optional[str]:
        auth = self.headers.get("Authorization")
        if not auth:
            return None
        if not auth.startswith("Bearer "):
            return None
        return auth.split(" ", 1)[1].strip()

    def _require_auth(self) -> Optional[sqlite3.Row]:
        token = self._extract_token()
        if not token:
            self.send_error_json(HTTPStatus.UNAUTHORIZED, "missing_token")
            return None
        session = db.get_user_by_token(token)
        if not session:
            self.send_error_json(HTTPStatus.UNAUTHORIZED, "invalid_token")
            return None
        return session

    def do_POST(self):
        if self.path == "/api/register":
            self.handle_register()
        elif self.path == "/api/login":
            self.handle_login()
        else:
            super().do_POST()

    def do_GET(self):
        if self.path == "/api/items":
            session = self._require_auth()
            if not session:
                return
            rows = db.get_items()
            payload = [
                {
                    "id": row["id"],
                    "content": row["content"],
                    "user_id": row["user_id"],
                    "username": row["username"],
                    "created_at": row["created_at"],
                    "updated_at": row["updated_at"],
                }
                for row in rows
            ]
            self.send_json({"items": payload})
        elif self.path == "/api/logs":
            session = self._require_auth()
            if not session:
                return
            logs = [
                {
                    "message": row["message"],
                    "created_at": row["created_at"],
                }
                for row in db.get_recent_logs()
            ]
            self.send_json({"logs": logs})
        else:
            if self.path == "/":
                return super().do_GET()
            return super().do_GET()

    def handle_register(self):
        data = self.parse_json_body() or {}
        username = (data.get("username") or "").strip()
        password = data.get("password") or ""
        if not username or not password:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "missing_credentials")
            return
        if not username.isalnum() or len(username) < 3 or len(username) > 20:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "invalid_username")
            return
        if len(password) < 6:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "weak_password")
            return
        try:
            db.create_user(username, password)
        except ValueError:
            self.send_error_json(HTTPStatus.CONFLICT, "username_taken")
            return
        user_id = db.authenticate(username, password)
        token = db.create_session(user_id)
        db.add_log(f"User {username} registered")
        self.send_json({"token": token, "username": username})

    def handle_login(self):
        data = self.parse_json_body() or {}
        username = (data.get("username") or "").strip()
        password = data.get("password") or ""
        if not username or not password:
            self.send_error_json(HTTPStatus.BAD_REQUEST, "missing_credentials")
            return
        user_id = db.authenticate(username, password)
        if not user_id:
            self.send_error_json(HTTPStatus.UNAUTHORIZED, "invalid_credentials")
            return
        token = db.create_session(user_id)
        db.add_log(f"User {username} logged in")
        self.send_json({"token": token, "username": username})


class WebSocketClient:
    def __init__(self, conn: socket.socket, address, user_id: int, username: str):
        self.conn = conn
        self.address = address
        self.user_id = user_id
        self.username = username
        self.connected_at = utc_ts()
        self.last_seen = utc_ts()


class WebSocketHub:
    def __init__(self, host: str, port: int, database: Database):
        self.host = host
        self.port = port
        self.db = database
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.clients: Dict[socket.socket, WebSocketClient] = {}
        self.clients_lock = threading.Lock()

    def start(self):
        self.sock.bind((self.host, self.port))
        self.sock.listen(32)
        logging.info("WebSocket listening on %s:%s", self.host, self.port)
        threading.Thread(target=self._accept_loop, daemon=True).start()

    def _accept_loop(self):
        while True:
            conn, addr = self.sock.accept()
            threading.Thread(target=self._handle_connection, args=(conn, addr), daemon=True).start()

    def _handle_connection(self, conn: socket.socket, addr):
        try:
            token, username, user_id = self._perform_handshake(conn)
            if not token:
                return
            client = WebSocketClient(conn, addr, user_id, username)
            with self.clients_lock:
                self.clients[conn] = client
            self.db.add_log(f"{username} connected via WebSocket")
            self.broadcast_monitor()
            self.send_initial_state(client)
            self.broadcast_presence()
            self._receive_loop(client)
        except Exception as exc:
            logging.exception("WebSocket error: %s", exc)
        finally:
            self._disconnect(conn)

    def _disconnect(self, conn: socket.socket):
        with self.clients_lock:
            client = self.clients.pop(conn, None)
        try:
            conn.close()
        except OSError:
            pass
        if client:
            self.db.add_log(f"{client.username} disconnected")
            self.broadcast_monitor()
            self.broadcast_presence()

    def _perform_handshake(self, conn: socket.socket):
        conn.settimeout(5)
        request = b""
        while b"\r\n\r\n" not in request:
            chunk = conn.recv(1024)
            if not chunk:
                return None, None, None
            request += chunk
            if len(request) > 8192:
                return None, None, None
        headers = request.decode("utf-8", errors="ignore").split("\r\n")
        request_line = headers[0]
        try:
            _, path, _ = request_line.split(" ")
        except ValueError:
            return None, None, None
        header_map = {}
        for line in headers[1:]:
            if ":" in line:
                key, value = line.split(":", 1)
                header_map[key.strip().lower()] = value.strip()
        if header_map.get("upgrade", "").lower() != "websocket":
            return None, None, None
        key = header_map.get("sec-websocket-key")
        if not key:
            return None, None, None
        accept_token = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("utf-8")).digest()).decode("utf-8")
        response = (
            "HTTP/1.1 101 Switching Protocols\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Accept: {accept_token}\r\n\r\n"
        )
        conn.sendall(response.encode("utf-8"))
        parsed = urlparse(path)
        params = parse_qs(parsed.query)
        token = params.get("token", [None])[0]
        if not token:
            self._send_close(conn, 4001)
            return None, None, None
        session = self.db.get_user_by_token(token)
        if not session:
            self._send_close(conn, 4003)
            return None, None, None
        username = session["username"]
        user_id = session["user_id"]
        conn.settimeout(None)
        return token, username, user_id

    def _receive_loop(self, client: WebSocketClient):
        conn = client.conn
        while True:
            message = self._recv_message(conn)
            if message is None:
                break
            client.last_seen = utc_ts()
            try:
                payload = json.loads(message)
            except json.JSONDecodeError:
                continue
            self._handle_message(client, payload)

    def _handle_message(self, client: WebSocketClient, payload: Dict):
        mtype = payload.get("type")
        if mtype == "add_item":
            content = self._sanitize_content(payload.get("content", ""))
            if not content:
                self._send_error(client, "invalid_content")
                return
            count = db.count_items_by_user(client.user_id)
            if count >= MAX_ITEMS_PER_USER:
                self._send_error(client, "limit_reached")
                return
            item = db.add_item(client.user_id, content)
            db.add_log(f"{client.username} added item #{item['id']}")
            self.broadcast({
                "type": "item_added",
                "item": self._serialize_item(item),
            })
            self.broadcast_monitor()
        elif mtype == "update_item":
            item_id = payload.get("id")
            content = self._sanitize_content(payload.get("content", ""))
            if not isinstance(item_id, int) or not content:
                self._send_error(client, "invalid_payload")
                return
            item = db.get_item(item_id)
            if not item:
                self._send_error(client, "not_found")
                return
            if int(item["user_id"]) != client.user_id:
                self._send_error(client, "forbidden")
                return
            updated = db.update_item(item_id, content)
            db.add_log(f"{client.username} updated item #{item_id}")
            self.broadcast({
                "type": "item_updated",
                "item": self._serialize_item(updated),
            })
            self.broadcast_monitor()
        elif mtype == "delete_item":
            item_id = payload.get("id")
            if not isinstance(item_id, int):
                self._send_error(client, "invalid_payload")
                return
            item = db.get_item(item_id)
            if not item:
                self._send_error(client, "not_found")
                return
            if int(item["user_id"]) != client.user_id:
                self._send_error(client, "forbidden")
                return
            db.delete_item(item_id)
            db.add_log(f"{client.username} deleted item #{item_id}")
            self.broadcast({"type": "item_deleted", "id": item_id})
            self.broadcast_monitor()
        elif mtype == "ping":
            timestamp = payload.get("timestamp")
            self.send(client.conn, json.dumps({
                "type": "pong",
                "timestamp": timestamp,
                "server_time": utc_ts(),
            }))
        elif mtype == "request_logs":
            logs = [
                {
                    "message": row["message"],
                    "created_at": row["created_at"],
                }
                for row in db.get_recent_logs()
            ]
            self.send(client.conn, json.dumps({"type": "logs", "logs": logs}))

    def send_initial_state(self, client: WebSocketClient):
        items = [self._serialize_item(row) for row in db.get_items()]
        logs = [
            {
                "message": row["message"],
                "created_at": row["created_at"],
            }
            for row in db.get_recent_logs()
        ]
        payload = {
            "type": "init",
            "items": items,
            "users": self.current_usernames(),
            "monitor": self._monitor_state(),
            "logs": logs,
            "current_user": {
                "user_id": client.user_id,
                "username": client.username,
            },
        }
        self.send(client.conn, json.dumps(payload))

    def broadcast_presence(self):
        payload = json.dumps({
            "type": "presence",
            "users": self.current_usernames(),
            "monitor": self._monitor_state(),
        })
        self.broadcast_raw(payload)

    def broadcast_monitor(self):
        payload = json.dumps({"type": "monitor", "monitor": self._monitor_state()})
        self.broadcast_raw(payload)

    def broadcast(self, payload: Dict):
        self.broadcast_raw(json.dumps(payload))

    def broadcast_raw(self, text: str):
        with self.clients_lock:
            conns = list(self.clients.keys())
        for conn in conns:
            try:
                self.send(conn, text)
            except OSError:
                self._disconnect(conn)

    def send(self, conn: socket.socket, text: str):
        data = text.encode("utf-8")
        header = bytearray()
        header.append(0x81)
        length = len(data)
        if length <= 125:
            header.append(length)
        elif length < (1 << 16):
            header.append(126)
            header.extend(length.to_bytes(2, "big"))
        else:
            header.append(127)
            header.extend(length.to_bytes(8, "big"))
        conn.sendall(header + data)

    def _recv_message(self, conn: socket.socket) -> Optional[str]:
        try:
            first_two = self._recv_exact(conn, 2)
            if not first_two:
                return None
            b1, b2 = first_two
            opcode = b1 & 0x0F
            if opcode == 0x8:
                return None
            masked = (b2 >> 7) & 1
            if not masked:
                return None
            length = b2 & 0x7F
            if length == 126:
                length = int.from_bytes(self._recv_exact(conn, 2), "big")
            elif length == 127:
                length = int.from_bytes(self._recv_exact(conn, 8), "big")
            mask = self._recv_exact(conn, 4)
            data = self._recv_exact(conn, length)
            if data is None:
                return None
            unmasked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            return unmasked.decode("utf-8", errors="ignore")
        except (ConnectionResetError, BrokenPipeError, OSError):
            return None

    def _recv_exact(self, conn: socket.socket, length: int) -> Optional[bytes]:
        data = bytearray()
        while len(data) < length:
            chunk = conn.recv(length - len(data))
            if not chunk:
                return None
            data.extend(chunk)
        return bytes(data)

    def _send_close(self, conn: socket.socket, code: int):
        payload = code.to_bytes(2, "big")
        header = bytearray([0x88, len(payload)])
        try:
            conn.sendall(header + payload)
        except OSError:
            pass
        finally:
            conn.close()

    def _serialize_item(self, row: sqlite3.Row) -> Dict:
        return {
            "id": row["id"],
            "content": row["content"],
            "user_id": row["user_id"],
            "username": row["username"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def current_usernames(self) -> List[Dict]:
        with self.clients_lock:
            clients = list(self.clients.values())
        return [
            {
                "username": c.username,
                "user_id": c.user_id,
                "since": c.connected_at,
                "last_seen": c.last_seen,
            }
            for c in clients
        ]

    def _monitor_state(self) -> Dict:
        with self.clients_lock:
            total = len(self.clients)
        return {
            "connections": total,
            "timestamp": utc_ts(),
        }

    def _sanitize_content(self, content: str) -> Optional[str]:
        if not isinstance(content, str):
            return None
        cleaned = content.strip()
        if not cleaned:
            return None
        if len(cleaned) > MAX_CONTENT_LENGTH:
            cleaned = cleaned[:MAX_CONTENT_LENGTH]
        return cleaned

    def _send_error(self, client: WebSocketClient, code: str):
        self.send(client.conn, json.dumps({"type": "error", "error": code}))


httpd = http.server.ThreadingHTTPServer(("0.0.0.0", 8000), AppHandler)
ws_hub = WebSocketHub("0.0.0.0", 8765, db)


def run_servers():
    ws_hub.start()
    logging.info("HTTP server running on http://localhost:8000")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    run_servers()
