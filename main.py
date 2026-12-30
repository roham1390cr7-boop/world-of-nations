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
 "lab":{"name":"مرکز تحقیقات","cost":250,"food":0,"gold":0,"energy":-3,"research":5,"desc":"تولید دانش"},
 "market":{"name":"بازار و خرده‌فروشی","cost":10000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":1000,"desc":"درآمد روزانه از مبادلات و خرده‌فروشی"},
 "craft":{"name":"صنایع دستی","cost":30000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":3000,"desc":"تولید و فروش محصولات بومی"},
 "logistics":{"name":"حمل‌ونقل و لجستیک","cost":80000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":8000,"desc":"درآمد شبکهٔ حمل‌ونقل و توزیع"},
 "petrochem":{"name":"مجتمع پتروشیمی","cost":200000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":22000,"desc":"درآمد صنایع پتروشیمی"},
 "central_bank":{"name":"بانک مرکزی","cost":500000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":60000,"desc":"درآمد خدمات و مدیریت مالی"},
 "aerospace":{"name":"صنایع هوافضا","cost":1200000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":150000,"desc":"درآمد صنایع پیشرفتهٔ هوافضا"},
 "stock_market":{"name":"بورس و بازار سرمایه","cost":3000000,"food":0,"gold":0,"energy":0,"research":0,"daily_income":400000,"desc":"درآمد بازار سرمایه"}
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
    """CREATE TABLE IF NOT EXISTS events(id BIGSERIAL PRIMARY KEY,world_id TEXT NOT NULL,telegram_id BIGINT NOT NULL,message TEXT NOT NULL,created_at BIGINT NOT NULL)""",
    """CREATE TABLE IF NOT EXISTS income_state(world_id TEXT NOT NULL,telegram_id BIGINT NOT NULL,last_paid BIGINT NOT NULL,remainder DOUBLE PRECISION NOT NULL DEFAULT 0,PRIMARY KEY(world_id,telegram_id))""",
    """CREATE TABLE IF NOT EXISTS national_profiles(world_id TEXT NOT NULL,telegram_id BIGINT NOT NULL,population BIGINT NOT NULL DEFAULT 1000000,happiness BIGINT NOT NULL DEFAULT 70,tax_rate BIGINT NOT NULL DEFAULT 10,education BIGINT NOT NULL DEFAULT 20,infrastructure BIGINT NOT NULL DEFAULT 15,PRIMARY KEY(world_id,telegram_id))"""
   ]
   for statement in ddl: db.execute(statement)
   for w in WORLDS: db.execute('INSERT INTO seasons(world_id,season_no,started_at) VALUES(?,1,?) ON CONFLICT(world_id) DO NOTHING',(w['id'],int(time.time())))
  else:
   db.execute("""CREATE TABLE IF NOT EXISTS claims(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,country_code TEXT NOT NULL,country_name TEXT NOT NULL,telegram_id INTEGER NOT NULL,username TEXT,display_name TEXT,created_at INTEGER NOT NULL,UNIQUE(world_id,country_code),UNIQUE(world_id,telegram_id))""")
   db.execute("""CREATE TABLE IF NOT EXISTS nations(world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,gold INTEGER NOT NULL DEFAULT 500,food INTEGER NOT NULL DEFAULT 300,energy INTEGER NOT NULL DEFAULT 150,research INTEGER NOT NULL DEFAULT 0,buildings TEXT NOT NULL DEFAULT '{}',technologies TEXT NOT NULL DEFAULT '[]',army INTEGER NOT NULL DEFAULT 10,last_tick INTEGER NOT NULL,created_at INTEGER NOT NULL,PRIMARY KEY(world_id,telegram_id))""")
   db.execute("CREATE TABLE IF NOT EXISTS seasons(world_id TEXT PRIMARY KEY,season_no INTEGER NOT NULL,started_at INTEGER NOT NULL)")
   db.execute("""CREATE TABLE IF NOT EXISTS treaties(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,from_id INTEGER NOT NULL,to_id INTEGER NOT NULL,kind TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'pending',created_at INTEGER NOT NULL,UNIQUE(world_id,from_id,to_id,kind))""")
   db.execute("""CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,message TEXT NOT NULL,created_at INTEGER NOT NULL)""")
   db.execute("CREATE TABLE IF NOT EXISTS income_state(world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,last_paid INTEGER NOT NULL,remainder REAL NOT NULL DEFAULT 0,PRIMARY KEY(world_id,telegram_id))")
   db.execute("CREATE TABLE IF NOT EXISTS national_profiles(world_id TEXT NOT NULL,telegram_id INTEGER NOT NULL,population INTEGER NOT NULL DEFAULT 1000000,happiness INTEGER NOT NULL DEFAULT 70,tax_rate INTEGER NOT NULL DEFAULT 10,education INTEGER NOT NULL DEFAULT 20,infrastructure INTEGER NOT NULL DEFAULT 15,PRIMARY KEY(world_id,telegram_id))")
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
 db.execute("INSERT INTO national_profiles(world_id,telegram_id) VALUES(?,?) ON CONFLICT(world_id,telegram_id) DO NOTHING",(world_id,uid))
 profile=db.execute("SELECT * FROM national_profiles WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 income=db.execute("SELECT * FROM income_state WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 if not income:
  db.execute("INSERT INTO income_state(world_id,telegram_id,last_paid,remainder) VALUES(?,?,?,0)",(world_id,uid,now)); last_paid=now; remainder=0.0
 else: last_paid=int(income["last_paid"]); remainder=float(income["remainder"])
 b_income=json.loads(row["buildings"]); daily_income=sum(b_income.get(k,0)*v.get("daily_income",0) for k,v in BUILDINGS.items())
 elapsed=max(0,min(now-last_paid,7*24*60*60))
 accrued=remainder+(daily_income*elapsed/86400.0); payout=int(accrued)
 db.execute("UPDATE income_state SET last_paid=?,remainder=? WHERE world_id=? AND telegram_id=?",(now,accrued-payout,world_id,uid))
 if payout: db.execute("UPDATE nations SET gold=MIN(gold+?,1000000) WHERE world_id=? AND telegram_id=?",(payout,world_id,uid))
 row=db.execute("SELECT * FROM nations WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 hours=min(24*28,max(0,(now-int(row["last_tick"]))//3600))
 if hours:
  b=json.loads(row["buildings"]); tech=set(json.loads(row["technologies"]))
  farm=b.get("farm",0)*(8+(3 if "agriculture" in tech else 0))
  factory=b.get("factory",0)*(14+(5 if "industry" in tech else 0))
  power=b.get("power",0)*(12+(4 if "energy" in tech else 0))
  lab=b.get("lab",0)*5
  tax_income=int(int(profile["population"])*int(profile["tax_rate"])*hours/1000000)
  db.execute("""UPDATE nations SET food=MIN(food+?,100000),gold=MIN(gold+?,1000000),
   energy=MIN(energy+?,100000),research=MIN(research+?,100000),last_tick=?
   WHERE world_id=? AND telegram_id=?""",(farm*hours,factory*hours+tax_income,power*hours,lab*hours,now-(now%3600),world_id,uid))
  happiness=int(profile["happiness"])
  if int(profile["tax_rate"])>=18: happiness=max(10,happiness-hours)
  elif int(profile["tax_rate"])<=7: happiness=min(100,happiness+hours)
  db.execute("UPDATE national_profiles SET happiness=? WHERE world_id=? AND telegram_id=?",(happiness,world_id,uid))
  row=db.execute("SELECT * FROM nations WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
 return row

def nation_json(row):
 b=json.loads(row["buildings"]); tech=json.loads(row["technologies"])
 upkeep=sum(v for k,v in b.items())*2+int(row["army"])*1
 daily_income=sum(b.get(k,0)*v.get("daily_income",0) for k,v in BUILDINGS.items())
 return {"gold":row["gold"],"food":row["food"],"energy":row["energy"],"research":row["research"],
  "buildings":b,"technologies":tech,"army":row["army"],"upkeep_per_hour":upkeep,"daily_income":daily_income,"income_per_5_seconds":daily_income/17280}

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
   db.execute("INSERT INTO national_profiles(world_id,telegram_id) VALUES(?,?)",(world_id,uid))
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
  profile=db.execute("SELECT * FROM national_profiles WHERE world_id=? AND telegram_id=?",(world_id,uid)).fetchone()
  season=db.execute("SELECT * FROM seasons WHERE world_id=?",(world_id,)).fetchone()
  treaties=db.execute("""SELECT t.*,c.country_name FROM treaties t JOIN claims c
   ON c.world_id=t.world_id AND c.telegram_id=CASE WHEN t.from_id=? THEN t.to_id ELSE t.from_id END
   WHERE t.world_id=? AND (t.from_id=? OR t.to_id=?) ORDER BY t.id DESC""",(uid,world_id,uid,uid)).fetchall()
  events=db.execute("SELECT message,created_at FROM events WHERE world_id=? AND telegram_id=? ORDER BY id DESC LIMIT 8",(world_id,uid)).fetchall()
 return {"country":dict(c),"nation":nation_json(r),"score":score(r),"season":{"number":season["season_no"],"ends_at":season["started_at"]+SEASON_SECONDS},
  "treaties":[dict(t) for t in treaties],"events":[dict(e) for e in events],"profile":dict(profile),"buildings_catalog":BUILDINGS,"tech_catalog":TECHS}

@app.post("/api/world/{world_id}/policy/tax/{tax_rate}")
def set_tax_policy(world_id:str,tax_rate:int,x_telegram_init_data:str=Header(default="")):
 p=player_from_header(x_telegram_init_data); world_ok(world_id); uid=int(p["id"])
 if tax_rate not in (5,8,10,12,15,18,20): raise HTTPException(400,"نرخ مالیات انتخابی معتبر نیست.")
 with db_connection() as db:
  tick(db,world_id,uid)
  db.execute("UPDATE national_profiles SET tax_rate=? WHERE world_id=? AND telegram_id=?",(tax_rate,world_id,uid))
  db.execute("INSERT INTO events(world_id,telegram_id,message,created_at) VALUES(?,?,?,?)",(world_id,uid,"نرخ مالیات کشور به "+str(tax_rate)+" درصد تغییر کرد.",int(time.time())))
  db.commit()
 return {"ok":True,"tax_rate":tax_rate}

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

HTML_PAGE = r"""<!doctype html>
<html lang="fa" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#090611"><title>World of Nations</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<script src="https://unpkg.com/globe.gl"></script>
<style>
:root{--bg:#090611;--panel:#1b102c;--panel2:#241538;--line:#493663;--purple:#9a5be8;--lav:#d2b7ff;--cyan:#4bd7dc;--green:#55d6a0;--muted:#b7a9c9;--gold:#e8c66b}
*{box-sizing:border-box}body{margin:0;background:radial-gradient(ellipse at 50% 0%,#211333 0,#0b0712 42%,#07050c 100%);color:#f8f2ff;font-family:Tahoma,Arial,sans-serif;padding:0 0 calc(92px + env(safe-area-inset-bottom));min-height:100vh}
button{font:inherit;color:#fff;border:1px solid var(--line);border-radius:14px;padding:10px 13px;background:linear-gradient(145deg,#39204f,#21142f);cursor:pointer}button:disabled{opacity:.38}
header{position:sticky;top:0;z-index:10;background:#0b0713ed;backdrop-filter:blur(16px);border-bottom:1px solid #342444;padding:13px 15px 12px}
.brand{display:flex;align-items:center;justify-content:space-between;gap:10px}.brand strong{font-size:19px;letter-spacing:.2px}.brand small{display:block;color:var(--muted);font-size:10px;margin-top:4px}
.topstats{display:grid;grid-template-columns:1fr 1.15fr 1fr;gap:8px;margin-top:13px}.topbox{background:#1b102c;border:1px solid #493663;border-radius:17px;padding:9px 7px;text-align:center;min-width:0}.topbox span{display:block;color:#bba9d0;font-size:10px}.topbox b{display:block;font-size:17px;color:#e3c9ff;margin-top:4px}
main{max-width:780px;margin:0 auto;padding:12px 12px 22px}.page{display:none}.page.active{display:block}
.card{background:linear-gradient(145deg,rgba(43,27,62,.96),rgba(22,14,34,.97));border:1px solid #4a3761;border-radius:22px;padding:15px;margin:11px 0;box-shadow:0 10px 28px #0005,inset 0 1px #ffffff0b}
h2{font-size:17px;margin:3px 0 12px}h3{font-size:15px;margin:4px 0 9px}.muted{color:var(--muted);font-size:12px;line-height:1.9}.small{font-size:11px;color:var(--muted)}.purple{color:var(--lav)}.green{color:var(--green)}
.hero{display:grid;grid-template-columns:1fr 1fr;gap:10px}.hero-card{min-height:126px;border-radius:20px;padding:14px;display:flex;flex-direction:column;justify-content:flex-end;position:relative;overflow:hidden;border:1px solid #70528d;background:linear-gradient(145deg,#392354,#151020)}.hero-card:before{content:"";position:absolute;inset:0;background:radial-gradient(circle at 20% 20%,#b07aff55,transparent 55%)}.hero-card>*{position:relative}.hero-card .emoji{font-size:27px;margin-bottom:auto}.hero-card b{font-size:15px}.hero-card span{font-size:11px;color:#d0c1df;margin-top:5px}
.stats{display:grid;grid-template-columns:repeat(2,1fr);gap:8px}.stat{padding:12px;border:1px solid #493663;border-radius:15px;background:#160e24}.stat span{font-size:11px;color:var(--muted);display:block}.stat b{font-size:18px;display:block;margin-top:6px}
.rowline{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:11px 0;border-bottom:1px solid #ffffff12}.rowline:last-child{border:0}.action{display:flex;align-items:center;justify-content:space-between;gap:9px;background:#160e24;border:1px solid #3c2b50;border-radius:15px;padding:11px;margin:9px 0}.action button{white-space:nowrap;background:linear-gradient(135deg,#9b56e7,#6034a4);border:0}
.tabs{display:flex;gap:7px;overflow-x:auto;padding:4px 0 10px;scrollbar-width:none}.tabs button{white-space:nowrap;font-size:12px;padding:9px 13px;background:#1a1028}.tabs button.active{background:linear-gradient(135deg,#a35bec,#6032a0);box-shadow:0 0 18px #9a5be855}
#globeWrap{height:min(67vh,540px);min-height:360px;position:relative;border-radius:24px;overflow:hidden;border:1px solid #493663;background:radial-gradient(circle,#173d5c,#080b19 70%);margin-top:12px}
#globeViz{width:100%;height:100%}#globeViz canvas{display:block}.maphud{position:absolute;inset:12px 10px auto;display:flex;justify-content:space-between;pointer-events:none}.maphud span{background:#100a1dcc;border:1px solid #76569a;border-radius:13px;padding:8px 10px;font-size:11px;backdrop-filter:blur(8px)}
.mapbottom{position:absolute;bottom:12px;right:12px;left:12px;display:flex;justify-content:space-between;align-items:end;pointer-events:none}.mapbottom button{pointer-events:auto;background:#170f27dd;border-color:#7958a0}
.countrygrid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px}.countrybtn{text-align:right;background:#20142f;border:1px solid #493663}.countrybtn.taken{opacity:.5}.countrybtn.mine{border-color:#4bc69a;background:#143a33}
.notice{background:#1b102b;border:1px solid #60447c;border-radius:14px;padding:12px;white-space:pre-wrap;line-height:1.8;margin:10px 0;font-size:12px}.hidden{display:none!important}
.bottomnav{position:fixed;z-index:20;bottom:0;left:0;right:0;padding:7px 10px calc(7px + env(safe-area-inset-bottom));background:#130b20eF;backdrop-filter:blur(18px);border-top:1px solid #4b3764}.navinner{max-width:780px;margin:auto;display:grid;grid-template-columns:repeat(5,1fr);gap:5px}.navbtn{border:0;background:transparent;color:#a99ab9;padding:7px 2px;border-radius:14px;font-size:10px}.navbtn .ico{font-size:21px;display:block;margin-bottom:4px}.navbtn.active{background:linear-gradient(145deg,#38234f,#211331);color:#ead8ff;box-shadow:inset 0 0 0 1px #76569a}
.badge{font-size:10px;color:#d6c1f3;border:1px solid #5b4671;border-radius:99px;padding:4px 8px}.bar{height:7px;background:#3a2a4b;border-radius:10px;overflow:hidden;margin-top:8px}.bar i{display:block;height:100%;background:linear-gradient(90deg,#6e4ac0,#57d5a4);border-radius:10px}
@media(min-width:650px){main{padding-top:18px}.hero{grid-template-columns:repeat(3,1fr)}.stats{grid-template-columns:repeat(3,1fr)}.countrygrid{grid-template-columns:repeat(3,1fr)}}
</style></head><body>
<header><div class="brand"><div><strong>🌐 World of Nations</strong><small>ساختن یک قدرت، از انتخاب یک کشور آغاز می‌شود</small></div><span class="badge" id="worldBadge">جهان اول</span></div>
<div class="topstats"><div class="topbox"><span>تنش جهانی</span><b>متعادل</b></div><div class="topbox"><span>فصل جاری</span><b id="seasonTop">—</b></div><div class="topbox"><span>امتیاز کشور</span><b id="scoreTop">—</b></div></div></header>
<main>
<div id="notice" class="notice">در حال بررسی ورود تلگرام…</div>
<section id="page-map" class="page active">
<div class="card"><div class="rowline"><div><h2>نقشهٔ جهان</h2><div class="muted">برای مشاهدهٔ اطلاعات کشورها، نشانگرها را انتخاب کن.</div></div><span class="badge">نمای سه‌بعدی</span></div>
<div id="globeWrap"><div id="globeViz"></div><div class="maphud"><span>🌍 نقشهٔ سیاسی جهان</span><span id="mapWorldName">جهان اول</span></div><div class="mapbottom"><button id="zoomOut">−</button><button id="zoomIn">＋</button></div></div></div>
<div class="card"><h3>انتخاب کشور</h3><div class="muted">کشور آزاد را انتخاب کن. هر کشور در هر جهان فقط یک مالک دارد.</div><div id="countries" class="countrygrid"></div></div>
</section>
<section id="page-home" class="page">
<div class="card"><div class="rowline"><div><h2 id="homeCountry">کشور من</h2><div class="muted">نمای کلی وضعیت و پیشرفت کشور</div></div><span class="badge" id="homeSeason">فصل —</span></div><div class="stats" id="stats"></div><div class="rowline"><span class="muted">امتیاز کل</span><b class="purple" id="score">—</b></div></div>
<div class="hero">
<div class="hero-card" data-go="economy"><div class="emoji">📈</div><b>اقتصاد ملی</b><span>درآمد، منابع و سرمایه‌گذاری</span></div>
<div class="hero-card" data-go="buildings"><div class="emoji">🏭</div><b>ساخت‌وساز</b><span>توسعهٔ زیرساخت‌های کشور</span></div>
<div class="hero-card" data-go="diplomacy"><div class="emoji">🤝</div><b>دیپلماسی</b><span>تجارت و پیمان همکاری</span></div>
<div class="hero-card" data-go="tech"><div class="emoji">🔬</div><b>پژوهش</b><span>دانش و فناوری</span></div>
<div class="hero-card" data-go="rank"><div class="emoji">🏆</div><b>رتبه‌بندی</b><span>جایگاه در جهان</span></div>
<div class="hero-card" data-go="army"><div class="emoji">🛡️</div><b>دفاع ملی</b><span>مدیریت توان دفاعی</span></div>
</div><div class="card"><h3>گزارش‌های اخیر</h3><div id="events" class="muted">هنوز گزارشی ثبت نشده است.</div></div>
</section>
<section id="page-country" class="page"><div class="card"><h2>اطلاعات کشور</h2><div class="rowline"><b id="countryTitle">کشور</b><span class="badge">عضو جهان</span></div><div class="stats" id="countryStats"></div></div><div class="card"><h3>جامعه و کیفیت زندگی</h3><div class="stats" id="profileStats"></div><p class="muted">جمعیت، رضایت عمومی و آموزش با سیاست‌های کشور و گذر زمان تغییر می‌کنند.</p></div><div class="card"><h3>سیاست مالیاتی</h3><p class="muted">مالیات بیشتر درآمد خزانه را بالا می‌برد، اما نرخ‌های بالا به‌مرور رضایت عمومی را کاهش می‌دهند. مالیات کمتر رضایت را تقویت می‌کند.</p><div id="taxPolicy"></div></div><div class="card"><h3>شاخص‌های ملی</h3><div id="indicators"></div></div></section>
<section id="page-economy" class="page"><div class="card"><h2>اقتصاد و سرمایه‌گذاری</h2><p class="muted">درآمد ساختمان‌های اقتصادی به‌صورت خودکار و با به‌روزرسانی هر ۵ ثانیه به خزانه واریز می‌شود.</p><div class="stats" id="economyStats"></div><div class="rowline"><span>درآمد روزانهٔ ساختمان‌ها</span><b class="green" id="dailyIncome">۰</b></div><div class="rowline"><span>پرداخت تقریبی هر ۵ ثانیه</span><b class="purple" id="fiveSecIncome">۰</b></div></div><div class="card"><h3>بخش‌های اقتصادی</h3><div class="hero"><div class="hero-card"><div class="emoji">🌾</div><b>کشاورزی</b><span>تولید و ذخیرهٔ غذا</span></div><div class="hero-card"><div class="emoji">🏗️</div><b>صنعت</b><span>درآمد و توسعهٔ تولید</span></div><div class="hero-card"><div class="emoji">⚡</div><b>انرژی</b><span>زیرساخت انرژی</span></div></div></div></section>
<section id="page-buildings" class="page"><div class="card"><h2>ساخت‌وساز ملی</h2><div id="buildingList"></div></div></section>
<section id="page-tech" class="page"><div class="card"><h2>پژوهش و فناوری</h2><div id="techList"></div></div></section>
<section id="page-army" class="page"><div class="card"><h2>دفاع ملی</h2><p class="muted">توان دفاعی در این نسخه به‌شکل شاخص مدیریتی و انتزاعی نمایش داده می‌شود.</p><div id="armyList"></div></div></section>
<section id="page-diplomacy" class="page"><div class="card"><h2>دیپلماسی و همکاری</h2><div id="diplomacyList"></div></div></section>
<section id="page-rank" class="page"><div class="card"><h2>رتبه‌بندی جهان</h2><div id="rankList"></div></div></section>
<section id="page-comms" class="page"><div class="card"><h2>ارتباطات</h2><p class="muted">گزارش‌ها و پیشنهادهای دیپلماتیک کشور در این بخش نمایش داده می‌شوند.</p><div id="commsList"></div></div></section>
<section id="page-store" class="page"><div class="card"><h2>فروشگاه</h2><p class="muted">در نسخهٔ فعلی، پیشرفت بازی بر پایهٔ فعالیت و مدیریت منابع است؛ خرید پولی یا پرداخت درون‌برنامه‌ای فعال نیست.</p><div class="hero-card"><div class="emoji">🎁</div><b>پاداش‌های فصل</b><span>رقابت رایگان و مبتنی بر امتیاز</span></div></div></section>
</main>
<nav class="bottomnav"><div class="navinner">
<button class="navbtn" data-page="comms"><span class="ico">✉</span>ارتباطات</button>
<button class="navbtn active" data-page="map"><span class="ico">🌐</span>نقشه جهان</button>
<button class="navbtn" data-page="home"><span class="ico">⌂</span>خانه</button>
<button class="navbtn" data-page="country"><span class="ico">🏛</span>کشور</button>
<button class="navbtn" data-page="store"><span class="ico">▣</span>فروشگاه</button>
</div></nav>
<script>
(()=>{const tg=window.Telegram?.WebApp,initData=tg?.initData||'';const $=id=>document.getElementById(id);let boot=null,world='world-1',state=null,globe=null,tab='map',countryData=[];
const coords={IR:[53,32],TR:[35,39],SA:[45,24],IQ:[44,33],AF:[67,33],PK:[69,30],IN:[78,22],CN:[104,35],JP:[138,37],KR:[127,36],RU:[90,60],UA:[32,49],DE:[10,51],FR:[2,46],GB:[-3,55],IT:[12,42],ES:[-4,40],NL:[5,52],SE:[15,62],NO:[10,62],US:[-98,39],CA:[-106,56],MX:[-102,23],BR:[-51,-10],AR:[-64,-35],EG:[30,27],ZA:[24,-29],NG:[8,9],AU:[134,-25],ID:[117,-2]};
const msg=s=>{ $('notice').textContent=s;$('notice').classList.remove('hidden')};
async function api(path,method='GET'){const r=await fetch(path,{method,headers:{'X-Telegram-Init-Data':initData,'Content-Type':'application/json'}});let d={};try{d=await r.json()}catch{}if(!r.ok)throw Error(d.detail||'خطا در ارتباط با سرور');return d}
const money=n=>Number(n||0).toLocaleString('fa-IR');
function button(label,fn,disabled=false){const b=document.createElement('button');b.textContent=label;b.disabled=disabled;b.onclick=async()=>{try{await fn()}catch(e){msg(e.message)}};return b}
function nav(page){tab=page;document.querySelectorAll('.page').forEach(x=>x.classList.toggle('active',x.id==='page-'+page));document.querySelectorAll('.navbtn').forEach(x=>x.classList.toggle('active',x.dataset.page===page));if(page==='map'&&globe)requestAnimationFrame(()=>{const w=$('globeWrap');globe.width(w.clientWidth);globe.height(w.clientHeight)})}
document.querySelectorAll('.navbtn').forEach(b=>b.onclick=()=>nav(b.dataset.page));
document.querySelectorAll('[data-go]').forEach(x=>x.onclick=()=>nav(x.dataset.go));
const countryFlags={IR:'🇮🇷',TR:'🇹🇷',SA:'🇸🇦',IQ:'🇮🇶',AF:'🇦🇫',PK:'🇵🇰',IN:'🇮🇳',CN:'🇨🇳',JP:'🇯🇵',KR:'🇰🇷',RU:'🇷🇺',UA:'🇺🇦',DE:'🇩🇪',FR:'🇫🇷',GB:'🇬🇧',IT:'🇮🇹',ES:'🇪🇸',NL:'🇳🇱',SE:'🇸🇪',NO:'🇳🇴',US:'🇺🇸',CA:'🇨🇦',MX:'🇲🇽',BR:'🇧🇷',AR:'🇦🇷',EG:'🇪🇬',ZA:'🇿🇦',NG:'🇳🇬',AU:'🇦🇺',ID:'🇮🇩'};
const capitals=[['تهران','IR',51.39,35.69],['استانبول','TR',28.97,41.01],['ریاض','SA',46.72,24.71],['بغداد','IQ',44.36,33.31],['کابل','AF',69.17,34.53],['اسلام‌آباد','PK',73.06,33.69],['دهلی نو','IN',77.21,28.61],['پکن','CN',116.40,39.90],['توکیو','JP',139.69,35.68],['سئول','KR',126.98,37.57],['مسکو','RU',37.62,55.75],['کی‌یف','UA',30.52,50.45],['برلین','DE',13.40,52.52],['پاریس','FR',2.35,48.86],['لندن','GB',-.12,51.51],['رم','IT',12.50,41.90],['مادرید','ES',-3.70,40.42],['آمستردام','NL',4.90,52.37],['استکهلم','SE',18.07,59.33],['اسلو','NO',10.75,59.91],['واشینگتن','US',-77.04,38.91],['اتاوا','CA',-75.70,45.42],['مکزیکوسیتی','MX',-99.13,19.43],['برازیلیا','BR',-47.88,-15.79],['بوئنوس‌آیرس','AR',-58.38,-34.60],['قاهره','EG',31.24,30.04],['پرتوریا','ZA',28.19,-25.75],['ابوجا','NG',7.49,9.06],['کانبرا','AU',149.13,-35.28],['جاکارتا','ID',106.85,-6.21]];
function renderGlobe(){if(!window.Globe)return;const w=$('globeWrap');globe=Globe()($('globeViz')).width(w.clientWidth).height(w.clientHeight).backgroundColor('rgba(0,0,0,0)').globeImageUrl('https://unpkg.com/three-globe/example/img/earth-blue-marble.jpg').bumpImageUrl('https://unpkg.com/three-globe/example/img/earth-topology.png').showAtmosphere(true).atmosphereColor('#7e55c9').atmosphereAltitude(.18).pointsData(countryData.map(c=>{const p=coords[c.code]||[0,0];return {...c,lng:p[0],lat:p[1],altitude:.015,radius:c.mine?.48:.32,color:c.mine?'#65e4b2':c.taken?'#ef9b78':'#c4a4ff'}})).pointLat('lat').pointLng('lng').pointAltitude('altitude').pointRadius('radius').pointColor('color').pointResolution(12).pointLabel(d=>(countryFlags[d.code]||'🏳️')+' '+d.name+(d.mine?' · کشور شما':d.taken?' · انتخاب‌شده':' · آزاد')).onPointClick(d=>showCountry(d));globe.controls().autoRotate=false;globe.controls().enableZoom=true;globe.pointOfView({lat:20,lng:15,altitude:2.25},0);
fetch('https://raw.githubusercontent.com/datasets/geo-countries/master/data/countries.geojson').then(r=>r.json()).then(fc=>{if(globe)globe.polygonsData(fc.features).polygonCapColor(()=> 'rgba(25,18,48,0.10)').polygonSideColor(()=> 'rgba(126,85,201,0.10)').polygonStrokeColor(()=> '#c9b8ef').polygonAltitude(.002)}).catch(()=>msg('دریافت مرز کشورها ممکن نشد؛ اتصال اینترنت نقشه را بررسی کن.'));
const countryNames=countryData.map(c=>{const p=coords[c.code]||[0,0];return {name:(countryFlags[c.code]||'🏳️')+' '+c.name,lng:p[0],lat:p[1],altitude:.025,kind:'country'}});const cityNames=capitals.map(c=>({name:'• '+c[0],code:c[1],lng:c[2],lat:c[3],altitude:.012,kind:'city'}));
globe.htmlElementsData([...countryNames,...cityNames])
  .htmlLat('lat').htmlLng('lng').htmlAltitude('altitude')
  .htmlElement(d=>{
    const el=document.createElement('div');
    el.textContent=d.name;
    el.dir='rtl';
    el.style.cssText='font-family:Tahoma,Arial,sans-serif;white-space:nowrap;font-weight:700;pointer-events:none;transform:translate(-50%,-50%);text-shadow:0 1px 4px #000,0 0 7px #000;color:'+(d.kind==='country'?'#fff0c8':'#ffffff')+';font-size:'+(d.kind==='country'?'13px':'11px')+';';
    return el;
  });
}
function showCountry(c){const cities=capitals.filter(x=>x[1]===c.code).map(x=>x[0]).join('، ');const text=(countryFlags[c.code]||'🏳️')+' '+c.name+(c.mine?' متعلق به شماست.':c.taken?' قبلاً انتخاب شده است.':' آزاد است.')+(cities?' شهر اصلی: '+cities:'');msg(text);}
async function loadCountries(){const d=await api('/api/world/'+world+'/countries');countryData=d.countries;$('countries').innerHTML='';d.countries.forEach(c=>{const b=button(c.name+(c.mine?' · کشور من':c.taken?' · گرفته‌شده':' · آزاد'),async()=>{if(c.taken)return; if(!confirm('کشور '+c.name+' را انتخاب می‌کنی؟'))return;await api('/api/world/'+world+'/claim/'+c.code,'POST');await openDashboard()});b.className='countrybtn'+(c.taken?' taken':'')+(c.mine?' mine':'');$('countries').append(b)});if(globe){globe.pointsData(countryData.map(c=>{const p=coords[c.code]||[0,0];return {...c,lng:p[0],lat:p[1],altitude:.015,radius:c.mine?.48:.32,color:c.mine?'#65e4b2':c.taken?'#ef9b78':'#c4a4ff'}}))}else renderGlobe()}
async function refresh(loadMap=true){state=await api('/api/world/'+world+'/state');const n=state.nation;$('score').textContent=money(state.score);$('scoreTop').textContent=money(state.score);$('seasonTop').textContent=money(state.season.number);$('homeSeason').textContent='فصل '+money(state.season.number);$('homeCountry').textContent=state.country.country_name;$('countryTitle').textContent=state.country.country_name;$('worldBadge').textContent=boot.worlds.find(x=>x.id===world)?.name||'جهان';$('mapWorldName').textContent=$('worldBadge').textContent;
$('dailyIncome').textContent=money(n.daily_income);$('fiveSecIncome').textContent=Number(n.income_per_5_seconds||0).toLocaleString('fa-IR',{maximumFractionDigits:2});
const stats=[['💰 طلا',n.gold],['🌾 غذا',n.food],['⚡ انرژی',n.energy],['🔬 دانش',n.research],['🛡️ توان دفاعی',n.army],['🏗️ ساختمان',Object.values(n.buildings).reduce((a,b)=>a+b,0)]];
for(const id of ['stats','countryStats','economyStats']){$(id).innerHTML='';stats.slice(0,id==='stats'?6:id==='countryStats'?4:4).forEach(s=>{const d=document.createElement('div');d.className='stat';d.innerHTML='<span>'+s[0]+'</span><b>'+money(s[1])+'</b>';$ (id).append(d)})}
$('indicators').innerHTML='';[['اقتصاد',Math.min(100,n.gold/30)],['توسعه',Math.min(100,Object.values(n.buildings).reduce((a,b)=>a+b,0)*15)],['فناوری',Math.min(100,n.technologies.length*25)],['منابع',Math.min(100,(n.food+n.energy)/30)],['ثبات',Math.max(0,100-n.upkeep_per_hour/5)]].forEach(([name,val])=>{const d=document.createElement('div');d.innerHTML='<div class="rowline"><span>'+name+'</span><b>'+Math.round(val)+'٪</b></div><div class="bar"><i style="width:'+Math.max(0,Math.min(100,val))+'%"></i></div>';$('indicators').append(d)});
$('events').innerHTML='';(state.events||[]).forEach(e=>{const d=document.createElement('div');d.className='rowline';d.textContent=e.message;$('events').append(d)});if(!state.events.length)$('events').textContent='هنوز گزارشی ثبت نشده است.';
renderActions();if(loadMap)await loadCountries()}
function row(title,desc,action){const d=document.createElement('div');d.className='action';const t=document.createElement('div');t.innerHTML='<b>'+title+'</b><div class="small">'+desc+'</div>';d.append(t,action);return d}
function renderActions(){const n=state.nation;const p=state.profile;$('profileStats').innerHTML='';[['👥 جمعیت',money(p.population)],['😊 رضایت عمومی',money(p.happiness)+'٪'],['📚 آموزش',money(p.education)+'٪'],['🏙️ زیرساخت',money(p.infrastructure)+'٪']].forEach(([k,v])=>{const d=document.createElement('div');d.className='stat';d.innerHTML='<span>'+k+'</span><b>'+v+'</b>';$('profileStats').append(d)});$('taxPolicy').innerHTML='';[5,8,10,12,15,18,20].forEach(rate=>{$('taxPolicy').append(row('مالیات '+rate+'٪',rate===p.tax_rate?'نرخ فعلی کشور':'درآمد و رضایت عمومی را تغییر می‌دهد',button(rate===p.tax_rate?'فعال':'انتخاب',async()=>{await api('/api/world/'+world+'/policy/tax/'+rate,'POST');await refresh(false)},rate===p.tax_rate))});$('buildingList').innerHTML='';Object.entries(state.buildings_catalog).forEach(([k,v])=>$('buildingList').append(row(v.name,'هزینه '+money(v.cost)+' طلا · '+v.desc+' · تعداد: '+money(n.buildings[k]||0),button('ساخت',async()=>{await api('/api/world/'+world+'/build/'+k,'POST');await refresh()}))));
$('techList').innerHTML='';Object.entries(state.tech_catalog).forEach(([k,v])=>{const done=n.technologies.includes(k);$('techList').append(row(v.name,v.desc+' · '+money(v.cost)+' دانش',button(done?'تکمیل‌شده':'پژوهش',async()=>{await api('/api/world/'+world+'/research/'+k,'POST');await refresh()},done)))});
$('armyList').innerHTML='';[1,5,10].forEach(a=>$('armyList').append(row('توسعهٔ شاخص دفاعی','هزینه '+money(a*35)+' طلا و '+money(a*10)+' غذا',button('افزودن '+a,async()=>{await api('/api/world/'+world+'/army/'+a,'POST');await refresh()}))));
$('diplomacyList').innerHTML='';$('commsList').innerHTML='';$('rankList').innerHTML='';}
async function loadDiplomacy(){const d=await api('/api/world/'+world+'/diplomacy');$('diplomacyList').innerHTML='';d.countries.forEach(c=>$('diplomacyList').append(row(c.name,'کشور مستقل',button('پیشنهاد همکاری',async()=>{await api('/api/world/'+world+'/diplomacy/'+c.id+'/pact','POST');msg('پیشنهاد همکاری ارسال شد.')}))));d.treaties.forEach(t=>$('diplomacyList').append(row(t.country_name||'توافق','وضعیت: '+t.status,button(t.status==='pending'&&t.to_id===boot.player.id?'پذیرفتن':'جزئیات',async()=>{if(t.status==='pending'&&t.to_id===boot.player.id){await api('/api/world/'+world+'/diplomacy/accept/'+t.id,'POST');await loadDiplomacy()}} ,!(t.status==='pending'&&t.to_id===boot.player.id)))));$('commsList').innerHTML=$('diplomacyList').innerHTML}
async function loadRank(){const d=await api('/api/world/'+world+'/leaderboard');$('rankList').innerHTML='';d.leaderboard.forEach((x,i)=>$('rankList').append(row((i+1)+'. '+x.country,money(x.score)+' امتیاز',document.createElement('span'))))}
async function openDashboard(){ $('notice').classList.add('hidden');nav('home');await refresh();await loadDiplomacy();await loadRank()}
async function start(){if(tg){tg.ready();tg.expand()}if(!initData){msg('بازی را از دکمهٔ منوی ربات تلگرام باز کن.');return}try{boot=await api('/api/bootstrap');if(boot.my_claims.length){world=boot.my_claims[0].world_id;await openDashboard()}else{world='world-1';nav('map');await loadCountries()}}catch(e){msg(e.message)}}
$('zoomIn').onclick=()=>globe&&globe.pointOfView({altitude:Math.max(.8,globe.pointOfView().altitude*.8)},500);$('zoomOut').onclick=()=>globe&&globe.pointOfView({altitude:Math.min(4,globe.pointOfView().altitude*1.2)},500);
start();setInterval(()=>{if(boot&&state)refresh(false).catch(()=>{})},5000);
})();
</script></body></html>"""