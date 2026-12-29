import os
from fastapi import FastAPI
from fastapi.responses import HTMLResponse

app = FastAPI(title="World of Nations")

@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <!doctype html>
    <html lang="fa" dir="rtl">
    <head>
      <meta charset="utf-8">
      <meta name="viewport" content="width=device-width, initial-scale=1">
      <title>World of Nations</title>
      <style>
        body{font-family:Tahoma,Arial;background:#101827;color:#f4f6fb;margin:0;padding:22px}
        .wrap{max-width:760px;margin:auto}
        .card{background:#1b2940;border:1px solid #35445f;border-radius:16px;padding:18px;margin:14px 0}
        h1{color:#9dc4ff} button{background:#3678d4;color:white;border:0;border-radius:10px;padding:12px 18px;font-size:16px}
        .muted{color:#bdc8d8;line-height:1.9}
      </style>
    </head>
    <body><div class="wrap">
      <h1>🌍 World of Nations</h1>
      <p class="muted">نسخهٔ آزمایشی بازی راه‌اندازی شده است.</p>
      <div class="card"><h2>انتخاب جهان</h2><p>جهان اول · جهان دوم · جهان سوم</p><p class="muted">در نسخهٔ بعدی، انتخاب جهان و ثبت کشورها به پایگاه داده متصل می‌شود.</p></div>
      <div class="card"><h2>کشور من</h2><p>هنوز کشوری انتخاب نشده است.</p><button onclick="alert('بخش انتخاب کشور در نسخهٔ بعدی فعال می‌شود.')">انتخاب کشور</button></div>
      <div class="card"><h2>ویژگی‌های در حال توسعه</h2><p class="muted">اقتصاد · فناوری · ارتش · دیپلماسی · رتبه‌بندی فصل ۲۸ روزه</p></div>
    </div></body></html>
    """

@app.get("/health")
def health():
    return {"status": "ok", "game": "World of Nations"}
