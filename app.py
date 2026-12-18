import io, math, re
from datetime import datetime, timedelta
from typing import List
from fastapi import FastAPI, File, UploadFile, Form, HTTPException
from fastapi.responses import HTMLResponse
import openpyxl

app = FastAPI()
AHT_SECONDS, TARGET_SL, TARGET_TIME, INTERVAL_SEC = 600, 0.80, 20, 3600

def erlang_c(agents: int, intensity: float) -> float:
    if agents <= intensity: return 1.0
    s = sum((intensity ** k) / math.factorial(k) for k in range(agents))
    t = ((intensity ** agents) / math.factorial(agents)) * (agents / (agents - intensity))
    return t / (s + t)

def calculate_agents(calls: float) -> int:
    if not calls or calls <= 0: return 1
    intensity = (calls * AHT_SECONDS) / INTERVAL_SEC
    agents = max(1, math.ceil(intensity))
    while True:
        ec = erlang_c(agents, intensity)
        if 1.0 - ec * math.exp(-(agents - intensity) * (TARGET_TIME / AHT_SECONDS)) >= TARGET_SL:
            return agents
        agents += 1

def get_source_date(dt: datetime) -> datetime:
    wd = dt.weekday()
    if wd == 0: return dt - timedelta(days=3)
    if wd in (5, 6): return dt - timedelta(days=7)
    return dt - timedelta(days=1)

def render_table(title: str, rows: list) -> str:
    hours = "".join(f"<th>{h:02d}:00</th>" for h in range(24))
    body = ""
    for label, values, is_plan in rows:
        tr_class = ' class="plan-row"' if is_plan else ""
        cells = "".join(
            f"<td>{int(v) if isinstance(v, float) and v.is_integer() else round(v, 1)}</td>" 
            for v in values
        )
        body += f"<tr{tr_class}><td class='row-title'>{label}</td>{cells}</tr>"
    return f"""
    <div class="table-block">
        <h3>{title}</h3>
        <div class="table-wrap">
            <table>
                <thead><tr><th>Показатель</th>{hours}</tr></thead>
                <tbody>{body}</tbody>
            </table>
        </div>
    </div>
    """

@app.get("/", response_class=HTMLResponse)
async def index():
    return """<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Расчет нагрузки</title>
    <style>
        body{font-family:Arial,sans-serif;max-width:600px;margin:40px auto;padding:20px;background:#f4f6f9}
        .card{background:#fff;padding:30px;border-radius:10px;box-shadow:0 4px 12px rgba(0,0,0,.08)}
        .fg{margin-bottom:20px} label{display:block;font-weight:bold;margin-bottom:6px}
        input[type="date"]{padding:10px;width:100%;box-sizing:border-box;border:1px solid #ccc;border-radius:6px}
        .dz{border:2px dashed #0056b3;border-radius:8px;padding:22px;text-align:center;background:#f8fbff;cursor:pointer}
        .dz.dragover{background:#e6f0ff;border-color:#003d82} .dz input{display:none}
        .fl{margin-top:8px;font-size:13px;color:#0056b3;font-weight:bold}
        button{padding:12px;width:100%;background:#0056b3;color:#fff;border:none;border-radius:6px;cursor:pointer;font-size:16px;font-weight:bold}
        button:hover{background:#004494}
    </style></head><body><div class="card"><h2>Калькулятор плановой нагрузки</h2>
    <form action="/calculate" method="post" enctype="multipart/form-data">
        <div class="fg"><label>1. Дата плана:</label><input type="date" name="target_date" required></div>
        <div class="fg"><label>2. 3 файла со звонками (лист «Звонки»):</label>
            <div class="dz" id="z2"><div>Перетащите 3 файла или <b>нажмите для выбора</b></div>
            <input type="file" name="calls_files" id="i2" accept=".xlsx" multiple required><div class="fl" id="l2"></div></div></div>
        <button type="submit">Рассчитать нагрузку</button>
    </form></div><script>
        function dz(z,i,l){
            const Z=document.getElementById(z),I=document.getElementById(i),L=document.getElementById(l);
            const up=f=>L.textContent=f.length?'Выбрано: '+Array.from(f).map(x=>x.name).join(', '):'';
            Z.onclick=()=>I.click(); I.onchange=()=>up(I.files);
            Z.ondragover=e=>{e.preventDefault();Z.classList.add('dragover')};
            Z.ondragleave=()=>Z.classList.remove('dragover');
            Z.ondrop=e=>{e.preventDefault();Z.classList.remove('dragover');if(e.dataTransfer.files.length){I.files=e.dataTransfer.files;up(I.files)}};
        } dz('z2','i2','l2');
    </script></body></html>"""

@app.post("/calculate", response_class=HTMLResponse)
async def calculate(target_date: str = Form(...), calls_files: List[UploadFile] = File(...)):
    if len(calls_files) != 3:
        raise HTTPException(400, "Нужно загрузить ровно 3 файла.")
    
    dt_t = datetime.strptime(target_date, "%Y-%m-%d")
    dt_s = get_source_date(dt_t)
    t_str, s_str, s_day = dt_t.strftime("%d.%m"), dt_s.strftime("%d.%m"), dt_s.day
    lines = {"Общая линия": None, "Как отправить ЭТРН": None, "Первоначальная настройка": None}

    for f in calls_files:
        wb = openpyxl.load_workbook(io.BytesIO(await f.read()), data_only=True)
        ws = next((wb[n] for n in wb.sheetnames if "звонки" in n.lower()), None)
        if not ws:
            raise HTTPException(400, f"В {f.filename} нет листа «Звонки».")
        
        line = None
        for r in range(1, 8):
            for c in range(1, 15):
                v = str(ws.cell(r, c).value or "").lower()
                if "1-я линия" in v or "saby tms" in v or "общая линия" in v: line = "Общая линия"
                elif "этрн" in v: line = "Как отправить ЭТРН"
                elif "первоначальная настройка" in v: line = "Первоначальная настройка"
        if not line:
            raise HTTPException(400, f"В {f.filename} не определена линия.")
            
        t_row = None
        for r in range(8, ws.max_row + 1):
            m = re.match(r"^(\d{1,2})(?:\s|$)", str(ws.cell(r, 1).value or "").strip())
            if m and int(m.group(1)) == s_day:
                t_row = r
                break
        if not t_row:
            raise HTTPException(400, f"В {f.filename} не найдена строка за {s_str}.")
            
        lines[line] = [float(ws.cell(t_row, c).value or 0) for c in range(2, 26)]

    if any(v is None for v in lines.values()):
        raise HTTPException(400, "Загружены файлы не для всех трех линий.")

    tot = [sum(x) for x in zip(lines["Общая линия"], lines["Первоначальная настройка"], lines["Как отправить ЭТРН"])]

    tables_html = ""
    for line_name in ["Общая линия", "Первоначальная настройка", "Как отправить ЭТРН"]:
        calls_data = lines[line_name]
        plan_data = [calculate_agents(x) for x in calls_data]
        tables_html += render_table(
            f"Расчет потребности по нагрузке за {t_str} — {line_name}",
            [
                ("Звонки", calls_data, False),
                ("План (операторы)", plan_data, True)
            ]
        )

    tables_html += render_table(
        f"Расчет потребности по нагрузке за {t_str} — Общая + стажерс (Сводка)",
        [
            ("Звонки (Общая линия)", lines["Общая линия"], False),
            ("Звонки (Первоначальная настройка)", lines["Первоначальная настройка"], False),
            ("Звонки (Как отправить ЭТРН)", lines["Как отправить ЭТРН"], False),
            ("Всего звонков", tot, False),
            ("План (операторы)", [calculate_agents(x) for x in tot], True)
        ]
    )

    return f"""<!DOCTYPE html><html lang="ru"><head><meta charset="UTF-8"><title>Результат расчета за {t_str}</title>
    <style>
        body{{font-family:Arial,sans-serif;max-width:1300px;margin:30px auto;padding:20px;background:#f4f6f9;color:#222}}
        .header{{display:flex;justify-content:space-between;align-items:center;margin-bottom:25px;background:#fff;padding:20px 25px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.06)}}
        .header h2{{margin:0;font-size:22px}}
        .subtitle{{color:#666;font-size:14px;margin-top:4px}}
        .btn-back{{padding:10px 18px;background:#0056b3;color:#fff;text-decoration:none;border-radius:6px;font-weight:bold;font-size:14px}}
        .btn-back:hover{{background:#004494}}
        .table-block{{background:#fff;padding:20px;border-radius:10px;box-shadow:0 2px 8px rgba(0,0,0,.06);margin-bottom:25px}}
        .table-block h3{{margin:0 0 15px 0;font-size:17px;color:#0056b3}}
        .table-wrap{{overflow-x:auto}}
        table{{width:100%;border-collapse:collapse;font-size:13px;text-align:center}}
        th,td{{border:1px solid #dde2e8;padding:8px 6px;min-width:38px}}
        th{{background:#f0f4f8;font-weight:bold;color:#333}}
        .row-title{{text-align:left;font-weight:bold;min-width:210px;background:#fafbfc;position:sticky;left:0}}
        .plan-row td{{background:#e6f4ea;font-weight:bold;color:#137333}}
        .plan-row .row-title{{background:#d7eedc}}
    </style></head><body>
    <div class="header">
        <div>
            <h2>Плановая нагрузка на {t_str}</h2>
            <div class="subtitle">Данные взяты из статистики за {s_str}</div>
        </div>
        <a href="/" class="btn-back">← Новый расчет</a>
    </div>
    {tables_html}
    </body></html>"""