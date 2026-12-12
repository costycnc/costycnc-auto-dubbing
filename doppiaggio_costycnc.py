# Su Google Colab esegui prima:
# !pip install -q google-genai pydantic piper-tts pydub pillow beautifulsoup4 requests
# !apt-get -qq install -y ffmpeg fonts-dejavu-core

import warnings
warnings.filterwarnings("ignore", category=SyntaxWarning)

import json, os, re, time, subprocess, tempfile, requests
from io import BytesIO
from typing import List, Optional
from pydantic import BaseModel, Field
from bs4 import BeautifulSoup
from urllib.parse import urljoin
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from pydub import AudioSegment
from google import genai
from google.genai import types
from google.colab import files, userdata

# ================= IMPOSTAZIONI FISSE =================
VIDEO_FILE = "video.mp4"
PROMPT_FILE = "prompt.txt"
APPROVED_JSON = "piano_approvato.json"
MUSIC_FILE = "music.mp3"  # Opzionale: se non c'è, genera musica ambient no-copyright
# ======================================================

REGOLE_FISSE_PROMPT = """
REGOLE RIGIDE DA RISPETTARE PER IL MONTAGGIO E IL PARLATO:
1. "hook": scegli 4-5 secondi del risultato finale del video (taglio completato o macchina in azione) da mettere all'inizio (00:00) come anteprima visiva (formato "MM:SS-MM:SS").
2. "hook_narration" e "hook_narration_it": scrivi rispettivamente in INGLESE e in ITALIANO una frase coinvolgente di massimo 8-10 parole (durata lettura 3.5-4 secondi) per catturare l'attenzione sull'anteprima iniziale.
3. "keep_clips" (NO PAUSE LUNGHE): elenca SOLO i tratti utili del video in ordine cronologico, tagliando tempi morti, attese di caricamento ed errori. NON creare MAI singole clip più lunghe di 12-15 secondi: se un'operazione dura di più, spezzala in clip brevi da 8-12 secondi tagliando le parti ripetitive nel mezzo.
4. "narration" e "narration_it" (TONO DISCORSIVO E FLUIDO): racconta ciò che accade sullo schermo rispettivamente in INGLESE tecnico naturale e in ITALIANO chiaro, collegando le azioni tra loro con transizioni morbide (es. "Now, let's...", "Once that's set,...", "Next, we click..."). Scrivi periodi completi e ben ritmati mantenendo una media di circa 2,2 - 2,5 parole al secondo rispetto alla durata della clip (es. clip di 8 secondi = circa 18-20 parole) per garantire un sincrono perfetto senza lunghe pause mute. Se una clip mostra solo la macchina che prosegue un taglio già spiegato, lascia "".
5. "url": ogni volta che in una clip si apre una pagina web di costycnc.it (es. costycnc.it/cm8 o uno dei tools), scrivi l'indirizzo pulito senza https:// (es. "costycnc.it/cm8") per farlo apparire grande per 3.8 secondi; altrimenti lascia "".
6. "outro_narration" e "outro_narration_it": scrivi rispettivamente in INGLESE e in ITALIANO una frase finale d'impatto (10-12 parole) per la schermata conclusiva di CostyCNC.it, che lasci un bel ricordo del brand e inviti a provare i tool gratuiti sul sito e iscriversi al canale.
7. "titles" e "titles_it": scrivi 3 titoli SEO per YouTube (in inglese e in italiano), ciascuno rigorosamente inferiore ai 100 caratteri.
8. "description" e "description_it": scrivi la descrizione YouTube SEO completa (in inglese e in italiano) basata sul video, con capitoli e hashtag pertinenti.
"""

class ClipItem(BaseModel):
    start: str = Field(description="Inizio clip formato MM:SS.ms o HH:MM:SS.ms")
    end: str = Field(description="Fine clip formato MM:SS.ms o HH:MM:SS.ms")
    narration: str = Field(description="Narrazione inglese sincronizzata alla durata della clip")
    narration_it: str = Field(default="", description="Narrazione italiana sincronizzata alla durata della clip")
    url: Optional[str] = Field(default="", description="Eventuale URL breve da mostrare a schermo, es. costycnc.it")

class VideoPlan(BaseModel):
    hook: str = Field(default="", description="Intervallo anteprima finale es. 01:10-01:14")
    hook_narration: str = Field(default="", description="Frase inglese per l'anteprima iniziale")
    hook_narration_it: str = Field(default="", description="Frase italiana per l'anteprima iniziale")
    keep_clips: List[ClipItem]
    outro_narration: str = Field(description="Frase inglese finale per la schermata CostyCNC.it")
    outro_narration_it: str = Field(default="", description="Frase italiana finale per la schermata CostyCNC.it")
    titles: List[str] = Field(description="3 titoli YouTube SEO in inglese")
    titles_it: List[str] = Field(default_factory=list, description="3 titoli YouTube SEO in italiano")
    description: str = Field(description="Descrizione YouTube SEO in inglese")
    description_it: str = Field(default="", description="Descrizione YouTube SEO in italiano")

def to_ms(ts):
    parts = [float(p) for p in str(ts).strip().split(":")]
    if len(parts) == 2:
        return int((parts[0] * 60 + parts[1]) * 1000)
    return int((parts[0] * 3600 + parts[1] * 60 + parts[2]) * 1000)

def ms_to_srt(ms):
    ms = max(0, int(ms))
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"

def prepara_modello_piper(voice_name):
    onnx_file = f"{voice_name}.onnx"
    json_file = f"{voice_name}.onnx.json"

    # 1. Se li hai già caricati tu dal PC su Colab, li usa subito
    if os.path.exists(onnx_file) and os.path.exists(json_file):
        print(f"   📁 Trovati file locali '{onnx_file}' e '{json_file}'!")
        return onnx_file

    # 2. Altrimenti li scarica automaticamente
    print(f"   🌐 File locali non trovati, scarico '{onnx_file}'...")
    host = "huggingface" + ".co"
    repo = "/".join(["rhasspy", "piper-voices", "resolve", "main"])
    percorsi = {
        "en_US-ryan-medium": "en/en_US/ryan/medium/en_US-ryan-medium",
        "it_IT-riccardo-x_low": "it/it_IT/riccardo/x_low/it_IT-riccardo-x_low",
    }
    sub = percorsi.get(voice_name, "en/en_US/ryan/medium/en_US-ryan-medium")
    for ext, dest in [(".onnx", onnx_file), (".onnx.json", json_file)]:
        r = requests.get(f"https://{host}/{repo}/{sub}{ext}", timeout=30)
        r.raise_for_status()
        with open(dest, "wb") as f:
            f.write(r.content)
    return onnx_file


def genera_voce(testo, out_wav, voice_model):
    subprocess.run([
        "python3", "-m", "piper", "-m", voice_model, "--length-scale", "0.90", "-f", out_wav
    ], input=testo.encode("utf-8"), check=True)

def wrap_text_lines(draw, text, font, max_w):
    if draw.textbbox((0, 0), text, font=font)[2] <= max_w:
        return [text]
    tokens = text.split(" ") if " " in text else re.split(r"(?<=[/-])", text)
    lines, curr = [], ""
    for tok in tokens:
        sep = " " if (" " in text and curr) else ""
        test = curr + sep + tok
        if draw.textbbox((0, 0), test, font=font)[2] <= max_w:
            curr = test
        else:
            if curr:
                lines.append(curr)
            curr = tok
    if curr:
        lines.append(curr)
    return lines

def create_banner(url_text, w, h, out_png):
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    font_path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    is_vertical = h > w
    max_w = int(w * 0.86)
    f_size = int(w * 0.068) if is_vertical else int(h * 0.055)

    while f_size > 18:
        font = ImageFont.truetype(font_path, f_size)
        lines = wrap_text_lines(draw, url_text, font, max_w)
        if all(draw.textbbox((0, 0), ln, font=font)[2] <= max_w for ln in lines) and len(lines) <= 3:
            break
        f_size -= 2

    line_heights = [draw.textbbox((0, 0), ln, font=font)[3] - draw.textbbox((0, 0), ln, font=font)[1] for ln in lines]
    line_widths = [draw.textbbox((0, 0), ln, font=font)[2] - draw.textbbox((0, 0), ln, font=font)[0] for ln in lines]
    spacing = int(f_size * 0.25)
    tot_h = sum(line_heights) + spacing * (len(lines) - 1)
    tot_w = max(line_widths)

    px, py = int(f_size * 0.55), int(f_size * 0.35)
    box_w, box_h = tot_w + px * 2, tot_h + py * 2
    bx = (w - box_w) // 2
    by = int(h * (0.76 if is_vertical else 0.82)) - (box_h // 2)

    draw.rounded_rectangle([bx, by, bx + box_w, by + box_h], radius=14, fill=(15, 23, 42, 235), outline=(250, 204, 21, 255), width=3)

    curr_y = by + py
    for ln, lw, lh in zip(lines, line_widths, line_heights):
        bbox = draw.textbbox((0, 0), ln, font=font)
        lx = (w - lw) // 2 - bbox[0]
        draw.text((lx, curr_y - bbox[1]), ln, font=font, fill=(255, 255, 255, 255))
        curr_y += lh + spacing
    img.save(out_png)

def crea_outro_costycnc(w, h, out_img_path, is_it=False):
    bg = Image.new("RGB", (w, h), (15, 23, 42))
    try:
        resp = requests.get("https://costycnc.it", timeout=8)
        soup = BeautifulSoup(resp.text, "html.parser")
        img_urls = []
        for img in soup.find_all("img", src=True):
            src = urljoin("https://costycnc.it", img["src"])
            if any(k in src.lower() for k in ["foto/", "hobby", "mini", "media", "xbig", "costycnc"]):
                img_urls.append(src)
        for u in img_urls:
            try:
                ir = requests.get(u, timeout=6)
                if ir.status_code == 200:
                    foto = Image.open(BytesIO(ir.content)).convert("RGB")
                    if foto.width >= 300 and foto.height >= 200:
                        ratio = max(w / foto.width, h / foto.height)
                        nw, nh = int(foto.width * ratio), int(foto.height * ratio)
                        foto = foto.resize((nw, nh), Image.Resampling.LANCZOS)
                        left, top = (nw - w) // 2, (nh - h) // 2
                        foto = foto.crop((left, top, left + w, top + h))
                        foto = ImageEnhance.Brightness(foto).enhance(0.32)
                        bg = foto
                        break
            except Exception:
                continue
    except Exception:
        pass

    draw = ImageDraw.Draw(bg)
    font_bold = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
    font_reg = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    is_vertical = h > w
    max_w = int(w * 0.84)

    margin = int(min(w, h) * 0.04)
    draw.rectangle([margin, margin, w - margin, h - margin], outline=(250, 204, 21), width=6)

    def draw_centered_wrapped(text, y_ratio, base_size, font_file, color, box_bg=None):
        f_size = base_size
        while f_size > 16:
            font = ImageFont.truetype(font_file, f_size)
            lines = wrap_text_lines(draw, text, font, max_w)
            if all(draw.textbbox((0, 0), ln, font=font)[2] <= max_w for ln in lines):
                break
            f_size -= 2
        lhs = [draw.textbbox((0, 0), ln, font=font)[3] - draw.textbbox((0, 0), ln, font=font)[1] for ln in lines]
        lws = [draw.textbbox((0, 0), ln, font=font)[2] - draw.textbbox((0, 0), ln, font=font)[0] for ln in lines]
        sp = int(f_size * 0.25)
        tot_h = sum(lhs) + sp * (len(lines) - 1)
        tot_w = max(lws)
        start_y = int(h * y_ratio) - (tot_h // 2)
        if box_bg:
            px, py = int(f_size * 0.6), int(f_size * 0.4)
            bx = (w - (tot_w + px * 2)) // 2
            draw.rounded_rectangle([bx, start_y - py, bx + tot_w + px * 2, start_y + tot_h + py], radius=14, fill=box_bg)
        cy = start_y
        for ln, lw, lh in zip(lines, lws, lhs):
            bbox = draw.textbbox((0, 0), ln, font=font)
            draw.text(((w - lw) // 2 - bbox[0], cy - bbox[1]), ln, font=font, fill=color)
            cy += lh + sp

    sub_txt = "Dal Disegno al Taglio su Polistirolo in Un Clic" if is_it else "From Drawing to Hot-Wire Foam Cut in One Click"
    cta_txt = "Prova i Tool Gratuiti nel Browser e Iscriviti!" if is_it else "Try the Free Browser Tools & Subscribe!"

    draw_centered_wrapped("COSTYCNC.IT", 0.32, int(w * 0.11 if is_vertical else h * 0.11), font_bold, (250, 204, 21))
    draw_centered_wrapped(sub_txt, 0.50, int(w * 0.055 if is_vertical else h * 0.048), font_bold, (255, 255, 255))
    draw_centered_wrapped(cta_txt, 0.70, int(w * 0.045 if is_vertical else h * 0.038), font_reg, (15, 23, 42), box_bg=(250, 204, 21))
    bg.save(out_img_path)

def genera_musica_sottofondo(durata_ms, out_wav):
    dur_sec = max(5.0, (durata_ms / 1000.0) + 1.0)
    fade_out_st = max(0.5, dur_sec - 2.5)
    expr = (
        "0.18*sin(2*PI*130.81*t) + "
        "0.14*sin(2*PI*196.00*t) + "
        "0.12*sin(2*PI*246.94*t)*(0.6+0.4*sin(2*PI*0.18*t)) + "
        "0.10*sin(2*PI*329.63*t)*(0.5+0.5*cos(2*PI*0.12*t)) + "
        "0.06*sin(2*PI*523.25*t)*(0.4+0.6*sin(2*PI*0.25*t))"
    )
    af = f"lowpass=f=2200,aecho=0.8:0.88:60:0.4,volume=-5dB,afade=t=in:ss=0:d=1.5,afade=t=out:st={fade_out_st:.2f}:d=2.5"
    subprocess.run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", f"aevalsrc='{expr}':s=44100:d={dur_sec:.2f}",
        "-af", af, out_wav
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

def trova_link_costycnc(testo_video):
    link_trovati = []
    try:
        resp = requests.get("https://costycnc.it", timeout=8)
        soup = BeautifulSoup(resp.text, "html.parser")
        parole = set(re.findall(r"[a-zA-Z]{4,}", testo_video.lower()))
        candidati, visti = [], set()
        for a in soup.find_all("a", href=True):
            href = urljoin("https://costycnc.it", a["href"])
            titolo = a.get_text(" ", strip=True)
            if "costycnc.it" in href and len(titolo) > 4 and href not in visti:
                visti.add(href)
                score = sum(1 for w in parole if w in titolo.lower() or w in href.lower())
                if score > 0:
                    candidati.append((score, titolo, href))
        candidati.sort(reverse=True, key=lambda x: x[0])
        link_trovati = [f"- {t}: {u}" for _, t, u in candidati[:4]]
    except Exception:
        pass
    if not link_trovati:
        link_trovati = [
            "- CostyCNC Image to GCode Web Software: https://costycnc.it",
            "- Free CNC & Hot-Wire Foam Tools: https://costycnc.it"
        ]
    return "\n".join(link_trovati)

def run_all(lingua="EN"):
    lang = str(lingua).strip().upper()
    is_it = (lang == "IT")
    voice_model = "it_IT-paola-medium" if is_it else "en_US-ryan-medium"
    final_video_out = f"CostyCNC_Tutorial_{lang}.mp4"
    srt_out = f"subtitles_{lang}.srt"
    desc_out = f"descrizione_youtube_{lang}.txt"

    if not os.path.exists(VIDEO_FILE):
        print(f"⚠️ ERRORE: Carica '{VIDEO_FILE}' nella cartella a sinistra prima di premere Play!")
        return

    if os.path.exists(APPROVED_JSON):
        print(f"📄 Trovato '{APPROVED_JSON}': monto subito il video in {lang}!")
        with open(APPROVED_JSON, "r", encoding="utf-8") as f:
            plan = json.load(f)
    else:
        prompt_utente = ""
        if os.path.exists(PROMPT_FILE):
            with open(PROMPT_FILE, "r", encoding="utf-8") as f:
                prompt_utente = f.read().strip()

        prompt_completo = f"{prompt_utente}\n\n{REGOLE_FISSE_PROMPT}".strip()

        api_key = userdata.get("GEMINI_API_KEY")
        os.environ["GOOGLE_GENAI_API_VERSION"] = "v1beta"
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})

        print(f"0/5 - Invio video ad alta risoluzione a Gemini (lingua: {lang})...")
        video_up = client.files.upload(file=VIDEO_FILE)
        while video_up.state.name == "PROCESSING":
            time.sleep(3)
            video_up = client.files.get(name=video_up.name)

        resp_plan = client.models.generate_content(
            model="gemini-3-flash-preview",
            contents=[video_up, prompt_completo],
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=VideoPlan,
                temperature=0.2,
                media_resolution="MEDIA_RESOLUTION_HIGH",
            ),
        )
        client.files.delete(name=video_up.name)
        plan = json.loads(resp_plan.text)
        with open(APPROVED_JSON, "w", encoding="utf-8") as f:
            json.dump(plan, f, indent=2, ensure_ascii=False)

    clips = plan.get("keep_clips", [])
    hook_str = plan.get("hook", "")

    if is_it:
        hook_narr = (plan.get("hook_narration_it") or plan.get("hook_narration", "")).strip()
        outro_narr = (plan.get("outro_narration_it") or "Visita costycnc.it per provare tutti gli strumenti gratuiti per il taglio a filo caldo e iscriviti al canale!").strip()
        preview_label = "ANTEPRIMA RISULTATO FINALE"
    else:
        hook_narr = plan.get("hook_narration", "").strip()
        outro_narr = plan.get("outro_narration", "Visit costycnc.it to try all free hot-wire tools, and subscribe for more CNC tutorials!").strip()
        preview_label = "FINAL RESULT PREVIEW"

    with tempfile.TemporaryDirectory() as tmp:
        print("1/5 - Montaggio fluido e gancio visivo iniziale...")
        seg_files = []
        timeline_map = []
        curr_new_ms = 0

        if hook_str and "-" in hook_str:
            hs, he = [to_ms(x) for x in hook_str.split("-")]
            if he > hs:
                hook_p = os.path.join(tmp, "hook.mp4")
                subprocess.run([
                    "ffmpeg", "-y", "-ss", f"{hs/1000:.3f}", "-to", f"{he/1000:.3f}",
                    "-i", VIDEO_FILE, "-vf", f"drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:text='{preview_label}':fontcolor=yellow:fontsize=h*0.045:box=1:boxcolor=black@0.75:boxborderw=14:x=(w-text_w)/2:y=40",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an", hook_p
                ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
                seg_files.append(hook_p)
                curr_new_ms += (he - hs)

        for i, c in enumerate(clips):
            s_ms, e_ms = to_ms(c["start"]), to_ms(c["end"])
            if e_ms <= s_ms:
                continue
            timeline_map.append(curr_new_ms)
            p = os.path.join(tmp, f"c_{i:02d}.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-ss", f"{s_ms/1000:.3f}", "-to", f"{e_ms/1000:.3f}",
                "-i", VIDEO_FILE, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-an", p
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)
            seg_files.append(p)
            curr_new_ms += (e_ms - s_ms)

        list_txt = os.path.join(tmp, "list.txt")
        with open(list_txt, "w") as f:
            for p in seg_files:
                f.write(f"file '{p}'\n")
        base_video = os.path.join(tmp, "base.mp4")
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", list_txt, "-c", "copy", base_video],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        print(f"2/5 - Generazione voce locale {lang} ({voice_model})...")
        subprocess.run(["python3", "-m", "piper.download_voices", voice_model], check=True)

        final_audio = AudioSegment.empty()
        curr_audio_ms = 0
        srt_lines = []
        url_overlays = []
        full_narration = []

        if hook_narr:
            full_narration.append(hook_narr)
            wav_hook = os.path.join(tmp, "v_hook.wav")
            genera_voce(hook_narr, wav_hook, voice_model)
            hook_audio = AudioSegment.from_wav(wav_hook)
            final_audio += hook_audio
            curr_audio_ms = len(hook_audio)
            srt_lines.append(f"1\n{ms_to_srt(0)} --> {ms_to_srt(curr_audio_ms)}\n{hook_narr}\n")

        valid_clips = [c for c in clips if to_ms(c["end"]) > to_ms(c["start"])]
        for idx, c in enumerate(valid_clips):
            txt = (c.get("narration_it") or c.get("narration", "")).strip() if is_it else c.get("narration", "").strip()
            url_txt = c.get("url", "").strip()
            target_ms = timeline_map[idx]

            if url_txt:
                url_overlays.append((target_ms / 1000.0, (target_ms + 3800) / 1000.0, url_txt))

                start_play_ms = max(target_ms, curr_audio_ms + 150)
                if start_play_ms > curr_audio_ms:
                    final_audio += AudioSegment.silent(duration=(start_play_ms - curr_audio_ms))
                    curr_audio_ms = start_play_ms

                final_audio += clip_audio
                end_play_ms = curr_audio_ms + len(clip_audio)
                curr_audio_ms = end_play_ms
                srt_lines.append(f"{len(srt_lines)+1}\n{ms_to_srt(start_play_ms)} --> {ms_to_srt(end_play_ms)}\n{txt}\n")

        print("3/5 - Creazione schermata ricordo finale da CostyCNC.it...")
        res = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,r_frame_rate", "-of", "csv=p=0", base_video],
                             capture_output=True, text=True, check=True)
        vw_s, vh_s, fps_s = res.stdout.strip().split(",")
        vw, vh = int(vw_s), int(vh_s)

        vid_for_merge = base_video
        if url_overlays:
            unique_urls = list(set(u for _, _, u in url_overlays))
            url_png_map = {}
            for i, u in enumerate(unique_urls):
                png = os.path.join(tmp, f"u_{i}.png")
                create_banner(u, vw, vh, png)
                url_png_map[u] = png

            cmd = ["ffmpeg", "-y", "-i", base_video]
            for u in unique_urls:
                cmd += ["-i", url_png_map[u]]
            filter_parts, last_v = [], "[0:v]"
            for i, (st, en, u) in enumerate(url_overlays):
                in_idx = unique_urls.index(u) + 1
                out_v = f"[v{i}]"
                filter_parts.append(f"{last_v}[{in_idx}:v]overlay=0:0:enable='between(t,{st:.2f},{en:.2f})'{out_v}")
                last_v = out_v

            vid_for_merge = os.path.join(tmp, "banners.mp4")
            subprocess.run(cmd + ["-filter_complex", ";".join(filter_parts), "-map", last_v, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", vid_for_merge],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        wav_outro = os.path.join(tmp, "v_outro.wav")
        genera_voce(outro_narr, wav_outro, voice_model)
        outro_audio = AudioSegment.from_wav(wav_outro)
        outro_dur_sec = max(5.5, (len(outro_audio) / 1000.0) + 1.0)

        outro_start_ms = max(curr_new_ms, curr_audio_ms) + 200
        if outro_start_ms > curr_audio_ms:
            final_audio += AudioSegment.silent(duration=(outro_start_ms - curr_audio_ms))
        final_audio += outro_audio
        srt_lines.append(f"{len(srt_lines)+1}\n{ms_to_srt(outro_start_ms)} --> {ms_to_srt(outro_start_ms + len(outro_audio))}\n{outro_narr}\n")

        outro_img = os.path.join(tmp, "outro.jpg")
        crea_outro_costycnc(vw, vh, outro_img, is_it=is_it)
        outro_mp4 = os.path.join(tmp, "outro.mp4")
        subprocess.run([
            "ffmpeg", "-y", "-loop", "1", "-i", outro_img, "-t", f"{outro_dur_sec:.2f}",
            "-r", fps_s, "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "20", outro_mp4
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        final_list = os.path.join(tmp, "final_list.txt")
        with open(final_list, "w") as f:
            f.write(f"file '{vid_for_merge}'\n")
            f.write(f"file '{outro_mp4}'\n")
        full_video_no_audio = os.path.join(tmp, "full_vid.mp4")
        subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", final_list, "-c", "copy", full_video_no_audio],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        print("4/5 - Mixaggio musica di fondo no-copyright (con ducking) + voce...")
        tot_vid_ms = curr_new_ms + int(outro_dur_sec * 1000)
        if len(final_audio) < tot_vid_ms:
            final_audio += AudioSegment.silent(duration=(tot_vid_ms - len(final_audio)))

        if os.path.exists(MUSIC_FILE):
            bg_music = AudioSegment.from_file(MUSIC_FILE) - 12
            while len(bg_music) < len(final_audio):
                bg_music += bg_music
            bg_music = bg_music[:len(final_audio)].fade_in(1000).fade_out(2500)
        else:
            bg_wav = os.path.join(tmp, "bg_ambient.wav")
            genera_musica_sottofondo(len(final_audio), bg_wav)
            bg_music = AudioSegment.from_wav(bg_wav)[:len(final_audio)]

        ducked_music = AudioSegment.empty()
        chunk_ms = 100
        for pos in range(0, len(final_audio), chunk_ms):
            voice_chunk = final_audio[pos:pos+chunk_ms]
            music_chunk = bg_music[pos:pos+chunk_ms]
            if voice_chunk.dBFS > -40:
                ducked_music += (music_chunk - 7)
            else:
                ducked_music += music_chunk

        mixed_audio = ducked_music.overlay(final_audio)

        with open(srt_out, "w", encoding="utf-8") as f:
            f.write("\n".join(srt_lines))
        voice_mp3 = os.path.join(tmp, "voice_mixed.mp3")
        mixed_audio.export(voice_mp3, format="mp3", bitrate="192k")

        subprocess.run([
            "ffmpeg", "-y", "-i", full_video_no_audio, "-i", voice_mp3,
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", final_video_out
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True)

        print("5/5 - Ricerca link pertinenti da costycnc.it per YouTube...")
        links_str = trova_link_costycnc(" ".join(full_narration))
        titles_list = (plan.get("titles_it") or plan.get("titles", [])) if is_it else plan.get("titles", [])
        desc_text = (plan.get("description_it") or plan.get("description", "")) if is_it else plan.get("description", "")

        with open(desc_out, "w", encoding="utf-8") as f:
            f.write(f"=== TITOLI CONSIGLIATI ({lang}) ===\n")
            for i, t in enumerate(titles_list, 1):
                f.write(f"{i}. {t}\n")
            f.write(f"\n=== DESCRIZIONE YOUTUBE ({lang}) ===\n")
            f.write(desc_text + "\n")
            f.write("\n=== LINK PERTINENTI DA COSTYCNC.IT ===\n")
            f.write(links_str + "\n")

    print(f"✅ Fatto! Scarico Video, Sottotitoli e Descrizione SEO ({lang})...")
    files.download(final_video_out)
    files.download(srt_out)
    files.download(desc_out)

if __name__ == "__main__":
    run_all("EN")



