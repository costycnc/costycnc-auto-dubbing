# Eseguire questa riga su Google Colab prima di importare lo script:
# !pip install -q google-genai pydantic

import os
import json
import time
from typing import List, Optional
from pydantic import BaseModel, Field
from google import genai
from google.genai import types
from google.colab import files, userdata

# ================= IMPOSTAZIONI =================
VIDEO_FILE = "video.mp4"
PROMPT_FILE = "prompt.txt"
HTML_OUT = "anteprima.html"
JSON_CACHE = "piano_approvato.json"
# ================================================

class EventoVideo(BaseModel):
    timestamp: str = Field(description="Minuto e secondo esatto (es. 00:15)")
    cosa_succede_it: str = Field(description="Descrizione dettagliata in ITALIANO di ciò che Gemini vede e capisce in questo momento")

class ClipItem(BaseModel):
    start: str = Field(description="Inizio clip formato MM:SS.ms o HH:MM:SS.ms")
    end: str = Field(description="Fine clip formato MM:SS.ms o HH:MM:SS.ms")
    narration_it: str = Field(description="Spiegazione chiara in ITALIANO di ciò che accade nella clip")
    narration: str = Field(description="Narrazione inglese sincronizzata per il montaggio finale")
    url: Optional[str] = Field(default="", description="Eventuale URL breve da mostrare a schermo")

class VideoPlan(BaseModel):
    riassunto_generale_it: str = Field(description="Breve riassunto in ITALIANO dell'intero video per verificare che l'AI abbia capito l'argomento")
    cronologia_completa_it: List[EventoVideo] = Field(description="Elenco cronologico minuto per minuto di TUTTO ciò che accade nel video originale")
    hook: str = Field(default="", description="Intervallo anteprima finale es. 01:10-01:14")
    hook_narration_it: str = Field(default="", description="Frase in ITALIANO per l'anteprima iniziale")
    hook_narration: str = Field(default="", description="Frase inglese per l'anteprima iniziale")
    keep_clips: List[ClipItem]
    outro_narration: str = Field(description="Frase inglese finale per la schermata CostyCNC.it")
    titles: List[str] = Field(description="3 titoli YouTube SEO in inglese")
    description: str = Field(description="Descrizione YouTube SEO in inglese")

def to_sec(ts):
    parts = [float(p) for p in str(ts).strip().split(":")]
    if len(parts) == 2:
        return parts[0] * 60 + parts[1]
    return parts[0] * 3600 + parts[1] * 60 + parts[2]

def genera_player_html():
    if not os.path.exists(VIDEO_FILE):
        print(f"⚠️ ERRORE: Carica '{VIDEO_FILE}' nella cartella a sinistra prima di premere Play!")
        return

    try:
        api_key = userdata.get("GEMINI_API_KEY")
        os.environ["GOOGLE_GENAI_API_VERSION"] = "v1beta"
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    except Exception as e:
        print(f"⚠️ ERRORE API KEY: Verifica di aver attivato 'GEMINI_API_KEY' nei Secrets a sinistra. Dettagli: {e}")
        return

    prompt_utente = ""
    if os.path.exists(PROMPT_FILE):
        with open(PROMPT_FILE, "r", encoding="utf-8") as f:
            prompt_utente = f.read().strip()
        print(f"📄 Prompt caricato da '{PROMPT_FILE}'.")
    else:
        print(f"⚠️ '{PROMPT_FILE}' non trovato, procedo con analisi standard.")

    prompt_completo = (
        f"{prompt_utente}\n\n"
        "IMPORTANTE PER IL CONTROLLO QUALITÀ:\n"
        "1. Compila 'riassunto_generale_it' e 'cronologia_completa_it' descrivendo in ITALIANO minuto per minuto "
        "tutto ciò che vedi succedere nel video originale (anche i dettagli tecnici, i numeri cambiati e i passaggi).\n"
        "2. Oltre ai testi in inglese (hook_narration e narration), compila 'hook_narration_it' e 'narration_it' in ITALIANO."
    )

    print("1/2 - Analisi completa video ad alta risoluzione con Gemini...")
    video_up = client.files.upload(file=VIDEO_FILE)
    while video_up.state.name == "PROCESSING":
        time.sleep(3)
        video_up = client.files.get(name=video_up.name)

    modelli = ["gemini-3-flash-preview", "gemini-3-flash-preview", "gemini-3.5-flash-lite"]
    resp = None
    for tentativo, mod in enumerate(modelli, 1):
        try:
            print(f"   Tentativo {tentativo} con {mod}...")
            resp = client.models.generate_content(
                model=mod,
                contents=[video_up, prompt_completo],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=VideoPlan,
                    temperature=0.1,
                    media_resolution="MEDIA_RESOLUTION_HIGH",
                ),
            )
            break
        except Exception as e:
            if "503" in str(e) or "429" in str(e) or "UNAVAILABLE" in str(e):
                print(f"   ⏳ Server occupato (tentativo {tentativo}/3), attendo 10 secondi...")
                time.sleep(10)
            else:
                raise e

    client.files.delete(name=video_up.name)
    plan = json.loads(resp.text)

    with open(JSON_CACHE, "w", encoding="utf-8") as f:
        json.dump(plan, f, indent=2, ensure_ascii=False)

    print("2/2 - Creazione dashboard interattiva 'anteprima.html'...")
    segmenti_js = []
    hook_str = plan.get("hook", "")
    if hook_str and "-" in hook_str:
        hs, he = [to_sec(x) for x in hook_str.split("-")]
        if he > hs:
            segmenti_js.append({
                "label": f"ANTEPRIMA INIZIALE (Hook: {hook_str})",
                "start": hs, "end": he,
                "it": plan.get("hook_narration_it", ""),
                "en": plan.get("hook_narration", ""),
                "isHook": True, "clipIdx": -1
            })

    for idx, c in enumerate(plan.get("keep_clips", [])):
        s_sec, e_sec = to_sec(c["start"]), to_sec(c["end"])
        if e_sec > s_sec:
            segmenti_js.append({
                "label": f"Clip {idx+1} ({c['start']} - {c['end']})",
                "start": s_sec, "end": e_sec,
                "it": c.get("narration_it", ""),
                "en": c.get("narration", ""),
                "isHook": False, "clipIdx": idx
            })

    template_html = """<!DOCTYPE html>
<html lang="it"><head><meta charset="UTF-8"><title>Controllo AI & Anteprima — CostyCNC</title>
<style>
  body { font-family: system-ui, sans-serif; background: #0f172a; color: #f8fafc; padding: 20px; display: flex; justify-content: center; }
  .box { max-width: 960px; width: 100%; }
  video { width: 100%; max-height: 52vh; background: #000; border-radius: 10px; border: 1px solid #334155; }
  .card { background: #1e293b; border-radius: 10px; padding: 16px; margin-top: 15px; border: 1px solid #334155; }
  .sub { border-left: 5px solid #facc15; }
  .it { font-size: 19px; font-weight: bold; color: #fde047; margin: 4px 0; }
  .en { font-size: 15px; color: #cbd5e1; margin: 4px 0; }
  .btns { display: flex; gap: 10px; margin: 14px 0; flex-wrap: wrap; }
  button { background: #3b82f6; color: #fff; border: none; padding: 10px 15px; border-radius: 7px; font-weight: bold; cursor: pointer; }
  button.ok { background: #10b981; }
  .item { background: #0f172a; padding: 10px; border-radius: 7px; margin-bottom: 8px; border: 1px solid #334155; }
  .item.act { border-color: #facc15; background: #1e293b; }
  input, textarea { width: 97%; background: #0f172a; color: #fff; border: 1px solid #475569; padding: 7px; border-radius: 5px; margin-top: 4px; font-family: inherit; }
  .log-row { display: flex; gap: 12px; padding: 6px 0; border-bottom: 1px solid #334155; font-size: 14px; }
  .ts-btn { background: #334155; color: #facc15; padding: 2px 8px; border-radius: 4px; cursor: pointer; font-weight: bold; white-space: nowrap; }
  h3 { color: #facc15; margin-top: 0; }
</style></head><body><div class="box">
  <h2 style="color:#facc15;margin-top:0;">🎬 Dashboard Controllo AI & Anteprima — CostyCNC</h2>
  <video id="v" src="__VIDEO__" controls></video>
  
  <div class="card sub">
    <div id="lbl" style="color:#facc15;font-weight:bold;font-size:13px;">Pronto</div>
    <div id="sit" class="it">Premi Avvia Montaggio Tagliato</div>
    <div id="sen" class="en">Salterà in automatico le parti tagliate</div>
  </div>

  <div class="btns">
    <button onclick="go(0)">▶ Avvia Montaggio Tagliato (con Hook)</button>
    <button onclick="go(idx+1)">⏭ Clip Successiva</button>
    <button class="ok" onclick="dl()">💾 Scarica JSON Approvato</button>
  </div>

  <div class="card">
    <h3>🧠 Cosa ha capito Gemini del video (Diagnostica)</h3>
    <p id="summary" style="color:#e2e8f0; line-height:1.5;"></p>
    <div id="timeline"></div>
  </div>

  <div class="card">
    <h3>✂️ Clip Tagliate & Sottotitoli (Modificabili)</h3>
    <div id="list"></div>
  </div>

  <div class="card">
    <h3>📝 Titoli & Descrizione YouTube SEO (Modificabili)</h3>
    <div id="seo-titles"></div>
    <div style="font-size:13px; color:#94a3b8; margin-top:10px;">Descrizione YouTube:</div>
    <textarea id="seo-desc" rows="7" onchange="plan.description=this.value"></textarea>
  </div>
</div><script>
const plan = __PLAN__;
const segs = __SEGS__;
const v = document.getElementById('v');
let idx = 0, auto = false;

function jumpTo(ts) {
  const p = ts.split(':').map(Number);
  const sec = p.length === 2 ? p[0]*60 + p[1] : p[0]*3600 + p[1]*60 + p[2];
  auto = false; v.currentTime = sec; v.play();
}

function initDiag() {
  document.getElementById('summary').innerText = plan.riassunto_generale_it || "";
  const tl = document.getElementById('timeline');
  (plan.cronologia_completa_it || []).forEach(ev => {
    const r = document.createElement('div');
    r.className = 'log-row';
    r.innerHTML = `<span class="ts-btn" onclick="jumpTo('${ev.timestamp}')">⏱ ${ev.timestamp}</span><span>${ev.cosa_succede_it}</span>`;
    tl.appendChild(r);
  });

  const tBox = document.getElementById('seo-titles');
  (plan.titles || []).forEach((t, i) => {
    const inp = document.createElement('input');
    inp.value = t;
    inp.onchange = () => { plan.titles[i] = inp.value; };
    tBox.appendChild(inp);
  });
  document.getElementById('seo-desc').value = plan.description || "";
}

function draw() {
  const l = document.getElementById('list'); l.innerHTML = '';
  segs.forEach((s, i) => {
    const d = document.createElement('div');
    d.className = 'item' + (i === idx && auto ? ' act' : '');
    d.innerHTML = `<div onclick="go(${i})" style="cursor:pointer;color:#93c5fd;font-weight:bold;">▶ ${s.label}</div>
      <input value="${s.it.replace(/"/g, '&quot;')}" onchange="upd(${i},'it',this.value)">
      <input value="${s.en.replace(/"/g, '&quot;')}" onchange="upd(${i},'en',this.value)">`;
    l.appendChild(d);
  });
}

function upd(i, lang, val) {
  segs[i][lang] = val;
  if (segs[i].isHook) {
    if (lang === 'it') plan.hook_narration_it = val;
    else plan.hook_narration = val;
  } else {
    const c = segs[i].clipIdx;
    if (lang === 'it') plan.keep_clips[c].narration_it = val;
    else plan.keep_clips[c].narration = val;
  }
}

function go(i) {
  if (i >= segs.length) { auto = false; v.pause(); document.getElementById('lbl').innerText = "✅ Fine"; return; }
  idx = i; auto = true; const s = segs[i];
  v.currentTime = s.start; v.play();
  document.getElementById('lbl').innerText = s.label;
  document.getElementById('sit').innerText = s.it || "(Solo azione video)";
  document.getElementById('sen').innerText = s.en || "";
  draw();
}

v.addEventListener('timeupdate', () => { if (auto && v.currentTime >= segs[idx].end) go(idx + 1); });

function dl() {
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([JSON.stringify(plan, null, 2)], {type: 'application/json'}));
  a.download = 'piano_approvato.json'; a.click();
}

initDiag();
draw();
</script></body></html>"""

    html_finale = (template_html
                   .replace("__VIDEO__", VIDEO_FILE)
                   .replace("__PLAN__", json.dumps(plan, ensure_ascii=False))
                   .replace("__SEGS__", json.dumps(segmenti_js, ensure_ascii=False)))

    with open(HTML_OUT, "w", encoding="utf-8") as f:
        f.write(html_finale)

    print("✅ Fatto! Scarico 'anteprima.html'...")
    files.download(HTML_OUT)

if __name__ == "__main__":
    genera_player_html()

