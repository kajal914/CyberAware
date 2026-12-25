import sqlite3
import random
import os
from dotenv import load_dotenv
load_dotenv()
import json
import urllib.request
import urllib.parse
import urllib.error
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime
from functools import wraps
from datetime import datetime, timedelta
from pathlib import Path
import re


from flask import (
    Flask, render_template, request, redirect, flash, jsonify, g,
    session, url_for,
)
from werkzeug.security import generate_password_hash, check_password_hash

from media_content import PHOTO_SCENARIOS, PHOTO_BY_SLUG, get_video_lessons, get_video_by_slug

BASE_DIR = Path(__file__).parent
DB_PATH = BASE_DIR / "cyberaware.db"

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY")


# ---------------------------------------------------------------------------
# Cybercrime news feed (Google News RSS — no API key required)
# ---------------------------------------------------------------------------

NEWS_QUERY = "cybercrime OR cyberattack OR data breach OR phishing"
NEWS_FEED_URL = (
    "https://news.google.com/rss/search?"
    + urllib.parse.urlencode({"q": NEWS_QUERY, "hl": "en-IN", "gl": "IN", "ceid": "IN:en"})
)
NEWS_CACHE_TTL = timedelta(minutes=15)
_news_cache = {"fetched_at": None, "items": []}


def fetch_cybercrime_news(limit=6):
    """Fetch recent cybercrime-related headlines from Google News RSS.

    Cached in memory for NEWS_CACHE_TTL so the home page doesn't hit the
    feed on every single request. Fails soft: on any error, returns
    whatever was last cached (possibly empty) instead of raising.
    """
    now = datetime.utcnow()
    if (
        _news_cache["fetched_at"]
        and now - _news_cache["fetched_at"] < NEWS_CACHE_TTL
        and _news_cache["items"]
    ):
        return _news_cache["items"][:limit]

    try:
        req = urllib.request.Request(
            NEWS_FEED_URL, headers={"User-Agent": "CyberAware/1.0"}
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read()

        root = ET.fromstring(raw)
        items = []
        for item in root.findall("./channel/item")[:limit]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            source_el = item.find("source")
            source = source_el.text.strip() if source_el is not None and source_el.text else ""
            pub_date_raw = item.findtext("pubDate")
            try:
                pub_date = parsedate_to_datetime(pub_date_raw).strftime("%d %b %Y")
            except (TypeError, ValueError):
                pub_date = ""

            if title and link:
                items.append(
                    {"title": title, "link": link, "source": source, "date": pub_date}
                )

        if items:
            _news_cache["items"] = items
            _news_cache["fetched_at"] = now
        return items[:limit] if items else _news_cache["items"][:limit]

    except Exception:
        # Network unavailable, feed down, parse error, etc. — fail soft.
        return _news_cache["items"][:limit]


# ---------------------------------------------------------------------------
# AI Cyber Assistant
#
# If ANTHROPIC_API_KEY is set in the environment, questions are answered by
# Claude with a system prompt that keeps it scoped to cybersecurity/cyber
# safety topics. Without a key configured, it falls back to a rule-based
# responder built from this app's own cybercrime-type and prevention
# content, so the assistant still works out of the box for a demo.
# ---------------------------------------------------------------------------

ASSISTANT_SYSTEM_PROMPT = (
    "You are the CyberAware Assistant, a friendly in-app helper on a "
    "cybercrime awareness and prevention website. Only answer questions "
    "about cybersecurity, online safety, common scams/cybercrime types, "
    "and how to protect yourself or report an incident. Keep answers "
    "short (2-5 sentences) and practical, in plain language, no jargon "
    "unless you explain it. Never provide instructions that would help "
    "someone commit a cybercrime, write malware, or break into an "
    "account or system — politely decline those and explain you can only "
    "help with defence and awareness. If someone describes an ongoing "
    "incident or wants to file a report, tell them to use this site's "
    "Contact page and India's National Cyber Crime Reporting Portal at "
    "cybercrime.gov.in (or the 1930 helpline). If a question is unrelated "
    "to cybersecurity, briefly say that's outside what you can help with "
    "here and steer back to cyber safety topics."
)


def _assistant_reply_via_api(message, api_key):
    """Call the Anthropic Messages API. Raises on any failure so the
    caller can fall back to the rule-based responder."""
    payload = json.dumps(
        {
            "model": "claude-sonnet-4-6",
            "max_tokens": 400,
            "system": ASSISTANT_SYSTEM_PROMPT,
            "messages": [{"role": "user", "content": message}],
        }
    ).encode("utf-8")

    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
        },
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read())

    parts = [block["text"] for block in data.get("content", []) if block.get("type") == "text"]
    reply = "\n".join(parts).strip()
    if not reply:
        raise ValueError("empty reply from API")
    return reply


# Keyword -> canned response, built from this app's own content so the
# fallback stays accurate and consistent with the rest of the site.
_FALLBACK_TOPICS = [
    (
        ("phish", "fake email", "fake link", "suspicious link", "suspicious email"),
        "Phishing uses fake emails, texts, or sites impersonating a trusted "
        "sender to trick you into handing over credentials or money. Watch "
        "for urgent language, mismatched sender addresses, and links that "
        "don't match their text when you hover over them. See the "
        "\"Types\" page for more, and never enter a password or OTP after "
        "clicking a link you weren't expecting.",
    ),
    (
        ("ransomware", "encrypted my files", "locked my files"),
        "Ransomware locks your files and demands payment for the key to "
        "unlock them. It usually gets in through a malicious attachment, a "
        "compromised download, or an unpatched vulnerability. Keep regular "
        "offline backups and don't pay — report it instead via the Contact "
        "page or cybercrime.gov.in.",
    ),
    (
        ("identity theft", "someone opened an account", "stolen identity"),
        "Identity theft is when someone uses your personal data to "
        "impersonate you, open accounts, or make purchases. Warning signs "
        "include unfamiliar accounts on your credit report or password "
        "reset emails you didn't request. Freeze your credit if you "
        "suspect it, and report it through the Contact page.",
    ),
    (
        ("cyberbully", "harass", "being threatened online", "online harassment"),
        "Cyberbullying is repeated harassment, threats, or humiliation "
        "carried out online. Save evidence (screenshots, timestamps), "
        "block the account, report it on the platform, and use this "
        "site's Contact page or cybercrime.gov.in if it escalates to "
        "threats or extortion.",
    ),
    (
        ("online fraud", "scam", "scammed", "fake shop", "fake website"),
        "Online fraud covers fake shops, investment scams, and romance or "
        "job scams designed to get your money. Be wary of deals that seem "
        "too good, pressure to pay quickly, or requests to move off a "
        "platform's official channels. If you've lost money, report it "
        "immediately via Contact or cybercrime.gov.in / the 1930 helpline.",
    ),
    (
        ("data breach", "leaked", "breach"),
        "A data breach is when an organization's systems are compromised "
        "and personal data is exposed or stolen. If a service you use is "
        "breached, change that password everywhere you reused it and turn "
        "on two-factor authentication.",
    ),
    (
        ("password",),
        "Use a long, unique password for every account (a password "
        "manager makes this easy), and turn on two-factor authentication "
        "wherever it's offered — it stops most account takeovers even if "
        "your password leaks. You can try the password strength checker "
        "on this site's Prevention page.",
    ),
    (
        ("2fa", "two factor", "two-factor", "mfa"),
        "Two-factor authentication (2FA) adds a second check — like a "
        "code from an app — on top of your password. Turn it on for "
        "email, banking, and social accounts first, since those are the "
        "ones attackers target to reach everything else.",
    ),
    (
        ("malware", "virus", "trojan"),
        "Malware is software designed to damage, spy on, or take control "
        "of a device. Keep your OS and apps updated, avoid pirated "
        "software and unknown attachments, and run a reputable antivirus "
        "scan if something feels off.",
    ),
    (
        ("report", "file a complaint", "who do i contact", "police"),
        "To report a cybercrime in India, use this site's Contact page "
        "(it links straight to it) and file directly on the National "
        "Cyber Crime Reporting Portal at cybercrime.gov.in, or call the "
        "1930 helpline for urgent financial fraud.",
    ),
    (
        ("quiz",),
        "You can test what you've learned with the short scored quiz on "
        "the Quiz page — it gives you an explanation for each answer.",
    ),
    (
        ("hack", "hack into", "crack a password", "break into an account"),
        "I can only help with defending accounts and systems, not "
        "accessing ones that aren't yours — that's outside what I can "
        "help with here. If you've lost access to your own account, use "
        "that service's official account-recovery process.",
    ),
]

_FALLBACK_DEFAULT = (
    "I can help with cybersecurity basics — phishing, ransomware, identity "
    "theft, online fraud, data breaches, passwords, and how to report an "
    "incident. Try asking about one of those, or check the Types and "
    "Prevention pages for more detail."
)


def _assistant_reply_fallback(message):
    text = message.lower()
    for keywords, reply in _FALLBACK_TOPICS:
        if any(kw in text for kw in keywords):
            return reply
    return _FALLBACK_DEFAULT


def get_assistant_reply(message):
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if api_key:
        try:
            return _assistant_reply_via_api(message, api_key)
        except Exception:
            # API down/misconfigured/rate-limited — fail soft to the
            # rule-based responder rather than showing an error.
            pass
    return _assistant_reply_fallback(message)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()

    cur.executescript(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'user',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS contact_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quiz_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            question TEXT NOT NULL,
            option_a TEXT NOT NULL,
            option_b TEXT NOT NULL,
            option_c TEXT NOT NULL,
            option_d TEXT NOT NULL,
            correct_option TEXT NOT NULL,
            explanation TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS quiz_results (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            participant_name TEXT NOT NULL,
            score INTEGER NOT NULL,
            total INTEGER NOT NULL,
            taken_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users (id)
        );
        """
    )

    # Seed a default admin account if no admin exists yet.
    cur.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'")
    if cur.fetchone()[0] == 0 and os.getenv("ADMIN_PASSWORD"):
        cur.execute(
            """INSERT OR IGNORE INTO users
               (username, email, password, role, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (
                "admin",
                "admin@cyberaware.local",
                generate_password_hash(
                    os.getenv("ADMIN_PASSWORD"), method="pbkdf2:sha256", salt_length=16
                ),
                "admin",
                datetime.utcnow().isoformat(),
            ),
        )

    cur.execute("SELECT COUNT(*) FROM quiz_questions")
    if cur.fetchone()[0] == 0:
        seed_questions = [
            (
                "You get an email from your bank asking you to \"verify\" your "
                "account by clicking a link and entering your password. What "
                "should you do?",
                "Click the link immediately, better safe than sorry",
                "Reply with your password so they can confirm it",
                "Go directly to the bank's official site or app instead of the link",
                "Forward it to five friends to warn them",
                "C",
                "Legitimate banks never ask you to confirm your password via an "
                "emailed link. Always navigate to the official site or app "
                "directly instead of clicking embedded links.",
            ),
            (
                "Which of these is the strongest password?",
                "password123",
                "MyDog2020",
                "Tr@il-Kettle-47!Fern",
                "qwerty",
                "C",
                "Long, random passphrases with a mix of characters and no "
                "personal or dictionary words are far harder to crack than "
                "short, predictable ones.",
            ),
            (
                "Ransomware is best described as malware that:",
                "Displays unwanted pop-up ads",
                "Encrypts your files and demands payment to restore access",
                "Slows down your internet connection",
                "Automatically updates your software",
                "B",
                "Ransomware locks or encrypts a victim's files and demands "
                "payment, often in cryptocurrency, for the decryption key.",
            ),
            (
                "What is the safest way to handle public Wi-Fi at a cafe?",
                "Use it for online banking, it's usually fine",
                "Avoid sensitive logins, or use a trusted VPN",
                "Turn off your antivirus so the connection is faster",
                "Share the password with everyone nearby",
                "B",
                "Public networks are easy to intercept. Avoid sensitive "
                "transactions on them, or use a reputable VPN to encrypt your "
                "traffic.",
            ),
            (
                "Two-factor authentication (2FA) mainly helps by:",
                "Making your password longer automatically",
                "Requiring a second proof of identity beyond your password",
                "Speeding up website loading times",
                "Blocking all incoming email",
                "B",
                "2FA adds a second verification step (like a code on your "
                "phone), so a stolen password alone usually isn't enough to "
                "break into your account.",
            ),
            (
                "You receive a message saying you won a prize you never "
                "entered for and must pay a small fee to claim it. This is "
                "most likely:",
                "A legitimate promotion",
                "An advance-fee / lottery scam",
                "A software update notice",
                "A shipping confirmation",
                "B",
                "Unsolicited \"you won\" messages that ask for an upfront fee "
                "are a classic advance-fee scam designed to take your money "
                "and often your personal details too.",
            ),
            (
                "Identity theft most commonly begins with:",
                "Attackers physically breaking into your home",
                "Stolen or leaked personal data, like from a phishing email "
                "or breach",
                "Random chance",
                "Your internet provider selling your search history",
                "B",
                "Most identity theft starts with personal data obtained "
                "through phishing, data breaches, or oversharing on social "
                "media, then pieced together to impersonate you.",
            ),
            (
                "If you're being harassed or bullied online, a good first "
                "step is to:",
                "Respond angrily to shut them down",
                "Document the messages, block the sender, and report to the "
                "platform",
                "Delete your account and never go online again",
                "Ignore it, it will resolve itself",
                "B",
                "Keeping evidence (screenshots, timestamps) before blocking "
                "and reporting helps platforms and, if needed, authorities "
                "take action.",
            ),
        ]
        cur.executemany(
            """INSERT INTO quiz_questions
               (question, option_a, option_b, option_c, option_d,
                correct_option, explanation)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            seed_questions,
        )

    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# Static content (kept in Python for simplicity; move to DB/CMS later)
# ---------------------------------------------------------------------------

CYBERCRIME_TYPES = [
    {
        "slug": "phishing",
        "name": "Phishing",
        "summary": "Fake emails, texts, or sites that trick you into handing "
        "over credentials or money.",
        "detail": "Attackers impersonate a trusted sender — a bank, a "
        "colleague, a delivery service — to get you to click a malicious "
        "link, download an attachment, or enter login details on a fake "
        "page. Spear phishing targets a specific person using details "
        "gathered about them in advance.",
        "signs": [
            "Urgent or threatening language (\"act now or your account is "
            "suspended\")",
            "Sender address that looks almost right but isn't",
            "Links that don't match the text when you hover over them",
            "Requests for passwords, OTPs, or payment details",
        ],
    },
    {
        "slug": "ransomware",
        "name": "Ransomware",
        "summary": "Malware that locks your files and demands payment for "
        "the key to unlock them.",
        "detail": "Ransomware typically enters through a malicious "
        "attachment, a compromised download, or an unpatched "
        "vulnerability. Once active, it encrypts files on the device "
        "(and sometimes connected drives or networks) and displays a "
        "ransom note demanding cryptocurrency payment.",
        "signs": [
            "Files suddenly renamed with strange extensions",
            "A ransom note appearing as your desktop background or a text "
            "file",
            "Sudden inability to open documents you use regularly",
            "Unusual, heavy disk activity right before files stop opening",
        ],
    },
    {
        "slug": "identity-theft",
        "name": "Identity Theft",
        "summary": "Someone uses your personal data to impersonate you, "
        "open accounts, or make purchases.",
        "detail": "Stolen data — from breaches, phishing, or oversharing "
        "online — is used to open credit lines, file fraudulent tax "
        "returns, or take over existing accounts. Victims often only "
        "find out once bills or notices for accounts they never opened "
        "arrive.",
        "signs": [
            "Unfamiliar accounts or charges on your credit report",
            "Bills or collection notices for things you didn't buy",
            "Login alerts or password reset emails you didn't request",
            "Sudden drop in credit score with no clear cause",
        ],
    },
    {
        "slug": "cyberbullying",
        "name": "Cyberbullying",
        "summary": "Repeated harassment, threats, or humiliation carried "
        "out through digital platforms.",
        "detail": "This includes harassing messages, spreading rumors or "
        "doctored images, exclusion from group chats used to isolate "
        "someone, and impersonation accounts created to embarrass the "
        "target. It's especially common on social media and messaging "
        "apps.",
        "signs": [
            "Repeated unwanted or threatening messages from the same "
            "person or group",
            "Fake profiles impersonating you or someone you know",
            "Screenshots or content shared without consent to humiliate",
            "Sudden withdrawal from social platforms by someone being "
            "targeted",
        ],
    },
    {
        "slug": "online-fraud",
        "name": "Online Fraud",
        "summary": "Deceptive schemes designed to trick you out of money, "
        "from fake shops to investment scams.",
        "detail": "Covers fake e-commerce sites that take payment and never "
        "ship, romance scams that build trust before asking for money, "
        "and investment or crypto schemes promising unrealistic "
        "returns. Fraudsters rely on urgency and emotional pressure to "
        "bypass your usual caution.",
        "signs": [
            "Deals or returns that sound too good to be true",
            "Pressure to pay via gift cards, wire transfer, or crypto only",
            "A new online contact who quickly asks for money",
            "Sellers who avoid buyer-protected payment methods",
        ],
    },
    {
        "slug": "data-breaches",
        "name": "Data Breaches",
        "summary": "Unauthorized access to a company's systems exposes "
        "customer data at scale.",
        "detail": "Breaches happen when attackers exploit vulnerabilities "
        "in an organization's systems to steal stored data — often "
        "emails, passwords, and payment details for thousands or "
        "millions of users at once. That stolen data frequently fuels "
        "later phishing and identity theft.",
        "signs": [
            "A company notifying you your data was involved in an incident",
            "Login attempts on unrelated accounts using a password you "
            "reused",
            "Your email showing up in breach-check tools",
            "Unexpected spam or targeted phishing after a service you use "
            "is breached",
        ],
    },
]


# ---------------------------------------------------------------------------
# Auth helpers
# ---------------------------------------------------------------------------

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to view that page.")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get("user_id"):
            flash("Please log in to view that page.")
            return redirect(url_for("login"))
        if session.get("role") != "admin":
            flash("That page is for admins only.")
            return redirect(url_for("home"))
        return view(*args, **kwargs)
    return wrapped


@app.context_processor
def inject_user():
    return {"current_user": {
        "id": session.get("user_id"),
        "username": session.get("username"),
        "role": session.get("role"),
    } if session.get("user_id") else None}


# ---------------------------------------------------------------------------
# Auth routes
# ---------------------------------------------------------------------------

@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "GET":
        return render_template("register.html", active="register")

    username = request.form.get("username", "").strip()
    email = request.form.get("email", "").strip().lower()
    password = request.form.get("password", "")

    if not username or not email or not password:
        flash("All fields are required.")
        return redirect(url_for("register"))

    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{2,19}", username):
        flash("Username must be 3-20 characters, start with a letter, and contain only letters, numbers, and underscores.")
        return redirect(url_for("register"))

    if len(password) < 8:
        flash("Password must be at least 8 characters.")
        return redirect(url_for("register"))

    password_hash = generate_password_hash(
        password, method="pbkdf2:sha256", salt_length=16
    )

    db = get_db()
    try:
        db.execute(
            """INSERT INTO users (username, email, password, role, created_at)
               VALUES (?, ?, ?, ?, ?)""",
            (username, email, password_hash, "user", datetime.utcnow().isoformat()),
        )
        db.commit()
    except sqlite3.IntegrityError:
        flash("Username or email already exists.")
        return redirect(url_for("register"))

    flash("Account created successfully! Please log in.")
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        return render_template("login.html", active="login")

    identifier = request.form.get("identifier", "").strip().lower()
    password = request.form.get("password", "")

    if not identifier or not password:
        flash("Enter your username/email and password.")
        return redirect(url_for("login"))

    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE lower(username) = ? OR lower(email) = ?",
        (identifier, identifier),
    ).fetchone()

    if user is None or not check_password_hash(user["password"], password):
        flash("Incorrect username/email or password.")
        return redirect(url_for("login"))

    session.clear()
    session["user_id"] = user["id"]
    session["username"] = user["username"]
    session["role"] = user["role"]

    flash(f"Welcome back, {user['username']}.")
    if user["role"] == "admin":
        return redirect(url_for("admin_dashboard"))
    return redirect(url_for("dashboard"))


@app.route("/logout")
def logout():
    session.clear()
    flash("You've been logged out.")
    return redirect(url_for("home"))


@app.route("/dashboard")
@login_required
def dashboard():
    db = get_db()
    user = db.execute(
        "SELECT * FROM users WHERE id = ?", (session["user_id"],)
    ).fetchone()

    attempts = db.execute(
        """SELECT score, total, taken_at FROM quiz_results
           WHERE user_id = ? ORDER BY taken_at DESC LIMIT 10""",
        (session["user_id"],),
    ).fetchall()

    attempt_list = [dict(a) for a in attempts]
    for a in attempt_list:
        a["percentage"] = round((a["score"] / a["total"]) * 100) if a["total"] else 0

    best_pct = max((a["percentage"] for a in attempt_list), default=None)
    avg_pct = (
        round(sum(a["percentage"] for a in attempt_list) / len(attempt_list))
        if attempt_list else None
    )

    return render_template(
        "dashboard.html",
        active="dashboard",
        user=user,
        attempts=attempt_list,
        attempt_count=len(attempt_list),
        best_pct=best_pct,
        avg_pct=avg_pct,
    )


# ---------------------------------------------------------------------------
# Admin routes
# ---------------------------------------------------------------------------

@app.route("/admin")
@admin_required
def admin_dashboard():
    db = get_db()
    counts = {
        "users": db.execute("SELECT COUNT(*) c FROM users").fetchone()["c"],
        "messages": db.execute("SELECT COUNT(*) c FROM contact_messages").fetchone()["c"],
        "questions": db.execute("SELECT COUNT(*) c FROM quiz_questions").fetchone()["c"],
        "attempts": db.execute("SELECT COUNT(*) c FROM quiz_results").fetchone()["c"],
    }
    avg_row = db.execute(
        "SELECT AVG( (score * 100.0) / total ) a FROM quiz_results WHERE total > 0"
    ).fetchone()
    counts["avg_score"] = round(avg_row["a"]) if avg_row["a"] is not None else None

    recent_messages = db.execute(
        "SELECT * FROM contact_messages ORDER BY created_at DESC LIMIT 5"
    ).fetchall()
    recent_results = db.execute(
        "SELECT * FROM quiz_results ORDER BY taken_at DESC LIMIT 5"
    ).fetchall()

    return render_template(
        "admin/dashboard.html",
        active="admin",
        counts=counts,
        recent_messages=recent_messages,
        recent_results=recent_results,
    )


@app.route("/admin/messages")
@admin_required
def admin_messages():
    db = get_db()
    messages = db.execute(
        "SELECT * FROM contact_messages ORDER BY created_at DESC"
    ).fetchall()
    return render_template(
        "admin/messages.html", active="admin", messages=messages
    )


@app.route("/admin/messages/<int:message_id>/delete", methods=["POST"])
@admin_required
def admin_delete_message(message_id):
    db = get_db()
    db.execute("DELETE FROM contact_messages WHERE id = ?", (message_id,))
    db.commit()
    flash("Message deleted.")
    return redirect(url_for("admin_messages"))


@app.route("/admin/questions")
@admin_required
def admin_questions():
    db = get_db()
    questions = db.execute(
        "SELECT * FROM quiz_questions ORDER BY id DESC"
    ).fetchall()
    return render_template(
        "admin/questions.html", active="admin", questions=questions
    )


def _question_form_to_dict(form):
    return {
        "question": form.get("question", "").strip(),
        "option_a": form.get("option_a", "").strip(),
        "option_b": form.get("option_b", "").strip(),
        "option_c": form.get("option_c", "").strip(),
        "option_d": form.get("option_d", "").strip(),
        "correct_option": form.get("correct_option", "").strip().upper(),
        "explanation": form.get("explanation", "").strip(),
    }


@app.route("/admin/questions/new", methods=["GET", "POST"])
@admin_required
def admin_new_question():
    if request.method == "GET":
        return render_template(
            "admin/question_form.html", active="admin", question=None
        )

    data = _question_form_to_dict(request.form)
    if not all(data.values()) or data["correct_option"] not in ("A", "B", "C", "D"):
        flash("All fields are required, and the correct answer must be A, B, C, or D.")
        return redirect(url_for("admin_new_question"))

    db = get_db()
    db.execute(
        """INSERT INTO quiz_questions
           (question, option_a, option_b, option_c, option_d,
            correct_option, explanation)
           VALUES (?, ?, ?, ?, ?, ?, ?)""",
        (
            data["question"], data["option_a"], data["option_b"],
            data["option_c"], data["option_d"], data["correct_option"],
            data["explanation"],
        ),
    )
    db.commit()
    flash("Question added.")
    return redirect(url_for("admin_questions"))


@app.route("/admin/questions/<int:question_id>/edit", methods=["GET", "POST"])
@admin_required
def admin_edit_question(question_id):
    db = get_db()
    question = db.execute(
        "SELECT * FROM quiz_questions WHERE id = ?", (question_id,)
    ).fetchone()
    if question is None:
        flash("Question not found.")
        return redirect(url_for("admin_questions"))

    if request.method == "GET":
        return render_template(
            "admin/question_form.html", active="admin", question=question
        )

    data = _question_form_to_dict(request.form)
    if not all(data.values()) or data["correct_option"] not in ("A", "B", "C", "D"):
        flash("All fields are required, and the correct answer must be A, B, C, or D.")
        return redirect(url_for("admin_edit_question", question_id=question_id))

    db.execute(
        """UPDATE quiz_questions SET
           question = ?, option_a = ?, option_b = ?, option_c = ?,
           option_d = ?, correct_option = ?, explanation = ?
           WHERE id = ?""",
        (
            data["question"], data["option_a"], data["option_b"],
            data["option_c"], data["option_d"], data["correct_option"],
            data["explanation"], question_id,
        ),
    )
    db.commit()
    flash("Question updated.")
    return redirect(url_for("admin_questions"))


@app.route("/admin/questions/<int:question_id>/delete", methods=["POST"])
@admin_required
def admin_delete_question(question_id):
    db = get_db()
    db.execute("DELETE FROM quiz_questions WHERE id = ?", (question_id,))
    db.commit()
    flash("Question deleted.")
    return redirect(url_for("admin_questions"))


@app.route("/admin/users")
@admin_required
def admin_users():
    db = get_db()
    users = db.execute(
        """SELECT u.*,
                  (SELECT COUNT(*) FROM quiz_results r WHERE r.user_id = u.id) AS attempt_count
           FROM users u ORDER BY u.created_at DESC"""
    ).fetchall()
    return render_template("admin/users.html", active="admin", users=users)


@app.route("/admin/users/<int:user_id>/toggle-role", methods=["POST"])
@admin_required
def admin_toggle_role(user_id):
    if user_id == session.get("user_id"):
        flash("You can't change your own role.")
        return redirect(url_for("admin_users"))

    db = get_db()
    user = db.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if user is None:
        flash("User not found.")
        return redirect(url_for("admin_users"))

    new_role = "user" if user["role"] == "admin" else "admin"
    db.execute("UPDATE users SET role = ? WHERE id = ?", (new_role, user_id))
    db.commit()
    flash(f"{user['username']} is now {'an admin' if new_role == 'admin' else 'a regular user'}.")
    return redirect(url_for("admin_users"))


@app.route("/admin/users/<int:user_id>/delete", methods=["POST"])
@admin_required
def admin_delete_user(user_id):
    if user_id == session.get("user_id"):
        flash("You can't delete your own account while logged in.")
        return redirect(url_for("admin_users"))

    db = get_db()
    db.execute("DELETE FROM quiz_results WHERE user_id = ?", (user_id,))
    db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    flash("User deleted.")
    return redirect(url_for("admin_users"))


@app.route("/admin/results")
@admin_required
def admin_results():
    db = get_db()
    results = db.execute(
        "SELECT * FROM quiz_results ORDER BY taken_at DESC LIMIT 200"
    ).fetchall()
    return render_template("admin/results.html", active="admin", results=results)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.route("/")
def home():
    stats = [
        {"value": "1 in 3", "label": "People who have experienced a phishing attempt"},
        {"value": "82%", "label": "Breaches that involve a human element"},
        {"value": "<2 min", "label": "Typical time before a leaked password is tried"},
        {"value": "43%", "label": "Attacks aimed at small organizations"},
    ]
    return render_template("home.html", stats=stats, active="home")


@app.route("/news")
def news():
    articles = fetch_cybercrime_news(limit=12)
    return render_template("news.html", news=articles, active="news")


@app.route("/about")
def about():
    return render_template("about.html", active="about")


@app.route("/types")
def types():
    query = request.args.get("q", "").strip().lower()
    if query:
        filtered = [
            c for c in CYBERCRIME_TYPES
            if query in c["name"].lower() or query in c["summary"].lower()
        ]
    else:
        filtered = CYBERCRIME_TYPES
    return render_template(
        "types.html", crimes=filtered, query=query, active="types"
    )


@app.route("/prevention")
def prevention():
    return render_template("prevention.html", active="prevention")


# ---------------------------------------------------------------------------
# Interactive: photo scenarios + video lessons
# ---------------------------------------------------------------------------

def _progress_key(kind):
    return f"interactive_{kind}_done"


@app.route("/interactive")
def interactive_hub():
    photo_done = set(session.get(_progress_key("photo"), []))
    video_done = set(session.get(_progress_key("video"), []))
    return render_template(
        "interactive_hub.html",
        photos=PHOTO_SCENARIOS,
        videos=get_video_lessons(),
        photo_done=photo_done,
        video_done=video_done,
        active="interactive",
    )


@app.route("/interactive/photo/<slug>")
def interactive_photo(slug):
    scenario = PHOTO_BY_SLUG.get(slug)
    if not scenario:
        flash("That scenario doesn't exist.")
        return redirect(url_for("interactive_hub"))

    all_slugs = [s["slug"] for s in PHOTO_SCENARIOS]
    i = all_slugs.index(slug)
    prev_slug = all_slugs[i - 1] if i > 0 else None
    next_slug = all_slugs[i + 1] if i < len(all_slugs) - 1 else None
    done = set(session.get(_progress_key("photo"), []))

    return render_template(
        "photo_scenario.html",
        scenario=scenario,
        prev_slug=prev_slug,
        next_slug=next_slug,
        completed=slug in done,
        debug=request.args.get("debug") == "1",
        active="interactive",
    )


@app.route("/interactive/photo/<slug>/complete", methods=["POST"])
def interactive_photo_complete(slug):
    if slug not in PHOTO_BY_SLUG:
        return jsonify({"ok": False}), 404
    key = _progress_key("photo")
    done = session.get(key, [])
    if slug not in done:
        done.append(slug)
        session[key] = done
    return jsonify({"ok": True})


@app.route("/interactive/video")
def interactive_video_list():
    return redirect(url_for("interactive_hub"))


@app.route("/interactive/video/<slug>")
def interactive_video(slug):
    lesson = get_video_by_slug(slug)
    if not lesson:
        flash("That lesson doesn't exist.")
        return redirect(url_for("interactive_hub"))

    all_slugs = [l["slug"] for l in get_video_lessons()]
    i = all_slugs.index(slug)
    prev_slug = all_slugs[i - 1] if i > 0 else None
    next_slug = all_slugs[i + 1] if i < len(all_slugs) - 1 else None
    done = set(session.get(_progress_key("video"), []))

    return render_template(
        "video_lesson.html",
        lesson=lesson,
        prev_slug=prev_slug,
        next_slug=next_slug,
        completed=slug in done,
        active="interactive",
    )


@app.route("/interactive/video/<slug>/complete", methods=["POST"])
def interactive_video_complete(slug):
    if not get_video_by_slug(slug):
        return jsonify({"ok": False}), 404
    key = _progress_key("video")
    done = session.get(key, [])
    if slug not in done:
        done.append(slug)
        session[key] = done
    return jsonify({"ok": True})


@app.route("/quiz")
def quiz():
    db = get_db()
    rows = db.execute(
        "SELECT id, question, option_a, option_b, option_c, option_d "
        "FROM quiz_questions ORDER BY RANDOM() LIMIT 5"
    ).fetchall()
    questions = [dict(row) for row in rows]
    return render_template("quiz.html", questions=questions, active="quiz")


@app.route("/quiz/submit", methods=["POST"])
def quiz_submit():
    data = request.get_json(force=True)
    answers = data.get("answers", {})  # {question_id: "A"/"B"/"C"/"D"}

    if session.get("user_id"):
        name = session.get("username", "Anonymous")
    else:
        name = (data.get("name") or "Anonymous").strip()[:80]

    if not answers:
        return jsonify({"error": "No answers submitted"}), 400

    db = get_db()
    ids = list(answers.keys())
    placeholders = ",".join("?" for _ in ids)
    rows = db.execute(
        f"SELECT id, correct_option, explanation FROM quiz_questions "
        f"WHERE id IN ({placeholders})",
        ids,
    ).fetchall()

    correct_map = {str(r["id"]): r["correct_option"] for r in rows}
    explain_map = {str(r["id"]): r["explanation"] for r in rows}

    score = 0
    breakdown = []
    for qid, submitted in answers.items():
        is_correct = correct_map.get(str(qid)) == submitted
        if is_correct:
            score += 1
        breakdown.append(
            {
                "question_id": qid,
                "submitted": submitted,
                "correct": correct_map.get(str(qid)),
                "is_correct": is_correct,
                "explanation": explain_map.get(str(qid), ""),
            }
        )

    total = len(answers)
    db.execute(
        "INSERT INTO quiz_results (user_id, participant_name, score, total, taken_at) "
        "VALUES (?, ?, ?, ?, ?)",
        (session.get("user_id"), name, score, total, datetime.utcnow().isoformat()),
    )
    db.commit()

    if total == 0:
        percentage = 0
    else:
        percentage = round((score / total) * 100)

    if percentage >= 80:
        tier = "Cyber Sharp"
    elif percentage >= 50:
        tier = "Getting There"
    else:
        tier = "Needs Practice"

    return jsonify(
        {
            "score": score,
            "total": total,
            "percentage": percentage,
            "tier": tier,
            "name": name,
            "breakdown": breakdown,
        }
    )


@app.route("/resources")
def resources():
    faqs = [
        {
            "q": "I clicked a phishing link. What do I do first?",
            "a": "Disconnect from the internet, change the password for the "
            "affected account (from a different, clean device if "
            "possible), enable 2FA, and monitor the account for unusual "
            "activity.",
        },
        {
            "q": "How often should I change my passwords?",
            "a": "Rather than changing on a fixed schedule, use a unique, "
            "strong password per account and change it immediately if a "
            "service you use reports a breach.",
        },
        {
            "q": "Is antivirus software still necessary?",
            "a": "Yes. It won't stop every threat, but it catches a large "
            "share of common malware and adds a useful layer of "
            "defense alongside safe habits.",
        },
        {
            "q": "How do I report cybercrime?",
            "a": "Use the emergency contacts listed below for your region, "
            "or your country's official cybercrime reporting portal. "
            "Keep evidence such as screenshots and message headers.",
        },
    ]
    emergency_contacts = [
        {"region": "India", "org": "National Cyber Crime Reporting Portal", "contact": "cybercrime.gov.in / 1930"},
        {"region": "United States", "org": "FBI Internet Crime Complaint Center (IC3)", "contact": "ic3.gov"},
        {"region": "United Kingdom", "org": "Action Fraud", "contact": "actionfraud.police.uk / 0300 123 2040"},
        {"region": "European Union", "org": "Europol Cybercrime Centre", "contact": "europol.europa.eu"},
    ]
    return render_template(
        "resources.html",
        faqs=faqs,
        emergency_contacts=emergency_contacts,
        active="resources",
    )


@app.route("/contact", methods=["GET", "POST"])
def contact():
    if request.method == "POST":
        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip()
        message = request.form.get("message", "").strip()

        if not name or not email or not message:
            flash("All fields are required.")
            return redirect("/contact")

        db = get_db()
        db.execute(
            "INSERT INTO contact_messages (name, email, message, created_at) "
            "VALUES (?, ?, ?, ?)",
            (name, email, message, datetime.utcnow().isoformat()),
        )
        db.commit()
        flash("Thanks — your message has been received.")
        return redirect(url_for("contact", reported=1))

    reported = request.args.get("reported") == "1"
    return render_template("contact.html", active="contact", reported=reported)


@app.route("/api/assistant", methods=["POST"])
def api_assistant():
    data = request.get_json(force=True, silent=True) or {}
    message = (data.get("message") or "").strip()[:1000]

    if not message:
        return jsonify({"error": "Message is required."}), 400

    reply = get_assistant_reply(message)
    return jsonify({"reply": reply})


@app.route("/tools/password-check")
def password_check_page():
    return render_template("password_check.html", active="resources")


if __name__ == "__main__":
    init_db()
    app.run(debug=True)