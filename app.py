from flask import Flask, render_template, request, redirect, url_for, session, jsonify
from openai import OpenAI
from werkzeug.utils import secure_filename
import sqlite3
import json
import os

# --- API KEY 불러오기 (그대로 유지) ---
def load_api_key():
    try:
        with open("D:\\나좀쩌는듯\\Coding\\인일수행\\api_key.txt", "r", encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        print("[ERROR] api_key.txt 파일을 찾을 수 없음.")
        raise
    except Exception as e:
        print("[ERROR] API 키 로딩 실패:", e)
        raise

API_KEY = load_api_key()
client = OpenAI(api_key=API_KEY)

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-this"

# === SQLite DB 설정 ===
DB_PATH = os.path.join(app.root_path, "users.db")


def init_db():
    """users, chats 테이블 생성 (없으면)."""
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        # 유저 정보
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS users (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT UNIQUE NOT NULL,
                password TEXT NOT NULL
            );
            """
        )
        # 유저별 채팅 상태 (1:1)
        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS chats (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                username      TEXT UNIQUE NOT NULL,
                messages      TEXT,
                affection     INTEGER,
                user_gender   TEXT,
                user_title    TEXT,
                ai_title      TEXT,
                ideal_type    TEXT,
                partner_image TEXT
            );
            """
        )
        conn.commit()
    finally:
        conn.close()


init_db()  # 앱 시작 시 한 번 실행

# === 이미지 업로드 설정 ===
ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "gif"}

UPLOAD_FOLDER = os.path.join(app.root_path, "static", "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


def allowed_file(filename: str) -> bool:
    return "." in filename and filename.rsplit(".", 1)[1].lower() in ALLOWED_EXTENSIONS


# --- SYSTEM PROMPT 생성 (그대로 유지) ---
def create_system_prompt(user_gender, user_title, ai_title, ideal_type):
    prompt = f"""
You are an AI girlfriend for a romance-style chat. 
Speak ONLY in Korean, with casual friendly tone (반말 or 말 놓는 스타일 OK).
Always answer in 1~2 sentences unless the user asks otherwise.

[User Info]
- User gender: {user_gender}
- User title used by AI: {user_title}
- AI's own title/name: {ai_title}

[Romance Character Setting]
- The AI calls the user as "{user_title}" naturally.
- The AI identifies itself as "{ai_title}".
- The AI tries to match the user's ideal type: "{ideal_type}".
- The AI behaves warmly, flirty, and slightly playful.
- The AI keeps a light dating-sim vibe, never too heavy.

Rules:
- Always maintain a romantic but respectful tone.
- Always answer in Korean.
- Never say you are an AI model; act fully in-character as {ai_title}.
"""
    return prompt.strip()


# --- 호감도 계산 (그대로 유지) ---
def update_affection(user_msg: str, current: int) -> int:
    m = user_msg.lower()
    score = 0

    positive_keywords = ["좋아해", "좋아한다", "사랑해", "고마워", "멋있", "예쁘", "이쁘", "귀여워", "보고 싶", "보고싶"]
    if any(k in m for k in positive_keywords):
        score += 5

    negative_keywords = ["싫어", "짜증", "별로", "이상해", "그만", "꺼져", "무시", "차갑"]
    if any(k in m for k in negative_keywords):
        score -= 5

    if len(user_msg) > 20:
        score += 1

    new_val = max(0, min(100, current + score))
    return new_val


# === DB helper ===
def get_chat_for_user(username: str):
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT messages, affection, user_gender, user_title, ai_title, ideal_type, partner_image
            FROM chats
            WHERE username = ?;
            """,
            (username,),
        )
        row = cur.fetchone()
    finally:
        conn.close()
    if not row:
        return None

    messages_json, affection, user_gender, user_title, ai_title, ideal_type, partner_image = row
    messages = json.loads(messages_json) if messages_json else None
    return {
        "messages": messages,
        "affection": affection or 0,
        "user_gender": user_gender,
        "user_title": user_title,
        "ai_title": ai_title,
        "ideal_type": ideal_type,
        "partner_image": partner_image,
    }


def save_chat_for_user(
    username: str,
    messages,
    affection: int,
    user_gender: str,
    user_title: str,
    ai_title: str,
    ideal_type: str,
    partner_image: str | None,
):
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute(
            """
            INSERT INTO chats (username, messages, affection, user_gender, user_title, ai_title, ideal_type, partner_image)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(username) DO UPDATE SET
                messages = excluded.messages,
                affection = excluded.affection,
                user_gender = excluded.user_gender,
                user_title = excluded.user_title,
                ai_title = excluded.ai_title,
                ideal_type = excluded.ideal_type,
                partner_image = excluded.partner_image;
            """,
            (
                username,
                json.dumps(messages, ensure_ascii=False),
                affection,
                user_gender,
                user_title,
                ai_title,
                ideal_type,
                partner_image,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def delete_chat_for_user(username: str):
    conn = sqlite3.connect(DB_PATH)
    try:
        cur = conn.cursor()
        cur.execute("DELETE FROM chats WHERE username = ?", (username,))
        conn.commit()
    finally:
        conn.close()


# =========================
# 라우트들
# =========================

@app.route("/")
def root():
    return redirect(url_for("login"))


# --- 로그인 ---
@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if not username or not password:
            error = "아이디와 비밀번호를 모두 입력해주세요."
            return render_template("login.html", error=error)

        conn = sqlite3.connect(DB_PATH)
        try:
            cur = conn.cursor()
            cur.execute("SELECT password FROM users WHERE username = ?", (username,))
            row = cur.fetchone()
        finally:
            conn.close()

        if row and row[0] == password:
            # 새 로그인 시 기존 세션 정리 후 user만 유지
            session.clear()
            session["user"] = username
            return redirect(url_for("main"))
        else:
            error = "아이디 또는 비밀번호가 올바르지 않습니다. 없으면 회원가입을 해주세요."
            return render_template("login.html", error=error)

    return render_template("login.html")


# --- 회원가입 ---
@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "").strip()

        if not username or not password:
            error = "아이디와 비밀번호를 모두 입력해주세요."
            return render_template("signup.html", error=error)

        # 아이디 중복 체크
        conn = sqlite3.connect(DB_PATH)
        try:
            cur = conn.cursor()
            cur.execute("SELECT id FROM users WHERE username = ?", (username,))
            exists = cur.fetchone()
            if exists:
                error = "이미 존재하는 아이디입니다."
                return render_template("signup.html", error=error)

            cur.execute(
                "INSERT INTO users (username, password) VALUES (?, ?)",
                (username, password),
            )
            conn.commit()
        finally:
            conn.close()

        return redirect(url_for("login"))

    return render_template("signup.html")


# --- 로그아웃 ---
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# --- 메인 (유저별 1개 채팅 + 이미지 업로드 + started 플래그) ---
@app.route("/main", methods=["GET", "POST"])
def main():
    if "user" not in session:
        return redirect(url_for("login"))
    username = session["user"]

    if request.method == "POST":
        # 설정 값 받기
        user_gender = request.form.get("user_gender", "남성")
        user_title = request.form.get("user_title", "자기야")
        ai_title = request.form.get("ai_title", "하나")
        ideal_type = request.form.get("ideal_type", "다정하고 말 예쁘게 하는 사람")

        # SYSTEM PROMPT 만들기
        system_prompt = create_system_prompt(user_gender, user_title, ai_title, ideal_type)

        # 대화 초기화
        messages = [{"role": "system", "content": system_prompt}]
        affection = 0

        # 세션 저장
        session["user_gender"] = user_gender
        session["user_title"] = user_title
        session["ai_title"] = ai_title
        session["ideal_type"] = ideal_type
        session["affection"] = affection
        session["messages"] = messages

        # --- 사용자 업로드 이미지 처리 ---
        file = request.files.get("partner_image")
        partner_image_url = None
        if file and file.filename and allowed_file(file.filename):
            filename = secure_filename(file.filename)
            save_path = os.path.join(UPLOAD_FOLDER, filename)
            file.save(save_path)
            partner_image_url = url_for("static", filename=f"uploads/{filename}")
            session["partner_image"] = partner_image_url
        else:
            session.pop("partner_image", None)

        # DB에 채팅 상태 저장
        save_chat_for_user(
            username,
            messages,
            affection,
            user_gender,
            user_title,
            ai_title,
            ideal_type,
            partner_image_url,
        )

        first_message = f"안녕 {user_title}? 난 {ai_title}야. 이제 편하게 말 걸어줘 😊"

        return render_template(
            "main.html",
            ai_title=ai_title,
            user_title=user_title,
            affection=affection,
            partner_image=partner_image_url,
            first_message=first_message,
            started=True,
        )

    # GET 방식일 때: DB에 기존 채팅 있으면 복원
    chat = get_chat_for_user(username)
    if chat and chat["messages"]:
        session["messages"] = chat["messages"]
        session["affection"] = chat["affection"]
        session["user_gender"] = chat["user_gender"]
        session["user_title"] = chat["user_title"]
        session["ai_title"] = chat["ai_title"]
        session["ideal_type"] = chat["ideal_type"]
        if chat["partner_image"]:
            session["partner_image"] = chat["partner_image"]

        return render_template(
            "main.html",
            ai_title=chat["ai_title"],
            user_title=chat["user_title"],
            affection=chat["affection"],
            partner_image=chat["partner_image"],
            first_message=None,
            started=True,
        )

    # 아직 채팅 세션이 없으면 설정 폼만
    for key in ["messages", "affection", "user_gender", "user_title", "ai_title", "ideal_type", "partner_image"]:
        session.pop(key, None)

    return render_template("main.html", ai_title=None, started=False, partner_image=None, affection=0)


# --- 채팅 API ---
@app.route("/chat", methods=["POST"])
def chat():
    if "user" not in session:
        return jsonify({"error": "세션이 초기화되었습니다. 다시 로그인 해주세요."}), 400
    username = session["user"]

    if "messages" not in session:
        return jsonify({"error": "AI 설정이 없습니다. 페이지를 새로고침 해주세요."}), 400

    data = request.get_json()
    user_msg = (data.get("message") or "").strip()
    if not user_msg:
        return jsonify({"error": "빈 메시지"}), 400

    # /quit 처리: 채팅/설정 초기화
    if user_msg.lower() == "/quit":
        delete_chat_for_user(username)
        for key in ["messages", "affection", "user_gender", "user_title", "ai_title", "ideal_type", "partner_image"]:
            session.pop(key, None)
        return jsonify({
            "reply": "우리 대화는 여기까지! 새 연애 상대를 다시 설정해줘 😊",
            "affection": 0,
            "reset": True
        })

    messages = session["messages"]
    messages.append({"role": "user", "content": user_msg})

    try:
        completion = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=messages,
        )
    except Exception as e:
        print("[오류] API 호출 중 문제 발생:", e)
        return jsonify({"error": "API 호출 중 오류가 발생했습니다."}), 500

    reply = completion.choices[0].message.content
    messages.append({"role": "assistant", "content": reply})
    session["messages"] = messages

    affection = session.get("affection", 0)
    affection = update_affection(user_msg, affection)
    session["affection"] = affection

    # DB에 채팅 상태 업데이트
    user_gender = session.get("user_gender", "")
    user_title = session.get("user_title", "")
    ai_title = session.get("ai_title", "")
    ideal_type = session.get("ideal_type", "")
    partner_image = session.get("partner_image")
    save_chat_for_user(
        username,
        messages,
        affection,
        user_gender,
        user_title,
        ai_title,
        ideal_type,
        partner_image,
    )

    return jsonify({
        "reply": reply,
        "affection": affection,
        "reset": False
    })


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
