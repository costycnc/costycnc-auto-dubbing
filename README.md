# 🎬 CostyCNC Auto-Dubbing & YouTube Video Editor

An automated pipeline powered by **Google Gemini API**, **Piper TTS**, and **FFmpeg** that turns silent or Italian tutorial videos into fully edited, English-dubbed YouTube videos, built specifically for the **CostyCNC** channel.

---

## ✨ What This Project Does
1. **Smart Video Analysis & Cutting (Gemini 3.5 Flash Lite):** Watches the raw footage (`video.mp4`), reads your context instructions (`prompt.txt`), picks an engaging final-result preview (`hook`) to place at the beginning, and trims dead air.
2. **Interactive Browser Preview (`anteprima.html`):** Generates a standalone local HTML player to review cuts and dual-language subtitles (Italian/English) before final rendering, allowing on-the-fly text edits and exporting `piano_approvato.json`.
3. **Fast Local Voiceover (Piper TTS):** Generates synchronized English narration (`en_US-ryan-medium`) locally without hitting API rate limits.
4. **Automated Post-Production (FFmpeg + Pillow):**
   - Overlays clean graphic banners for mentioned URLs (e.g., `costycnc.it`).
   - Appends a dynamic branded outro card pulling live imagery from CostyCNC.
   - Generates or mixes royalty-free background music with **automatic audio ducking** (lowers music volume whenever the voice speaks).
5. **Complete YouTube Publishing Kit:** Automatically exports the final rendered video (`CostyCNC_Tutorial_Pronto.mp4`), synced subtitles (`subtitles_EN.srt`), and an SEO text file (`descrizione_youtube.txt`) containing title ideas, video description, and relevant links scraped from `costycnc.it`.

---

## 📂 Repository Structure
* `genera_player_html.py` — Analyzes the video and builds the interactive HTML player to review cuts and translations.
* `doppiaggio_costycnc.py` — Runs the full video editing, voiceover generation, audio mixing, and YouTube SEO export.
* `prompt.txt` — Plain-text file containing technical context and instructions for the current tutorial.

---

## 🚀 How to Run on Google Colab

### 1. Set Up Your API Key
1. Open Google Colab (`colab.research.google.com`).
2. Click the **Key icon (Secrets)** on the left sidebar.
3. Add a new secret named `GEMINI_API_KEY`, paste your Google AI Studio API key, and toggle **Notebook access** on.

### 2. Upload Your Source Files
In the Colab left sidebar (folder icon), upload:
* `video.mp4` (your raw tutorial video)
* `prompt.txt` (technical context and instructions for the video)
* `music.mp3` *(optional: if omitted, an ambient background track is generated automatically)*

### 3. Step A — Preview & Edit Cuts (Recommended)
Paste and run in a Colab cell (replace `YOUR_USERNAME` with your GitHub username and `*` with `.`):

```python
!pip install -q google-genai pydantic
!wget -q -O genera_player_html.py "https://raw.githubusercontent.com/YOUR_USERNAME/costycnc-auto-dubbing/main/genera_player_html.py"
import genera_player_html
genera_player_html.genera_player_html()
```

Download `anteprima.html`, place it in the same folder as `video.mp4` on your computer, and open it in your browser to review the cuts and subtitles. If you edit any lines, click **Scarica JSON Corretto** (`piano_approvato.json`) and upload it back to Colab.

### 4. Step B — Final Video Rendering & Dubbing
Paste and run in a Colab cell (replace `YOUR_USERNAME` with your GitHub username and `*` with `.`):

```python
!pip install -q google-genai pydantic piper-tts pydub pillow beautifulsoup4 requests
!apt-get -qq install -y ffmpeg fonts-dejavu-core
!wget -q -O doppiaggio_costycnc.py "https://raw.githubusercontent.com/YOUR_USERNAME/costycnc-auto-dubbing/main/doppiaggio_costycnc.py"
import doppiaggio_costycnc
doppiaggio_costycnc.run_all()
```

Once finished, Colab will automatically download:
* `CostyCNC_Tutorial_Pronto.mp4`
* `subtitles_EN.srt`
* `descrizione_youtube.txt`
