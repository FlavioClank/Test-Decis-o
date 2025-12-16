import os
import sqlite3
from datetime import datetime
from functools import wraps

from flask import Flask, g, redirect, render_template, request, session, url_for, flash
from werkzeug.security import generate_password_hash, check_password_hash

APP_NAME = "Decisão Clara"
DB_PATH = os.path.join(os.path.dirname(__file__), "app.db")

# Credenciais pedidas (para teste)
ADMIN_EMAIL = "admin@gmail.com"
ADMIN_PASSWORD = "admin"  # apenas para ambiente local de teste

app = Flask(__name__)
app.secret_key = "dev-secret-key-change-later"  # troque depois


# -----------------------------
# DB helpers
# -----------------------------
def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    db = sqlite3.connect(DB_PATH)
    db.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            email TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
    """)

    # Tabela decisions (versão nova)
    db.execute("""
        CREATE TABLE IF NOT EXISTS decisions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            title TEXT NOT NULL,

            deadline TEXT NOT NULL,      -- today | 3d | 7d | 30d | none
            avoid TEXT NOT NULL,         -- money | time | regret | conflict | stress
            reversible TEXT NOT NULL,    -- easy | cost | no
            info TEXT NOT NULL,          -- yes | some | no
            depends TEXT NOT NULL,       -- no | yes

            recommendation TEXT NOT NULL,
            reason TEXT NOT NULL,
            next_step TEXT NOT NULL,
            confidence TEXT NOT NULL,
            plan TEXT NOT NULL,

            created_at TEXT NOT NULL,
            FOREIGN KEY(user_id) REFERENCES users(id)
        )
    """)
    db.commit()

    # Seed admin user
    cur = db.execute("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,))
    row = cur.fetchone()
    if row is None:
        db.execute(
            "INSERT INTO users (email, password_hash, created_at) VALUES (?, ?, ?)",
            (ADMIN_EMAIL, generate_password_hash(ADMIN_PASSWORD), datetime.utcnow().isoformat())
        )
        db.commit()

    db.close()


# -----------------------------
# Auth
# -----------------------------
def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        password = request.form.get("password") or ""

        db = get_db()
        user = db.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()

        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["email"] = user["email"]
            return redirect(url_for("index"))

        flash("Login inválido. Confira email e senha.", "error")
        return redirect(url_for("login"))

    return render_template("login.html", app_name=APP_NAME)


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# -----------------------------
# Decision rules (melhoradas)
# -----------------------------
def compute_decision(title: str, deadline: str, avoid: str, reversible: str, info: str, depends: str):
    """
    deadline: today | 3d | 7d | 30d | none
    avoid: money | time | regret | conflict | stress
    reversible: easy | cost | no
    info: yes | some | no
    depends: no | yes
    """

    # Confiança base
    confidence = "Média"
    if info == "yes" and depends == "no":
        confidence = "Alta"
    elif info == "no" and reversible == "no":
        confidence = "Baixa"

    # Base
    recommendation = "Colete mais informações antes de decidir"
    reason = "Você ainda não tem clareza suficiente para decidir com segurança."
    steps = [
        "Defina o critério #1 (o que mais importa aqui).",
        "Liste 3 opções e elimine 1.",
        "Dê um passo pequeno hoje (reversível)."
    ]

    # Regra: depende de outra pessoa
    if depends == "yes":
        recommendation = "Espere (com limite claro) e destrave a dependência"
        reason = "Você depende de outra pessoa; sem limite você fica preso na ansiedade."
        steps = [
            "Envie uma mensagem objetiva com prazo (ex.: até amanhã 18h).",
            "Prepare sua decisão alternativa caso não respondam.",
            "Se o prazo estourar, execute o plano B."
        ]

    # Regra: irreversível + pouca info
    if depends == "no" and reversible == "no" and info != "yes":
        recommendation = "Não decida ainda — reduza risco primeiro"
        reason = "Decisão difícil de voltar atrás com pouca informação tende a gerar arrependimento."
        steps = [
            "Liste o que falta saber (máx. 3 itens).",
            "Busque 1 evidência forte hoje (dados, preço, opinião técnica).",
            "Defina uma data limite pra decidir com base nisso."
        ]

    # Regra: reversível fácil + info ok + não depende
    if depends == "no" and reversible == "easy" and info in ("some", "yes"):
        recommendation = "Aja agora (passo pequeno e reversível)"
        reason = "Como dá pra desfazer facilmente, o melhor é testar na prática e aprender rápido."
        steps = [
            "Faça a menor ação possível hoje (15–30 min).",
            "Defina um prazo curto para avaliar (ex.: 48h / 7 dias).",
            "Se não funcionar, reverta sem culpa."
        ]

    # Ajustes por objetivo (“evitar”)
    if avoid == "money":
        steps.insert(0, "Simule o pior caso financeiro (se perder X, você ainda fica bem?).")
    elif avoid == "time":
        steps.insert(0, "Defina um teto de tempo: 'vou gastar no máximo 30 min nisso hoje'.")
    elif avoid == "regret":
        steps.insert(0, "Escreva: 'Daqui 6 meses, o que eu queria ter feito?'")
    elif avoid == "conflict":
        steps.insert(0, "Planeje 2 frases calmas pra comunicar sua decisão sem atacar ninguém.")
    elif avoid == "stress":
        steps.insert(0, "Evite decidir cansado. Se possível, durma uma noite antes da decisão final.")

    # Prazo curto => urgência
    if deadline in ("today", "3d") and depends == "no" and info in ("some", "yes") and reversible != "no":
        recommendation = "Decida rápido com segurança mínima"
        reason = "O prazo é curto; seu foco é reduzir dúvida o suficiente e agir."
        steps = [
            "Escolha 1 critério principal (dinheiro/tempo/paz).",
            "Elimine a opção mais fraca.",
            "Aja hoje com um passo pequeno."
        ] + steps[:1]

    next_step = steps[0]
    plan = "\n".join([f"{i+1}. {s}" for i, s in enumerate(steps[:3])])

    return recommendation, reason, next_step, confidence, plan


# -----------------------------
# Pages
# -----------------------------
@app.route("/")
@login_required
def index():
    return render_template("index.html", app_name=APP_NAME, email=session.get("email"))


@app.route("/decisao/nova", methods=["GET", "POST"])
@login_required
def decision_new():
    if request.method == "POST":
        title = (request.form.get("title") or "").strip()

        deadline = request.form.get("deadline") or "7d"
        avoid = request.form.get("avoid") or "time"
        reversible = request.form.get("reversible") or "easy"
        info = request.form.get("info") or "some"
        depends = request.form.get("depends") or "no"

        if not title:
            flash("Escreva qual decisão você precisa tomar.", "error")
            return redirect(url_for("decision_new"))

        recommendation, reason, next_step, confidence, plan = compute_decision(
            title=title,
            deadline=deadline,
            avoid=avoid,
            reversible=reversible,
            info=info,
            depends=depends,
        )

        db = get_db()
        db.execute("""
            INSERT INTO decisions
            (user_id, title, deadline, avoid, reversible, info, depends,
             recommendation, reason, next_step, confidence, plan, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            session["user_id"], title, deadline, avoid, reversible, info, depends,
            recommendation, reason, next_step, confidence, plan, datetime.utcnow().isoformat()
        ))
        db.commit()

        decision_id = db.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
        return redirect(url_for("decision_result", decision_id=decision_id))

    return render_template("decision_new.html", app_name=APP_NAME)


@app.route("/decisao/<int:decision_id>")
@login_required
def decision_result(decision_id: int):
    db = get_db()
    d = db.execute("""
        SELECT * FROM decisions
        WHERE id = ? AND user_id = ?
    """, (decision_id, session["user_id"])).fetchone()

    if not d:
        flash("Decisão não encontrada.", "error")
        return redirect(url_for("history"))

    return render_template("decision_result.html", app_name=APP_NAME, d=d)


@app.route("/historico")
@login_required
def history():
    db = get_db()
    rows = db.execute("""
        SELECT id, title, recommendation, confidence, created_at
        FROM decisions
        WHERE user_id = ?
        ORDER BY id DESC
        LIMIT 200
    """, (session["user_id"],)).fetchall()

    return render_template("history.html", app_name=APP_NAME, rows=rows)


if __name__ == "__main__":
    init_db()
    app.run(debug=True)
