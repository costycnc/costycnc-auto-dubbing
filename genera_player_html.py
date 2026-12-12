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

class ClipItem(BaseModel):
    start: str = Field(description="Inizio clip formato MM:SS.ms o HH:MM:SS.ms")
    end: str = Field(description="Fine clip formato MM:SS.ms o HH:MM:SS.ms")
    narration_it: str = Field(description="Spiegazione chiara in ITALIANO di ciò che accade nella clip")
    narration: str = Field(description="Narrazione inglese sincronizzata per il montaggio finale")
    url: Optional[str] = Field(default="", description="Eventuale URL breve da mostrare a schermo")

class VideoPlan(BaseModel):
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
        "IMPORTANTE: Osserva con massima attenzione ogni singolo numero, menu e clic sullo schermo "
        "in ordine cronologico esatto. Oltre ai testi in inglese (hook_narration e narration), compila "
        "anche i campi 'hook_narration_it' e 'narration_it' con la traduzione fedele in ITALIANO."
    )

    print("1/2 - Analisi video ad alta risoluzione con Gemini 3 Flash...")
    video_up = client.files.upload(file=VIDEO_FILE)
    while video_up.state.name == "PROCESSING":
        time.sleep(3)
        video_up = client.files.get(name=video_up.name)

    modelli = ["gemini-3-flash-preview", "gemini-3-flash-preview", "gemini-3.5-flash-lite"]
    resp = None
    for tentativo, mod in enumerate(modelli, 1):
        try:
            print(f"   Tentativo {tentativo} con {mod} (Alta Risoluzione)...")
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

    print("2/2 - Creazione player interattivo 'anteprima.html'...")
    segmenti_js = []
    hook_str = plan.get("hook", "")
    if hook_str and "-" in hook_str:
        hs, he = [to_sec(x) for x in hook_str.split("-")]
        if he > hs:
            segmenti_js.append({
                "label": "ANTEPRIMA INIZIALE (Hook)",
                "start": hs,
                "end": he,
                "it": plan.get("hook_narration_it", ""),
                "en": plan.get("hook_narration", ""),
                "isHook": True,
                "clipIdx": -1
            })

    for idx, c in enumerate(plan.get("keep_clips", [])):
        s_sec, e_sec = to_sec(c["start"]), to_sec(c["end"])
        if e_sec > s_sec:
            segmenti_js.append({
                "label": f"Clip {idx+1} ({c['start']} - {c['end']})",
                "start": s_sec,
                "end": e_sec,
                "it": c.get("narration_it", ""),
                "en": c.get("narration", ""),
                "isHook": False,
                "clipIdx": idx
            })

    template_html = """<!DOCTYPE html>
<html lang="it"><head><meta charset="UTF-8"><title>Anteprima CostyCNC</title>
<style>
  body { font-family: sans-serif; background: #0f172a; color: #fff; padding: 20px; display: flex; justify-content: center; }
  .box { max-width: 860px; width: 100%; }
  video { width: 100%; max-height: 55vh; background: #000; border-radius: 10px; }
  .sub { background: #1e293b; border-left: 5px solid #facc15; padding: 14px; border-radius: 8px; margin-top: 10px; }
  .it { font-size: 20px; font-weight: bold; color: #fde047; margin: 4px 0; }
  .en { font-size: 16px; color: #cbd5e1; margin: 4px 0; }
  .btns { display: flex; gap: 10px; margin: 14px 0; flex-wrap: wrap; }
  button { background: #3b82f6; color: #fff; border: none; padding: 10px 15px; border-radius: 7px; font-weight: bold; cursor: pointer; }
  button.ok { background: #10b981; }
  .item { background: #1e293b; padding: 10px; border-radius: 7px; margin-bottom: 8px; border: 1px solid #334155; }
  .item.act { border-color: #facc15; background: #27354f; }
  input { width: 96%; background: #0f172a; color: #fff; border: 1px solid #475569; padding: 6px; border-radius: 4px; margin-top: 4px; }
</style></head><body><div class="box">
  <h2 style="color:#facc15;margin-top:0;">🎬 Anteprima Tagli & Sottotitoli — CostyCNC</h2>
  <video id="v" src="__VIDEO__" controls></video>
  <div class="sub">
    <div id="lbl" style="color:#facc15;font-weight:bold;font-size:13px;">Pronto</div>
    <div id="sit" class="it">Premi Avvia Montaggio Tagliato</div>
    <div id="sen" class="en">Salterà in automatico le parti tagliate</div>
  </div>
  <div class="btns">
    <button onclick="go(0)">▶ Avvia Montaggio Tagliato (con Hook)</button>
    <button onclick="go(idx+1)">⏭ Clip Successiva</button>
    <button class="ok" onclick="dl()">💾 Scarica JSON Corretto</button>
  </div>
  <div id="list"></div>
</div><script>
const plan = __PLAN__;
const segs = __SEGS__;
const v = document.getElementById('v');
let idx = 0, auto = false;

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
  if (segs[i].isHook) { if (lang==='it') plan.hook_narration_it=val; else plan.hook_narration=val; }
  else { const c=segs[i].clipIdx; if (lang==='it') plan.keep_clips[c].narration_it=val; else plan.keep_clips[c].narration=val; }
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
