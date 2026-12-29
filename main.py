import hashlib, hmac, json, os, sqlite3, time
import psycopg
from psycopg.rows import dict_row
from contextlib import contextmanager
from urllib.parse import parse_qsl
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse

APP_TITLE = "World of Nations"
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
DATABASE_PATH = os.getenv("DATABASE_PATH", "world_of_nations.db")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
SEASON_SECONDS = 28 * 24 * 60 * 60
AUTH_MAX_AGE_SECONDS = 86400
WORLDS = [
 {"id":"world-1","name":"جهان اول","description":"رقابت جهانی"},
 {"id":"world-2","name":"جهان دوم","description":"جهانی مستقل"},
 {"id":"world-3","name":"جهان سوم","description":"جهانی مستقل"}
]
COUNTRIES = [
 ("IR","ایران"),("TR","ترکیه"),("SA","عربستان"),("IQ","عراق"),("AF","افغانستان"),
 ("PK","پاکستان"),("IN","هند"),("CN","چین"),("JP","ژاپن"),("KR","کره جنوبی"),
 ("RU","روسیه"),("UA","اوکراین"),("DE","آلمان"),("FR","فرانسه"),("GB","بریتانیا"),
 ("IT","ایتالیا"),("ES","اسپانیا"),("NL","هلند"),("SE","سوئد"),("NO","نروژ"),
 ("US","ایالات متحده"),("CA","کانادا"),("MX","مکزیک"),("BR","برزیل"),("AR","آرژانتین"),
 ("EG","مصر"),("ZA","آفریقای جنوبی"),("NG","نیجریه"),("AU","استرالیا"),("ID","اندونزی")
]
BUILDINGS = {
 "farm":{"name":"مزرعه","cost":100,"food":8,"gold":0,"energy":0,"research":0,"desc":"تولید غذا"},
 "factory":{"name":"کارخانه","cost":180,"food":0,"gold":14,"energy":-2,"research":0,"desc":"درآمد اقتصادی"},
 "power":{"name":"نیروگاه","cost":150,"food":0,"gold":0,"energy":12,"research":0,"desc":"تولید انرژی"},
 "lab":{"name":"مرکز تحقیقات","cost":250,"food":0,"gold":0,"energy":-3,"research":5,"desc":"تولید دانش"}
}
TECHS = {
 "agriculture":{"name":"کشاورزی پیشرفته","cost":120,"desc":"افزایش تولید غذا"},
 "industry":{"name":"صنعت پیشرفته","cost":160,"desc":"افزایش درآمد کارخانه‌ها"},
 "energy":{"name":"انرژی نوین","cost":140,"desc":"افزایش تولید نیروگاه‌ها"},
 "science":{"name":"روش علمی","cost":200,"desc":"افزایش امتیاز فناوری"}
}
app = FastAPI(title=APP_TITLE, version="1.0.0")

class PgConnection:
 def __init__(self, conn): self.conn=conn
 def execute(self, sql, params=()):
  sql=sql.replace('BEGIN IMMEDIATE','BEGIN')
  sql=sql.replace('MIN(food+?,100000)','LEAST(food+%s,100000)')
  sql=sql.replace('MIN(gold+?,1000000)','LEAST(gold+%s,1000000)')
  sql=sql.replace('MIN(energy+?,100000)','LEAST(energy+%s,100000)')
  sql=sql.replace('MIN(research+?,100000)','LEAST(research+%s,100000)')
  return self.conn.execute(sql.replace('?','%s'), params)
 def commit(self): self.conn.commit()
 def rollback(self): self.conn.rollback()
 def close(self): self.conn.close()

@contextmanager
def db_connection():
 if DATABASE_URL:
  db=PgConnection(psycopg.connect(DATABASE_URL,row_factory=dict_row,connect_timeout=15))
 else:
  db=sqlite3.connect(DATABASE_PATH,timeout=25); db.row_factory=sqlite3.Row
 try: yield db
 finally: db.close()

def init_db():
 with db_connection() as db:
  if DATABASE_URL:
   ddl=[
    """CREATE TABLE IF NOT EXISTS claims(id BIGSERIAL PRIMARY KEY,world_id TEXT NOT NULL,country_code TEXT NOT NULL,country_name TEXT NOT NULL,telegram_id BIGINT NOT NULL,username TEXT,display_name TEXT,created_at BIGINT NOT NULL,UNIQUE(world_id,country_code),UNIQUE(world_id,telegram_id))""",
    """CREATE TABLE IF NOT EXISTS nations(world_id TEXT NOT NULL,telegram_id BIGINT NOT NULL,gold BIGINT NOT NULL DEFAULT 500,food BIGINT NOT NULL DEFAULT 300,energy BIGINT NOT NULL DEFAULT 150,research BIGINT NOT NULL DEFAULT 0,buildings TEXT NOT NULL DEFAULT '{}',technologies TEXT NOT NULL DEFAULT '[]',army BIGINT NOT NULL DEFAULT 10,last_tick BIGINT NOT NULL,created_at BIGINT NOT NULL,PRIMARY KEY(world_id,telegram_id))""",
    """CREATE TABLE IF NOT EXISTS seasons(world_id TEXT PRIMARY KEY,season_no BIGINT NOT NULL,started_at BIGINT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS treaties(id BIGSERIAL PRIMARY KEY,world_id TEXT NOT NULL,from_id BIGINT NOT NULL,to_id BIGINT NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at BIGINT NOT NULL,UNIQUE(world_id,from_id,to_id,kind))""",
    """CREATE TABLE IF NOT EXISTS events(id BIGSERIAL PRIMARY KEY,world_id TEXT NOT NULL,telegram_id BIGINT NOT NULL,message TEXT NOT NULL,created_at BIGINT NOT NULL)"""
   ]
   for statement in ddl: db.execute(statement)
   for w in WORLDS: db.execute('INSERT INTO seasons(world_id,season_no,started_at) VALUES(?,1,?) ON CONFLICT(world_id) DO NOTHING',(w['id'],int(time.time())))
  else:
   db.execute("""CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,country_code TEXT NOT NULL,country_name TEXT NOT NULL,telegram_id INTEGER NOT NULL,username TEXT,display_name TEXT,created_at INTEGER NOT NULL,UNIQUE(world_id,country_code),UNIQUE(world_id,telegram_id))""")
   db.execute("""CREATE TABLE IF NOT EXISTS nations(world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,gold INTEGER NOT NULL DEFAULT 500,food INTEGER NOT NULL DEFAULT 300,energy INTEGER NOT NULL DEFAULT 150,research INTEGER NOT NULL DEFAULT 0,buildings TEXT NOT NULL DEFAULT '{}',technologies TEXT NOT NULL DEFAULT '[]',army INTEGER NOT NULL DEFAULT 10,last_tick INTEGER NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(world_id,telegram_id))""")
   db.execute("CREATE TABLE IF NOT EXISTS seasons(world_id TEXT PRIMARY KEY,season_no INTEGER NOT NULL,started_at INTEGER NOT NULL)")
   db.execute("""CREATE TABLE IF NOT EXISTS treaties(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,from_id INTEGER NOT NULL,to_id INTEGER NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at INTEGER NOT NULL,UNIQUE(world_id,from_id,to_id,kind))""")
   db.execute("""CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,message TEXT NOT NULL,created_at INTEGER NOT NULL)""")
   for w in WORLDS: db.execute('INSERT OR IGNORE INTO seasons(world_id,season_no,started_at) VALUES(?,1,?)',(w['id'],int(time.time())))
  db.commit()
@app.on_event("startup")
def startup(): init_db()

def verify_telegram_init_data(raw):
 if not BOT_TOKEN: raise HTTPException(503,"ربات هنوز روی سرور تنظیم نشده است.")
 if not raw or len(raw)>10000: raise HTTPException(401,"اطلاعات ورود تلگرام موجود نیست؛ بازی را از منوی ربات باز کن.")
 try:
  pairs=dict(parse_qsl(raw,keep_blank_values=True,strict_parsing=True))
  received=pairs.pop("hash",""); auth_date=int(pairs.get("auth_date","0"))
  user=json.loads(pairs.get("user","{}"))
 except (ValueError,TypeError): raise HTTPException(401,"اطلاعات ورود معتبر نیست.")
 if not received or not isinstance(user,dict) or not user.get("id"): raise HTTPException(401,"اطلاعات بازیکن معتبر نیست.")
 now=int(time.time())
 if auth_date<=0 or now-auth_date>AUTH_MAX_AGE_SECONDS or auth_date>now+60: raise HTTPException(401,"ورود منقضی شده؛ بازی را دوباره باز کن.")
 check="\n".join(f"{k}={v}" for k,v in sorted(pairs.items()))
 secret=hmac.new(b"WebAppData",BOT_TOKEN.encode(),hashlib.sha256).digest()
 expected=hmac.new(secret,check.encode(),hashlib.sha256).hexdigest()
 if not hmac.compare_digest(expected,received): raise HTTPException(401,"تأیید هویت تلگرام ناموفق بود.")
 return user

def player_from_header(raw): return verify_telegram_init_data(raw)
def world_ok(world_id):
 if world_id not in {w["id"] for w in WORLDS}: raise HTTPException(404,"جهان پیدا نشد.")
def ensure_nation(db,world_id,uid):
 row=db.execute("SELECT * FROM nations WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 if not row: raise HTTPException(404,"ابتدا یک کشور در این جهان انتخاب کن.")
 return row

def tick(db,world_id,uid):
 row=ensure_nation(db,world_id,uid); now=int(time.time())
 hours=min(24*28,max(0,(now-int(row["last_tick"]))//3600))
 if hours:
  b=json.loads(row["buildings"]); tech=set(json.loads(row["technologies"]))
  farm=b.get("farm",0)*(8+(3 if "agriculture" in tech else 0))
  factory=b.get("factory",0)*(14+(5 if "industry" in tech else 0))
  power=b.get("power",0)*(12+(4 if "energy" in tech else 0))
  lab=b.get("lab",0)*5
  db.execute("""UPDATE nations SET food=MIN(food+?,100000),gold=MIN(gold+?,1000000),
   energy=MIN(energy+?,100000),research=MIN(research+?,100000),last_tick=?
   WHERE world_id=? AND telegram_id=?""",(farm*hours,factory*hours,power*hours,lab*hours,now-(now%3600),world_id,uid))
  row=db.execute("SELECT * FROM nations WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 return row

def nation_json(row):
 b=json.loads(row["buildings"]); tech=json.loads(row["technologies"])
 upkeep=sum(v for k,v in b.items())*2+int(row["army"])*1
 return {"gold":row["gold"],"food":row["food"],"energy":row["energy"],"research":row["research"],
  "buildings":b,"technologies":tech,"army":row["army"],"upkeep_per_hour":upkeep}

def score(row):
 b=json.loads(row["buildings"]); tech=json.loads(row["technologies"])
 economy=min(100,(row["gold"]//20)+b.get("factory",0)*8)
 development=min(100,sum(b.values())*12)
 technology=min(100,len(tech)*25+row["research"]//20)
 resources=min(100,(min(row["food"],1000)//20)+(min(row["energy"],1000)//20))
 stability=max(0,100-min(100,max(0,sum(b.values())*2+row["army"]-row["food"]//30)))
 return int(economy*.30+development*.20+technology*.20+resources*.15+stability*.15)

@app.get("/",response_class=HTMLResponse)
def home(): return HTML_PAGE
@app.get("/health")
def health(): return {"status":"ok","version":"1.0.0"}
@app.get("/api/bootstrap")
def bootstrap(x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); uid=int(p["id"])
 with db_connection() as db:
  claims=db.execute("SELECT world_id,country_code,country_name FROM claims WHERE telegram_id=?",(uid,)).fetchall()
  counts=db.execute("SELECT world_id,COUNT(*) n FROM claims GROUP BY world_id").fetchall()
 return {"player":{"id":uid,"name":" ".join(x for x in [p.get("first_name"),p.get("last_name")] if x) or p.get("username","بازیکن")},
  "worlds":WORLDS,"my_claims":[dict(x) for x in claims],"counts":{x["world_id"]:x["n"] for x in counts},
  "countries":[{"code":c,"name":n} for c,n in COUNTRIES]}

@app.get("/api/world/{world_id}/countries")
def countries(world_id:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 with db_connection() as db:
  rows=db.execute("SELECT country_code,telegram_id FROM claims WHERE world_id=?",(world_id,)).fetchall()
 claimed={r["country_code"]:r for r in rows}
 return {"countries":[{"code":c,"name":n,"taken":c in claimed,"mine":c in claimed and claimed[c]["telegram_id"]==uid} for c,n in COUNTRIES]}

@app.post("/api/world/{world_id}/claim/{country_code}")
def claim(world_id:str,country_code:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 country=next(((c,n) for c,n in COUNTRIES if c==country_code.upper()),None)
 if not country: raise HTTPException(404,"کشور پیدا نشد.")
 with db_connection() as db:
  try:
   db.execute("BEGIN IMMEDIATE")
   old=db.execute("SELECT country_name FROM claims WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
   if old: raise HTTPException(409,"در این جهان از قبل کشور "+old["country_name"]+" را داری.")
   db.execute("INSERT INTO claims(world_id,country_code,country_name,telegram_id,username,display_name,created_at) VALUES(?,?,?,?,?,?,?)",
    (world_id,country[0],country[1],uid,p.get("username"),p.get("first_name",""),int(time.time())))
   db.execute("INSERT INTO nations(world_id,telegram_id,last_tick,created_at) VALUES(?,?,?,?)",(world_id,uid,int(time.time()),int(time.time())))
   db.execute("INSERT INTO events(world_id,telegram_id,message,created_at) VALUES(?,?,?,?)",(world_id,uid,"کشور "+country[1]+" تأسیس شد.",int(time.time())))
   db.commit()
  except (sqlite3.IntegrityError, psycopg.IntegrityError):
   db.rollback(); raise HTTPException(409,"این کشور به‌تازگی انتخاب شده است.")
  except HTTPException:
   db.rollback(); raise
 return {"ok":True,"country_name":country[1]}

@app.get("/api/world/{world_id}/state")
def state(world_id:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 with db_connection() as db:
  r=tick(db,world_id,uid); db.commit()
  c=db.execute("SELECT country_name,country_code FROM claims WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
  season=db.execute("SELECT * FROM seasons WHERE world_id=?",(world_id,)).fetchone()
  treaties=db.execute("""SELECT t.*,c.country_name FROM treaties t JOIN claims c
   ON c.world_id=t.world_id AND c.telegram_id=CASE WHEN t.from_id=? THEN t.to_id ELSE t.from_id END
   WHERE t.world_id=? AND (t.from_id=? OR t.to_id=?) ORDER BY t.id DESC""",(uid,world_id,uid,uid)).fetchall()
  events=db.execute("SELECT message,created_at FROM events WHERE world_id=? AND telegram_id=? ORDER BY id DESC LIMIT 8",(world_id,uid)).fetchall()
 return {"country":dict(c),"nation":nation_json(r),"score":score(r),"season":{"number":season["season_no"],"ends_at":season["started_at"]+SEASON_SECONDS},
  "treaties":[dict(t) for t in treaties],"events":[dict(e) for e in events],"buildings_catalog":BUILDINGS,"tech_catalog":TECHS}

@app.post("/api/world/{world_id}/build/{kind}")
def build(world_id:str,kind:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id)
 if kind not in BUILDINGS: raise HTTPException(404,"ساختمان ناشناخته است.")
 uid=int(p["id"]); item=BUILDINGS[kind]
 with db_connection() as db:
  r=tick(db,world_id,uid)
  if r["gold"]<item["cost"]: raise HTTPException(400,"طلای کافی نداری.")
  b=json.loads(r["buildings"]); b[kind]=b.get(kind,0)+1
  db.execute("UPDATE nations SET gold=gold-?,buildings=? WHERE world_id=? AND telegram_id=?",(item["cost"],json.dumps(b),world_id,uid))
  db.execute("INSERT INTO events(world_id,telegram_id,message,created_at) VALUES(?,?,?,?)",(world_id,uid,"ساختمان "+item["name"]+" ساخته شد.",int(time.time())))
  db.commit()
 return {"ok":True}

@app.post("/api/world/{world_id}/research/{kind}")
def research(world_id:str,kind:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id)
 if kind not in TECHS: raise HTTPException(404,"فناوری ناشناخته است.")
 uid=int(p["id"]); item=TECHS[kind]
 with db_connection() as db:
  r=tick(db,world_id,uid); tech=json.loads(r["technologies"])
  if kind in tech: raise HTTPException(400,"این فناوری قبلاً توسعه یافته است.")
  if r["research"]<item["cost"]: raise HTTPException(400,"دانش کافی نداری.")
  tech.append(kind)
  db.execute("UPDATE nations SET research=research-?,technologies=? WHERE world_id=? AND telegram_id=?",(item["cost"],json.dumps(tech),world_id,uid)); db.commit()
 return {"ok":True}

@app.post("/api/world/{world_id}/army/{amount}")
def army(world_id:str,amount:int,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 if amount not in (1,5,10): raise HTTPException(400,"مقدار انتخابی معتبر نیست.")
 with db_connection() as db:
  r=tick(db,world_id,uid); cost=amount*35
  if r["gold"]<cost or r["food"]<amount*10: raise HTTPException(400,"برای توسعهٔ نیروی دفاعی، طلا یا غذای کافی نداری.")
  db.execute("UPDATE nations SET gold=gold-?,food=food-?,army=army+? WHERE world_id=? AND telegram_id=?",(cost,amount*10,amount,world_id,uid)); db.commit()
 return {"ok":True}

@app.get("/api/world/{world_id}/diplomacy")
def diplomacy(world_id:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 with db_connection() as db:
  rows=db.execute("""SELECT t.*,a.country_name from claims a JOIN treaties t ON t.world_id=a.world_id
   AND a.telegram_id=CASE WHEN t.from_id=? THEN t.to_id ELSE t.from_id END
   WHERE t.world_id=? AND (t.from_id=? OR t.to_id=?) ORDER BY t.id DESC""",(uid,world_id,uid,uid)).fetchall()
  nations=db.execute("""SELECT c.telegram_id,c.country_name,n.score_dummy FROM claims c
   LEFT JOIN (SELECT world_id,telegram_id,0 AS score_dummy FROM nations) n ON n.world_id=c.world_id AND n.telegram_id=c.telegram_id
   WHERE c.world_id=? AND c.telegram_id<>?""",(world_id,uid)).fetchall()
 return {"treaties":[dict(x) for x in rows],"countries":[{"id":x["telegram_id"],"name":x["country_name"]} for x in nations]}

@app.post("/api/world/{world_id}/diplomacy/{target_id}/{kind}")
def treaty(world_id:str,target_id:int,kind:str,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 if kind not in ("trade","pact"): raise HTTPException(400,"نوع توافق معتبر نیست.")
 if uid==target_id: raise HTTPException(400,"نمی‌توانی با خودت توافق کنی.")
 with db_connection() as db:
  ensure_nation(db,world_id,uid)
  if not db.execute("SELECT 1 FROM claims WHERE world_id=? AND telegram_id=?",(world_id,target_id)).fetchone(): raise HTTPException(404,"کشور مقصد پیدا نشد.")
  try:
   db.execute("INSERT INTO treaties(world_id,from_id,to_id,kind,created_at) VALUES(?,?,?,?,?)",(world_id,uid,target_id,kind,int(time.time())))
  except sqlite3.IntegrityError: raise HTTPException(409,"درخواست مشابه قبلاً فرستاده شده.")
  db.execute("INSERT INTO events(world_id,telegram_id,message,created_at) VALUES(?,?,?,?)",(world_id,target_id,"یک کشور برایت پیشنهاد دیپلماتیک فرستاده است.",int(time.time())))
  db.commit()
 return {"ok":True}

@app.post("/api/world/{world_id}/diplomacy/accept/{treaty_id}")
def accept_treaty(world_id:str,treaty_id:int,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 with db_connection() as db:
  cur=db.execute("UPDATE treaties SET status='accepted' WHERE id=? AND world_id=? AND to_id=? AND status='pending'",(treaty_id,world_id,uid))
  if not cur.rowcount: raise HTTPException(404,"درخواست قابل پذیرش پیدا نشد.")
  db.commit()
 return {"ok":True}

@app.get("/api/world/{world_id}/leaderboard")
def leaderboard(world_id:str,x_telegram_init_data:str=Header(default="")):
 player_from_header(x_telegram_init_data); world_ok(world_id)
 with db_connection() as db:
  rows=db.execute("""SELECT c.country_name,c.telegram_id,n.* FROM claims c JOIN nations n
   ON n.world_id=c.world_id AND n.telegram_id=c.telegram_id WHERE c.world_id=?""",(world_id,)).fetchall()
  season=db.execute("SELECT * FROM seasons WHERE world_id=?",(world_id,)).fetchone()
 results=sorted([{"country":r["country_name"],"score":score(r)} for r in rows],key=lambda x:x["score"],reverse=True)
 return {"leaderboard":results,"season":{"number":season["season_no"],"ends_at":season["started_at"]+SEASON_SECONDS}}

@app.get("/api/world/{world_id}/season")
def season(world_id:str,x_telegram_init_data:str=Header(default="")):
 player_from_header(x_telegram_init_data); world_ok(world_id); now=int(time.time())
 with db_connection() as db:
  s=db.execute("SELECT * FROM seasons WHERE world_id=?",(world_id,)).fetchone()
  if now>=s["started_at"]+SEASON_SECONDS:
   db.execute("UPDATE seasons SET season_no=season_no+1,started_at=? WHERE world_id=?",(now,world_id)); db.commit()
   s=db.execute("SELECT * FROM seasons WHERE world_id=?",(world_id,)).fetchone()
 return {"number":s["season_no"],"ends_at":s["started_at"]+SEASON_SECONDS}

HTML_PAGE = r"""<!doctype html><html lang="fa" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#101a2b"><title>World of Nations</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
*{box-sizing:border-box}body{margin:0;background:#101a2b;color:#f4f7fc;font-family:Tahoma,Arial;padding:16px 12px 40px}
main{max-width:850px;margin:auto}h1{color:#a9ccff;font-size:25px}.muted{color:#afc0d5;font-size:13px;line-height:1.8}
.card{background:#1b2a41;border:1px solid #344760;border-radius:15px;padding:14px;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:9px}@media(min-width:650px){.grid{grid-template-columns:repeat(3,minmax(0,1fr))}}
button{font:inherit;color:white;background:#2877d5;border:0;border-radius:10px;padding:11px;cursor:pointer}
button:disabled{opacity:.4}.tile{background:#263a56;border:1px solid #48617e;text-align:right}.taken{background:#42333b}.mine{background:#174d42}
.tabs{display:flex;gap:7px;overflow:auto}.tabs button{white-space:nowrap;background:#314660}.tabs button.active{background:#2877d5}
.stat{background:#142238;padding:12px;border-radius:10px}.stats{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}
.hidden{display:none}.line{display:flex;justify-content:space-between;gap:8px;align-items:center;padding:8px 0;border-bottom:1px solid #344760}
.notice{background:#172338;border-radius:10px;padding:12px;white-space:pre-wrap;line-height:1.8;margin:10px 0}
.action{display:flex;justify-content:space-between;gap:8px;align-items:center;margin:8px 0;padding:9px;background:#17283f;border-radius:10px}
.small{font-size:12px;color:#b8c6d9}
</style></head><body><main>
<h1>🌍 World of Nations</h1><p class="muted">کشورت را بساز، اقتصادش را توسعه بده و در رقابت جهانی پیشرفت کن.</p>
<div id="notice" class="notice">در حال بررسی ورود تلگرام…</div>
<section id="select" class="hidden"><div class="card"><h3>انتخاب جهان</h3><div id="worlds" class="grid"></div></div><div class="card"><h3 id="countryTitle">انتخاب کشور</h3><div id="countries" class="grid"></div></div></section>
<section id="dashboard" class="hidden">
<div class="card"><div class="line"><strong id="countryName">کشور</strong><span id="season" class="small"></span></div>
<div class="stats" id="stats"></div><p class="muted">امتیاز کل: <b id="score">۰</b></p></div>
<div class="tabs" id="tabs">
<button data-tab="overview" class="active">کشور</button><button data-tab="economy">اقتصاد</button><button data-tab="buildings">ساختمان‌ها</button><button data-tab="tech">فناوری</button><button data-tab="army">دفاع</button><button data-tab="diplomacy">دیپلماسی</button><button data-tab="rank">رتبه‌بندی</button>
</div><div id="panel" class="card"></div>
</section></main>
<script>
(()=>{
const tg=window.Telegram?.WebApp, initData=tg?.initData||'';
const notice=document.getElementById('notice');let boot=null,world='world-1',state=null,tab='overview';
const $=id=>document.getElementById(id);
function msg(s){notice.textContent=s;notice.classList.remove('hidden')}
async function api(path,method='GET'){const r=await fetch(path,{method,headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'}});let d={};try{d=await r.json()}catch{}if(!r.ok)throw Error(d.detail||'خطا در ارتباط با سرور');return d}
function el(tag,cls,txt){const x=document.createElement(tag);if(cls)x.className=cls;if(txt!==undefined)x.textContent=txt;return x}
function btn(label,fn,disabled=false){const b=el('button','',label);b.disabled=disabled;b.onclick=async()=>{try{await fn()}catch(e){msg(e.message)}};return b}
function money(n){return Number(n).toLocaleString('fa-IR')}
async function start(){
 if(tg){tg.ready();tg.expand()}if(!initData){msg('بازی را از دکمهٔ منوی ربات تلگرام باز کن.');return}
 try{boot=await api('/api/bootstrap');$('select').classList.remove('hidden');$('worlds').innerHTML='';
 boot.worlds.forEach(w=>$('worlds').append(btn(w.name,async()=>{world=w.id;await chooseWorld()})));
 if(boot.my_claims.length){world=boot.my_claims[0].world_id;await openDashboard()}else await chooseWorld();
 }catch(e){msg(e.message)}
}
async function chooseWorld(){
 $('dashboard').classList.add('hidden');$('select').classList.remove('hidden');$('countryTitle').textContent='کشورها — '+boot.worlds.find(w=>w.id===world).name;
 const d=await api('/api/world/'+world+'/countries');$('countries').innerHTML='';
 d.countries.forEach(c=>{const b=btn(c.name+(c.mine?' · کشور من':c.taken?' · گرفته‌شده':' · آزاد'),async()=>{if(!confirm('این کشور را انتخاب می‌کنی؟'))return;await api('/api/world/'+world+'/claim/'+c.code,'POST');await openDashboard()},c.taken);b.className='tile'+(c.taken?' taken':'');$('countries').append(b)});
}
async function refresh(){state=await api('/api/world/'+world+'/state');$('countryName').textContent=state.country.country_name;$('score').textContent=money(state.score);$('season').textContent='فصل '+money(state.season.number);
 const n=state.nation;$('stats').innerHTML='';
 [['💰 طلا',n.gold],['🌾 غذا',n.food],['⚡ انرژی',n.energy],['🔬 دانش',n.research],['🛡️ قدرت دفاعی',n.army],['هزینهٔ نگهداری/ساعت',n.upkeep_per_hour]].forEach(x=>$('stats').append(el('div','stat',x[0]+' · '+money(x[1]))));
 renderTab();
}
async function openDashboard(){$('select').classList.add('hidden');$('dashboard').classList.remove('hidden');notice.classList.add('hidden');await refresh()}
function itemRow(title,desc,action){const d=el('div','action');const left=el('div');left.append(el('b','',title),el('div','small',desc));d.append(left,action);return d}
async function renderTab(){
 const p=$('panel');p.innerHTML='';const n=state.nation;
 if(tab==='overview'){
 p.append(el('h3','','خلاصهٔ کشور'),el('p','muted','درآمد و تولید هر ساعت به‌صورت خودکار محاسبه می‌شود. ساختمان‌ها و فناوری‌ها تولید کشور را افزایش می‌دهند.'),el('p','','تعداد ساختمان‌ها: '+money(Object.values(n.buildings).reduce((a,b)=>a+b,0))),el('p','','فناوری‌های تکمیل‌شده: '+money(n.technologies.length)),el('p','','قدرت دفاعی: '+money(n.army)));
 state.events.forEach(e=>p.append(el('div','line small',e.message)));
 }else if(tab==='economy'){
 p.append(el('h3','','اقتصاد و منابع'),el('p','muted','کارخانه طلا، مزرعه غذا، نیروگاه انرژی و مرکز تحقیقات دانش تولید می‌کند. تولید به‌صورت ساعتی جمع می‌شود.'),el('p','','هزینهٔ نگهداری تقریبی: '+money(n.upkeep_per_hour)+' طلا در ساعت'));
 }else if(tab==='buildings'){
 p.append(el('h3','','ساخت‌وساز'));Object.entries(state.buildings_catalog).forEach(([k,v])=>p.append(itemRow(v.name,'هزینه '+money(v.cost)+' طلا · '+v.desc+' · ساخته‌شده: '+money(n.buildings[k]||0),btn('ساخت',async()=>{await api('/api/world/'+world+'/build/'+k,'POST');await refresh()}))));
 }else if(tab==='tech'){
 p.append(el('h3','','پژوهش و فناوری'));Object.entries(state.tech_catalog).forEach(([k,v])=>{const done=n.technologies.includes(k);p.append(itemRow(v.name,v.desc+' · هزینه '+money(v.cost)+' دانش',btn(done?'تکمیل شده':'تحقیق',async()=>{await api('/api/world/'+world+'/research/'+k,'POST');await refresh()},done)))});
 }else if(tab==='army'){
 p.append(el('h3','','نیروی دفاعی'),el('p','muted','این بخش یک شاخص انتزاعی در بازی است و برای حفاظت و امتیازدهی استفاده می‌شود.'),el('p','','قدرت فعلی: '+money(n.army)));
 [1,5,10].forEach(a=>p.append(itemRow('افزودن '+money(a)+' واحد دفاعی','هزینه: '+money(a*35)+' طلا و '+money(a*10)+' غذا',btn('توسعه',async()=>{await api('/api/world/'+world+'/army/'+a,'POST');await refresh()}))));
 }else if(tab==='diplomacy'){
 p.append(el('h3','','دیپلماسی'));const d=await api('/api/world/'+world+'/diplomacy');
 d.countries.forEach(c=>{const row=el('div','action');row.append(el('b','',c.name));const actions=el('div');actions.append(btn('پیشنهاد تجارت',async()=>{await api('/api/world/'+world+'/diplomacy/'+c.id+'/trade','POST');msg('پیشنهاد تجارت فرستاده شد.')}),btn('پیمان همکاری',async()=>{await api('/api/world/'+world+'/diplomacy/'+c.id+'/pact','POST');msg('پیشنهاد پیمان فرستاده شد.')}));row.append(actions);p.append(row)});
 d.treaties.forEach(t=>{const row=el('div','line','درخواست '+(t.kind==='trade'?'تجارت':'همکاری')+' · '+t.status);if(t.to_id===boot.player.id&&t.status==='pending')row.append(btn('پذیرفتن',async()=>{await api('/api/world/'+world+'/diplomacy/accept/'+t.id,'POST');await renderTab()}));p.append(row)});
 }else if(tab==='rank'){
 p.append(el('h3','','رتبه‌بندی جهان'));const d=await api('/api/world/'+world+'/leaderboard');d.leaderboard.forEach((x,i)=>p.append(el('div','line',(i+1)+'. '+x.country+' — '+money(x.score)+' امتیاز')));
 }
}
$('tabs').querySelectorAll('button').forEach(b=>b.onclick=async()=>{tab=b.dataset.tab;$('tabs').querySelectorAll('button').forEach(x=>x.classList.toggle('active',x===b));await renderTab()});
start();
})();
</script></body></html>"""
