import hashlib
import hmac
import json
import os
import sqlite3
import time
from contextlib import contextmanager
from urllib.parse import parse_qsl

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse

APP_TITLE = "World of Nations"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "world_of_nations.db")
AUTH_MAX_AGE_SECONDS = 60 * 60 * 24

WORLDS = [
    {"id": "world-1", "name": "جهان اول", "description": "جهانی برای شروع رقابت"},
    {"id": "world-2", "name": "جهان دوم", "description": "یک دنیای مستقل"},
    {"id": "world-3", "name": "جهان سوم", "description": "یک دنیای مستقل دیگر"},
]
COUNTRIES = [
    ("IR", "ایران"), ("TR", "ترکیه"), ("SA", "عربستان"), ("IQ", "عراق"),
    ("AF", "افغانستان"), ("PK", "پاکستان"), ("IN", "هند"), ("CN", "چین"),
    ("JP", "ژاپن"), ("KR", "کره جنوبی"), ("RU", "روسیه"), ("UA", "اوکراین"),
    ("DE", "آلمان"), ("FR", "فرانسه"), ("GB", "بریتانیا"), ("IT", "ایتالیا"),
    ("ES", "اسپانیا"), ("NL", "هلند"), ("SE", "سوئد"), ("NO", "نروژ"),
    ("US", "ایالات متحده"), ("CA", "کانادا"), ("MX", "مکزیک"), ("BR", "برزیل"),
    ("AR", "آرژانتین"), ("EG", "مصر"), ("ZA", "آفریقای جنوبی"), ("NG", "نیجریه"),
    ("AU", "استرالیا"), ("ID", "اندونزی"),
]

app = FastAPI(title=APP_TITLE, version="0.2.0")


@contextmanager
def db_connection():
    connection = sqlite3.connect(DATABASE_PATH, timeout=20)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
    finally:
        connection.close()


def init_db():
    with db_connection() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS claims (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                world_id TEXT NOT NULL,
                country_code TEXT NOT NULL,
                country_name TEXT NOT NULL,
                telegram_id INTEGER NOT NULL,
                username TEXT,
                display_name TEXT,
                created_at INTEGER NOT NULL,
                UNIQUE(world_id, country_code),
                UNIQUE(world_id, telegram_id)
            )
        """)
        db.execute("CREATE INDEX IF NOT EXISTS idx_claims_world ON claims(world_id)")
        db.commit()


@app.on_event("startup")
def startup():
    init_db()


def verify_telegram_init_data(init_data: str) -> dict:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="Telegram bot is not configured on the server.")
    if not init_data or len(init_data) > 10000:
        raise HTTPException(status_code=401, detail="Telegram login data is missing or invalid.")

    try:
        pairs = dict(parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        received_hash = pairs.pop("hash", "")
        auth_date = int(pairs.get("auth_date", "0"))
        user_data = json.loads(pairs.get("user", "{}"))
    except (ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Invalid Telegram login data.")

    if not received_hash or not isinstance(user_data, dict) or not user_data.get("id"):
        raise HTTPException(status_code=401, detail="Invalid Telegram user data.")
    if auth_date <= 0 or time.time() - auth_date > AUTH_MAX_AGE_SECONDS or auth_date > time.time() + 60:
        raise HTTPException(status_code=401, detail="Telegram login data has expired. Reopen the game.")

    data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(pairs.items()))
    secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode("utf-8"), hashlib.sha256).digest()
    expected_hash = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected_hash, received_hash):
        raise HTTPException(status_code=401, detail="Telegram login could not be verified.")
    return user_data


def get_player(x_telegram_init_data: str):
    return verify_telegram_init_data(x_telegram_init_data)


@app.get("/", response_class=HTMLResponse)
def home():
    return HTML_PAGE


@app.get("/health")
def health():
    return {"status": "ok", "game": APP_TITLE, "version": "0.2.0"}


@app.get("/api/worlds")
def list_worlds():
    return {"worlds": WORLDS}


@app.get("/api/bootstrap")
def bootstrap(x_telegram_init_data: str = Header(default="")):
    player = get_player(x_telegram_init_data)
    with db_connection() as db:
        rows = db.execute(
            "SELECT world_id, country_code, country_name FROM claims WHERE telegram_id = ?",
            (int(player["id"]),),
        ).fetchall()
        counts = db.execute(
            "SELECT world_id, COUNT(*) AS total FROM claims GROUP BY world_id"
        ).fetchall()
    return {
        "player": {
            "id": int(player["id"]),
            "username": player.get("username"),
            "name": " ".join(x for x in [player.get("first_name"), player.get("last_name")] if x),
        },
        "worlds": WORLDS,
        "my_claims": [dict(row) for row in rows],
        "counts": {row["world_id"]: row["total"] for row in counts},
        "countries": [{"code": code, "name": name} for code, name in COUNTRIES],
    }


@app.get("/api/world/{world_id}/countries")
def world_countries(world_id: str, x_telegram_init_data: str = Header(default="")):
    get_player(x_telegram_init_data)
    if world_id not in {world["id"] for world in WORLDS}:
        raise HTTPException(status_code=404, detail="World not found.")
    with db_connection() as db:
        rows = db.execute(
            "SELECT country_code, country_name, telegram_id FROM claims WHERE world_id = ?",
            (world_id,),
        ).fetchall()
    claimed = {row["country_code"]: row for row in rows}
    return {
        "world_id": world_id,
        "countries": [
            {
                "code": code,
                "name": name,
                "taken": code in claimed,
                "mine": code in claimed and int(claimed[code]["telegram_id"]) == int(
                    verify_telegram_init_data(x_telegram_init_data)["id"]
                ),
            }
            for code, name in COUNTRIES
        ],
    }


@app.post("/api/world/{world_id}/claim/{country_code}")
def claim_country(
    world_id: str,
    country_code: str,
    x_telegram_init_data: str = Header(default=""),
):
    player = get_player(x_telegram_init_data)
    if world_id not in {world["id"] for world in WORLDS}:
        raise HTTPException(status_code=404, detail="World not found.")
    country = next(((code, name) for code, name in COUNTRIES if code == country_code.upper()), None)
    if not country:
        raise HTTPException(status_code=404, detail="Country not found.")

    telegram_id = int(player["id"])
    username = player.get("username")
    display_name = " ".join(x for x in [player.get("first_name"), player.get("last_name")] if x)

    with db_connection() as db:
        try:
            db.execute("BEGIN IMMEDIATE")
            existing_player = db.execute(
                "SELECT country_name FROM claims WHERE world_id = ? AND telegram_id = ?",
                (world_id, telegram_id),
            ).fetchone()
            if existing_player:
                db.rollback()
                raise HTTPException(status_code=409, detail=f"You already own {existing_player['country_name']} in this world.")
            existing_country = db.execute(
                "SELECT 1 FROM claims WHERE world_id = ? AND country_code = ?",
                (world_id, country[0]),
            ).fetchone()
            if existing_country:
                db.rollback()
                raise HTTPException(status_code=409, detail="This country has already been claimed.")
            db.execute(
                """INSERT INTO claims
                   (world_id, country_code, country_name, telegram_id, username, display_name, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (world_id, country[0], country[1], telegram_id, username, display_name, int(time.time())),
            )
            db.commit()
        except sqlite3.IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="This country or your place in this world was just claimed.")
    return {"ok": True, "world_id": world_id, "country_code": country[0], "country_name": country[1]}


HTML_PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl">
<head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#101a2b"><title>World of Nations</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
:root{color-scheme:dark}*{box-sizing:border-box}body{margin:0;background:#101a2b;color:#f4f7fc;font-family:Tahoma,Arial,sans-serif;padding:18px 14px 36px}
main{max-width:760px;margin:auto}h1{font-size:25px;color:#a9ccff;margin:8px 0}.sub{color:#b7c5d8;line-height:1.9}
.card{background:#1b2a41;border:1px solid #344760;border-radius:16px;padding:16px;margin:14px 0}
.row{display:flex;gap:10px;flex-wrap:wrap}.world{flex:1;min-width:145px;text-align:right;background:#263a56;border:1px solid #48617e}
button{font:inherit;color:#fff;background:#2877d5;border:0;border-radius:11px;padding:12px 14px;cursor:pointer}
button:disabled{opacity:.45;cursor:not-allowed}.country-grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}
.country{background:#263a56;text-align:right;border:1px solid #48617e}.country.taken{background:#3a3440;border-color:#66505b}.country.mine{background:#174d42;border-color:#328b70}
.small{font-size:12px;color:#b8c6d9}.status{padding:12px;border-radius:10px;background:#172338;line-height:1.8;white-space:pre-wrap}
.hidden{display:none}.muted{color:#9eafc5}@media(min-width:560px){.country-grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
</style></head>
<body><main>
<h1>🌍 World of Nations</h1><p class="sub">جهان خودت را انتخاب کن، سپس یک کشور آزاد بردار. هر کشور در هر جهان فقط یک مالک دارد.</p>
<div id="status" class="status">در حال بررسی ورود تلگرام…</div>
<section id="game" class="hidden">
<div class="card"><strong id="player"></strong><p class="small">هر بازیکن در هر جهان فقط می‌تواند یک کشور داشته باشد.</p></div>
<div class="card"><h3>انتخاب جهان</h3><div id="worlds" class="row"></div></div>
<div class="card"><h3 id="country-title">کشورها</h3><div id="countries" class="country-grid"></div></div>
<div class="card"><h3>کشورهای من</h3><div id="mine" class="sub">هنوز کشوری انتخاب نکرده‌ای.</div></div>
</section>
</main>
<script>
(function(){
const tg=window.Telegram&&window.Telegram.WebApp;
const statusEl=document.getElementById('status');
const gameEl=document.getElementById('game');
const initData=tg&&tg.initData?tg.initData:'';
let state=null, selectedWorld='world-1';
function message(text){statusEl.textContent=text;statusEl.classList.remove('hidden')}
async function api(path,method='GET'){
 const response=await fetch(path,{method,headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'}});
 let data={};try{data=await response.json()}catch(e){}
 if(!response.ok)throw new Error(data.detail||'خطا در ارتباط با سرور');
 return data;
}
function renderWorlds(){
 const host=document.getElementById('worlds');host.innerHTML='';
 state.worlds.forEach(world=>{
  const button=document.createElement('button');button.className='world';button.textContent=world.name;
  button.onclick=()=>{selectedWorld=world.id;renderWorlds();loadCountries()};
  if(selectedWorld===world.id)button.style.outline='2px solid #8fc0ff';
  host.appendChild(button);
 });
}
function renderMine(){
 const host=document.getElementById('mine');host.innerHTML='';
 if(!state.my_claims.length){host.textContent='هنوز کشوری انتخاب نکرده‌ای.';return}
 state.my_claims.forEach(claim=>{
  const line=document.createElement('p');line.textContent=state.worlds.find(w=>w.id===claim.world_id).name+' — '+claim.country_name;host.appendChild(line);
 });
}
async function loadCountries(){
 document.getElementById('country-title').textContent='کشورهای '+state.worlds.find(w=>w.id===selectedWorld).name;
 const host=document.getElementById('countries');host.textContent='در حال بارگذاری…';
 try{
  const data=await api('/api/world/'+selectedWorld+'/countries');host.innerHTML='';
  data.countries.forEach(country=>{
   const button=document.createElement('button');button.className='country'+(country.mine?' mine':country.taken?' taken':'');
   button.textContent=country.name+(country.mine?' · کشور تو':country.taken?' · گرفته‌شده':' · آزاد');
   button.disabled=country.taken;
   if(!country.taken)button.onclick=()=>claim(country.code);
   host.appendChild(button);
  });
 }catch(error){host.textContent=error.message}
}
async function claim(code){
 if(!confirm('این کشور را انتخاب می‌کنی؟ بعد از ثبت، در این جهان قابل تغییر نیست.'))return;
 try{
  const result=await api('/api/world/'+selectedWorld+'/claim/'+code,'POST');
  state.my_claims.push({world_id:selectedWorld,country_code:result.country_code,country_name:result.country_name});
  renderMine();await loadCountries();message('کشور با موفقیت برایت ثبت شد.');
 }catch(error){message(error.message);await loadCountries()}
}
async function start(){
 if(tg){tg.ready();tg.expand()}
 if(!initData){message('برای ورود، بازی را از دکمهٔ منوی ربات تلگرام باز کن. ورود مستقیم از مرورگر مجاز نیست.');return}
 try{
  state=await api('/api/bootstrap');document.getElementById('player').textContent='خوش آمدی، '+(state.player.name||state.player.username||'بازیکن')+'!';
  statusEl.classList.add('hidden');gameEl.classList.remove('hidden');renderWorlds();renderMine();await loadCountries();
 }catch(error){message(error.message)}
}
start();
})();
</script></body></html>"""
