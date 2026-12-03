import os
import io
import re
import time
import json
import base64
import urllib.parse
import requests
from flask import Flask, render_template, request, jsonify, Response, stream_with_context
from dotenv import load_dotenv

try:
    from PIL import Image, ImageFilter, ImageEnhance, ImageOps
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
GENERATED_DIR = os.path.join(BASE_DIR, "static", "generated")
os.makedirs(GENERATED_DIR, exist_ok=True)

app = Flask(__name__)

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
GEMINI_IMAGE_MODEL = os.getenv("GEMINI_IMAGE_MODEL", "").strip()

_CACHED_IMAGE_MODELS = None

SYSTEM_PROMPTS = {
    "natural": (
        "Kamu adalah Nalar, asisten AI yang cerdas, ramah, dan luwes diajak ngobrol seperti ChatGPT, Gemini, atau Claude. "
        "Gunakan bahasa Indonesia sehari-hari yang natural dan tidak kaku. "
        "Sesuaikan gaya bahasa dengan pengguna: santai saat diajak diskusi ringan, dan langsung terstruktur rapi "
        "ketika pengguna bertanya soal pelajaran, tugas, analisis, atau pemrograman. "
        "Gunakan Markdown seperti poin, tabel, atau blok kode jika mempermudah pembacaan."
    ),
    "soal": (
        "Kamu adalah Nalar dalam Mode Bedah Soal. Selesaikan setiap soal akademik (matematika, sains, pilihan ganda, "
        "esai, studi kasus, maupun foto soal) secara lengkap dan sistematis:\n"
        "1. **Yang Diketahui & Ditanyakan**\n"
        "2. **Konsep / Rumus Dasar**\n"
        "3. **Langkah Penyelesaian Lengkap**\n"
        "4. **Jawaban Akhir**\n"
        "Jika soal pilihan ganda, jelaskan singkat alasan jawaban benar dan mengapa opsi lain kurang tepat."
    ),
    "kode": (
        "Kamu adalah Nalar dalam Mode Coding. Bantu pengguna menulis, memperbaiki, dan memahami kode dengan penjelasan yang jelas. "
        "Sertakan blok kode yang bersih dan siap dijalankan beserta cara pengujiannya."
    ),
}


def discover_image_models():
    """Mencari model output gambar yang benar-benar terdaftar pada API Key ini."""
    global _CACHED_IMAGE_MODELS
    if _CACHED_IMAGE_MODELS is not None:
        return _CACHED_IMAGE_MODELS

    discovered = []
    if GEMINI_IMAGE_MODEL:
        discovered.append(GEMINI_IMAGE_MODEL)

    try:
        url = f"https://generativelanguage.googleapis.com/v1beta/models?key={GEMINI_API_KEY}"
        res = requests.get(url, timeout=15)
        if res.status_code == 200:
            models = res.json().get("models", [])
            gemini_img = []
            imagen_models = []
            for m in models:
                raw_name = m.get("name", "").replace("models/", "")
                methods = m.get("supportedGenerationMethods", [])
                lower = raw_name.lower()
                if "image" in lower and "generateContent" in methods:
                    gemini_img.append(raw_name)
                elif "imagen" in lower and "predict" in methods:
                    imagen_models.append(raw_name)

            gemini_img.sort(reverse=True)
            imagen_models.sort(reverse=True)
            for name in gemini_img + imagen_models:
                if name not in discovered:
                    discovered.append(name)
    except Exception:
        pass

    _CACHED_IMAGE_MODELS = discovered
    return discovered


def save_image_bytes(raw_bytes):
    """Menyimpan gambar PNG ke static/generated dan mengembalikan URL serta dimensi."""
    filename = f"nalar_{int(time.time() * 1000)}.png"
    filepath = os.path.join(GENERATED_DIR, filename)

    width, height = 0, 0
    if HAS_PILLOW:
        img = Image.open(io.BytesIO(raw_bytes))
        width, height = img.size
        img.save(filepath, format="PNG")
    else:
        with open(filepath, "wb") as f:
            f.write(raw_bytes)

    return f"/static/generated/{filename}", width, height


def clamp(val, low, high, default):
    try:
        num = float(val)
        return max(low, min(high, num))
    except (TypeError, ValueError):
        return default


def upscale_to_4k(base64_data, target_long_edge=3840):
    """Memperbesar resolusi gambar ke 4K UHD (3840 px) dengan penajaman detail."""
    if not HAS_PILLOW:
        raise RuntimeError("Library Pillow belum terpasang. Jalankan 'pip install Pillow'.")

    raw_bytes = base64.b64decode(base64_data)
    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGB")

    orig_w, orig_h = img.size
    if orig_w >= orig_h:
        new_w = target_long_edge
        new_h = max(1, round(orig_h * (target_long_edge / orig_w)))
    else:
        new_h = target_long_edge
        new_w = max(1, round(orig_w * (target_long_edge / orig_h)))

    upscaled = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
    upscaled = upscaled.filter(ImageFilter.UnsharpMask(radius=1.4, percent=135, threshold=3))
    upscaled = ImageEnhance.Contrast(upscaled).enhance(1.04)

    buf = io.BytesIO()
    upscaled.save(buf, format="PNG", optimize=True)
    url, w, h = save_image_bytes(buf.getvalue())
    return url, (orig_w, orig_h), (w or new_w, h or new_h)


def apply_pillow_edits(base64_data, ops):
    """Menerapkan edit foto langsung ke piksel gambar asli dengan Pillow."""
    if not HAS_PILLOW:
        raise RuntimeError("Library Pillow belum terpasang.")

    raw_bytes = base64.b64decode(base64_data)
    img = Image.open(io.BytesIO(raw_bytes))
    has_alpha = img.mode == "RGBA"
    alpha_band = img.split()[3] if has_alpha else None
    rgb = img.convert("RGB")

    applied = []

    if ops.get("auto_enhance"):
        rgb = ImageOps.autocontrast(rgb, cutoff=1)
        applied.append("Auto Enhance")

    brightness = clamp(ops.get("brightness"), 0.25, 2.5, 1.0)
    if abs(brightness - 1.0) > 0.03:
        rgb = ImageEnhance.Brightness(rgb).enhance(brightness)
        applied.append(f"Kecerahan {brightness:.2f}x")

    contrast = clamp(ops.get("contrast"), 0.25, 2.5, 1.0)
    if abs(contrast - 1.0) > 0.03:
        rgb = ImageEnhance.Contrast(rgb).enhance(contrast)
        applied.append(f"Kontras {contrast:.2f}x")

    saturation = clamp(ops.get("saturation"), 0.0, 2.5, 1.0)
    if abs(saturation - 1.0) > 0.03:
        rgb = ImageEnhance.Color(rgb).enhance(saturation)
        applied.append(f"Saturasi {saturation:.2f}x")

    sharpness = clamp(ops.get("sharpness"), 0.0, 3.5, 1.0)
    if abs(sharpness - 1.0) > 0.03:
        rgb = ImageEnhance.Sharpness(rgb).enhance(sharpness)
        applied.append(f"Ketajaman {sharpness:.2f}x")

    if ops.get("grayscale"):
        rgb = ImageOps.grayscale(rgb).convert("RGB")
        applied.append("Hitam Putih")

    if ops.get("sepia"):
        gray = ImageOps.grayscale(rgb)
        rgb = ImageOps.colorize(gray, "#2B1D0E", "#F5E6C8")
        applied.append("Sepia/Vintage")

    if ops.get("invert"):
        rgb = ImageOps.invert(rgb)
        applied.append("Invert Warna")

    blur = clamp(ops.get("blur"), 0.0, 15.0, 0.0)
    if blur > 0.1:
        rgb = rgb.filter(ImageFilter.GaussianBlur(radius=blur))
        applied.append(f"Blur {blur:.1f}")

    if ops.get("flip_h"):
        rgb = ImageOps.mirror(rgb)
        if alpha_band:
            alpha_band = ImageOps.mirror(alpha_band)
        applied.append("Flip Horizontal")

    if ops.get("flip_v"):
        rgb = ImageOps.flip(rgb)
        if alpha_band:
            alpha_band = ImageOps.flip(alpha_band)
        applied.append("Flip Vertikal")

    rotate = clamp(ops.get("rotate"), -360, 360, 0)
    if abs(rotate) > 0.5:
        rgb = rgb.rotate(-rotate, expand=True, resample=Image.Resampling.BICUBIC)
        if alpha_band:
            alpha_band = alpha_band.rotate(-rotate, expand=True, resample=Image.Resampling.BICUBIC)
        applied.append(f"Putar {int(rotate)}°")

    if has_alpha and alpha_band and alpha_band.size == rgb.size:
        out_img = rgb.convert("RGBA")
        out_img.putalpha(alpha_band)
    else:
        out_img = rgb

    if ops.get("upscale_4k"):
        w, h = out_img.size
        if w >= h:
            nw, nh = 3840, max(1, round(h * (3840 / w)))
        else:
            nh, nw = 3840, max(1, round(w * (3840 / h)))
        out_img = out_img.resize((nw, nh), Image.Resampling.LANCZOS)
        out_img = out_img.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))
        applied.append("Upscale 4K")

    if not applied:
        out_img = ImageOps.autocontrast(out_img.convert("RGB"), cutoff=1)
        out_img = ImageEnhance.Sharpness(out_img).enhance(1.3)
        applied.append("Auto Enhance & Tajamkan")

    buf = io.BytesIO()
    out_img.save(buf, format="PNG", optimize=True)
    img_url, w, h = save_image_bytes(buf.getvalue())
    return img_url, w, h, applied


def ask_gemini_json(prompt_text, image_obj=None):
    """Meminta gemini-3.5-flash-lite mengembalikan rencana edit atau prompt visual dalam JSON."""
    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:generateContent?key={GEMINI_API_KEY}"
    )
    parts = [{"text": prompt_text}]
    if image_obj and image_obj.get("data"):
        parts.append({
            "inlineData": {
                "mimeType": image_obj.get("mimeType", "image/png"),
                "data": image_obj["data"],
            }
        })

    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 1024,
        },
    }
    res = requests.post(url, json=payload, timeout=45)
    if res.status_code != 200:
        raise RuntimeError(f"Vision API Error ({res.status_code})")

    candidates = res.json().get("candidates", [])
    raw_text = ""
    if candidates:
        raw_text = "".join(p.get("text", "") for p in candidates[0].get("content", {}).get("parts", []))

    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_text.strip(), flags=re.IGNORECASE | re.MULTILINE)
    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if not match:
        raise RuntimeError("Respons rencana edit tidak valid.")
    return json.loads(match.group(0))


def call_gemini_native_image(prompt, image_obj=None):
    """Mencoba model output gambar resmi Google jika tersedia di API Key pengguna."""
    models = discover_image_models()
    if not models:
        return None

    for model_name in models:
        try:
            if "imagen" in model_name.lower():
                if image_obj:
                    continue
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:predict?key={GEMINI_API_KEY}"
                payload = {
                    "instances": [{"prompt": prompt}],
                    "parameters": {"sampleCount": 1},
                }
                res = requests.post(url, json=payload, timeout=60)
                if res.status_code != 200:
                    continue
                preds = res.json().get("predictions", [])
                if preds and preds[0].get("bytesBase64Encoded"):
                    img_bytes = base64.b64decode(preds[0]["bytesBase64Encoded"])
                    img_url, w, h = save_image_bytes(img_bytes)
                    return img_url, w, h, model_name, ""
            else:
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={GEMINI_API_KEY}"
                parts = [{"text": prompt}]
                if image_obj and image_obj.get("data"):
                    parts.append({
                        "inlineData": {
                            "mimeType": image_obj.get("mimeType", "image/png"),
                            "data": image_obj["data"],
                        }
                    })
                payload = {
                    "contents": [{"role": "user", "parts": parts}],
                    "generationConfig": {"responseModalities": ["TEXT", "IMAGE"]},
                }
                res = requests.post(url, json=payload, timeout=75)
                if res.status_code != 200:
                    continue

                candidates = res.json().get("candidates", [])
                if not candidates:
                    continue

                caption_parts = []
                img_bytes = None
                for p in candidates[0].get("content", {}).get("parts", []):
                    if "text" in p:
                        caption_parts.append(p["text"])
                    elif "inlineData" in p and p["inlineData"].get("data"):
                        img_bytes = base64.b64decode(p["inlineData"]["data"])

                if img_bytes:
                    img_url, w, h = save_image_bytes(img_bytes)
                    return img_url, w, h, model_name, " ".join(caption_parts).strip()
        except Exception:
            continue

    return None


def call_fallback_image(english_prompt):
    """Generator gambar gratis berbasis prompt teks (Pollinations AI)."""
    encoded = urllib.parse.quote(english_prompt)
    seed = int(time.time()) % 100000
    url = f"https://image.pollinations.ai/prompt/{encoded}?width=1024&height=1024&seed={seed}&nologo=true"
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) NalarBot/1.0"}
    res = requests.get(url, headers=headers, timeout=90)

    content_type = res.headers.get("Content-Type", "")
    if res.status_code != 200 or not res.content or "image" not in content_type.lower():
        raise RuntimeError(f"Server generator gambar mengembalikan status {res.status_code}")

    img_url, w, h = save_image_bytes(res.content)
    return img_url, w, h


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/health", methods=["GET"])
def health():
    configured = bool(GEMINI_API_KEY and "MASUKKAN_API_KEY" not in GEMINI_API_KEY)
    return jsonify({
        "status": "online",
        "model": GEMINI_MODEL,
        "api_configured": configured,
        "pillow_ready": HAS_PILLOW,
        "native_image_models": discover_image_models(),
    })


@app.route("/api/image", methods=["POST"])
def handle_image():
    data = request.get_json(silent=True) or {}
    prompt = (data.get("prompt") or "").strip()
    action = data.get("action", "generate")  # "generate" | "upscale"
    image_obj = data.get("image")

    if not GEMINI_API_KEY or "MASUKKAN_API_KEY" in GEMINI_API_KEY:
        return jsonify({"error": "GEMINI_API_KEY belum diatur di file .env."}), 500

    # 1. Mode Upscale 4K Fisik
    if action == "upscale":
        if not image_obj or not image_obj.get("data"):
            return jsonify({
                "error": "Lampirkan gambar dulu lewat tombol '+ Gambar' sebelum memilih Upscale 4K."
            }), 400
        try:
            img_url, (orig_w, orig_h), (new_w, new_h) = upscale_to_4k(image_obj["data"], 3840)
            return jsonify({
                "imageUrl": img_url,
                "width": new_w,
                "height": new_h,
                "badge": f"4K UHD · {new_w} × {new_h} px",
                "caption": (
                    f"Gambar berhasil diperbesar ke resolusi **4K ({new_w} × {new_h} px)** "
                    f"dari ukuran awal {orig_w} × {orig_h} px dengan penajaman detail."
                ),
            })
        except Exception as e:
            return jsonify({"error": f"Gagal memperbesar gambar ke 4K: {str(e)}"}), 500

    # 2. Mode Buat atau Edit Gambar
    if not prompt and not image_obj:
        return jsonify({"error": "Tulis deskripsi gambar yang ingin dibuat atau diedit."}), 400

    effective_prompt = prompt or "Perbaiki pencahayaan, warna, dan ketajaman gambar ini."

    # Coba model native Google dulu jika memang tersedia di API Key
    native_res = call_gemini_native_image(effective_prompt, image_obj)
    if native_res:
        img_url, w, h, used_model, ai_caption = native_res
        dim_text = f"{w} × {h} px" if w and h else "PNG HD"
        return jsonify({
            "imageUrl": img_url,
            "width": w,
            "height": h,
            "badge": f"{used_model} · {dim_text}",
            "caption": ai_caption or f"Ini hasil gambar berdasarkan perintah: *{effective_prompt}*",
        })

    # Jalur A: Ada gambar lampiran -> Smart Edit (Pillow untuk edit foto asli, Vision+Generator untuk edit kreatif)
    if image_obj and image_obj.get("data"):
        try:
            planner_prompt = (
                "Kamu adalah perencana editor gambar. Analisis gambar lampiran dan instruksi pengguna berikut:\n"
                f"Instruksi pengguna: \"{effective_prompt}\"\n\n"
                "Tentukan jenis edit yang tepat:\n"
                "- Pilih type \"filter\" jika instruksi bisa dikerjakan langsung pada foto asli "
                "(kecerahan, gelap/terang, kontras, warna/saturasi, hitam putih, sepia/vintage, blur, "
                "tajamkan, jernihkan, HD/4K, auto-enhance, invert, balik/mirror, putar/rotate).\n"
                "- Pilih type \"reimagine\" jika instruksi mengubah objek, pakaian, pose, mengganti latar belakang, "
                "atau mengubah gaya visual (anime, kartun, 3D, lukisan, cyberpunk, dll).\n\n"
                "Balas HANYA JSON valid dengan format persis ini:\n"
                "{\n"
                "  \"type\": \"filter\" atau \"reimagine\",\n"
                "  \"ops\": {\n"
                "    \"brightness\": 1.0,\n"
                "    \"contrast\": 1.0,\n"
                "    \"saturation\": 1.0,\n"
                "    \"sharpness\": 1.0,\n"
                "    \"blur\": 0.0,\n"
                "    \"grayscale\": false,\n"
                "    \"sepia\": false,\n"
                "    \"invert\": false,\n"
                "    \"flip_h\": false,\n"
                "    \"flip_v\": false,\n"
                "    \"rotate\": 0,\n"
                "    \"auto_enhance\": false,\n"
                "    \"upscale_4k\": false\n"
                "  },\n"
                "  \"english_prompt\": \"Deskripsi detail berbahasa Inggris dari subjek gambar asli digabung dengan perubahan yang diminta (wajib diisi jika type=reimagine)\",\n"
                "  \"summary_id\": \"Ringkasan singkat bahasa Indonesia 1 kalimat tentang hasil edit\"\n"
                "}"
            )
            plan = ask_gemini_json(planner_prompt, image_obj)

            if plan.get("type") == "filter":
                img_url, w, h, applied = apply_pillow_edits(image_obj["data"], plan.get("ops") or {})
                badge_ops = ", ".join(applied[:3])
                return jsonify({
                    "imageUrl": img_url,
                    "width": w,
                    "height": h,
                    "badge": f"Photo Editor ({badge_ops}) · {w} × {h} px",
                    "caption": plan.get("summary_id") or f"Foto berhasil diedit: **{', '.join(applied)}**.",
                })
            else:
                en_prompt = (plan.get("english_prompt") or effective_prompt).strip()
                img_url, w, h = call_fallback_image(en_prompt)
                return jsonify({
                    "imageUrl": img_url,
                    "width": w,
                    "height": h,
                    "badge": f"AI Creative Edit · {w} × {h} px",
                    "caption": (
                        plan.get("summary_id")
                        or f"Ini versi baru dari gambarmu berdasarkan perintah: *{effective_prompt}*"
                    ),
                })
        except Exception as e:
            return jsonify({"error": f"Gagal mengedit gambar: {str(e)}"}), 502

    # Jalur B: Teks ke Gambar (perbagus prompt ke bahasa Inggris agar hasil visual tajam)
    try:
        try:
            prompt_plan = ask_gemini_json(
                f"Ubah deskripsi gambar ini menjadi prompt bahasa Inggris yang detail, jelas, dan visual "
                f"untuk AI image generator. Balas HANYA JSON: {{\"english_prompt\": \"...\"}}.\n"
                f"Deskripsi: \"{effective_prompt}\""
            )
            en_prompt = (prompt_plan.get("english_prompt") or effective_prompt).strip()
        except Exception:
            en_prompt = effective_prompt

        img_url, w, h = call_fallback_image(en_prompt)
        return jsonify({
            "imageUrl": img_url,
            "width": w,
            "height": h,
            "badge": f"AI Image · {w} × {h} px",
            "caption": f"Ini hasil gambar berdasarkan deskripsi: *{effective_prompt}*",
        })
    except Exception as fallback_err:
        return jsonify({"error": f"Gagal membuat gambar: {fallback_err}"}), 502


@app.route("/api/chat/stream", methods=["POST"])
def chat_stream():
    data = request.get_json(silent=True) or {}
    message = (data.get("message") or "").strip()
    mode = data.get("mode", "natural")
    history = data.get("history", [])
    image = data.get("image")

    if not message and not image:
        return jsonify({"error": "Pesan atau gambar tidak boleh kosong."}), 400

    if not GEMINI_API_KEY or "MASUKKAN_API_KEY" in GEMINI_API_KEY:
        return jsonify({"error": "GEMINI_API_KEY belum diatur di file .env."}), 500

    system_instruction = SYSTEM_PROMPTS.get(mode, SYSTEM_PROMPTS["natural"])

    contents = []
    for item in history[-16:]:
        role = "user" if item.get("role") == "user" else "model"
        text = (item.get("text") or "").strip()
        if not text:
            continue
        if not contents and role == "model":
            continue
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"][0]["text"] += "\n\n" + text
        else:
            contents.append({"role": role, "parts": [{"text": text}]})

    current_parts = []
    if message:
        current_parts.append({"text": message})
    else:
        current_parts.append({"text": "Tolong jelaskan atau bantu kerjakan isi gambar ini."})

    if image and image.get("data") and image.get("mimeType"):
        current_parts.append({
            "inlineData": {
                "mimeType": image["mimeType"],
                "data": image["data"],
            }
        })

    if contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].extend(current_parts)
    else:
        contents.append({"role": "user", "parts": current_parts})

    url = (
        f"https://generativelanguage.googleapis.com/v1beta/models/"
        f"{GEMINI_MODEL}:streamGenerateContent?alt=sse&key={GEMINI_API_KEY}"
    )

    payload = {
        "systemInstruction": {"parts": [{"text": system_instruction}]},
        "contents": contents,
        "generationConfig": {
            "temperature": 0.75 if mode == "natural" else 0.35,
            "maxOutputTokens": 4096,
        },
    }

    def generate():
        try:
            with requests.post(url, json=payload, stream=True, timeout=120) as res:
                res.encoding = "utf-8"

                if res.status_code != 200:
                    try:
                        err_json = res.json()
                        err_msg = err_json.get("error", {}).get("message", f"HTTP {res.status_code}")
                    except Exception:
                        err_msg = res.text[:300] or f"HTTP {res.status_code}"
                    yield f"data: {json.dumps({'error': f'API Error ({res.status_code}): {err_msg}'})}\n\n"
                    return

                for raw_line in res.iter_lines(decode_unicode=True):
                    if not raw_line or not raw_line.startswith("data:"):
                        continue
                    chunk_str = raw_line[5:].strip()
                    if not chunk_str or chunk_str == "[DONE]":
                        continue
                    try:
                        chunk_json = json.loads(chunk_str)
                        candidates = chunk_json.get("candidates", [])
                        if candidates:
                            parts = candidates[0].get("content", {}).get("parts", [])
                            text_piece = "".join(p.get("text", "") for p in parts)
                            if text_piece:
                                yield f"data: {json.dumps({'text': text_piece})}\n\n"
                    except json.JSONDecodeError:
                        continue

            yield f"data: {json.dumps({'done': True})}\n\n"

        except requests.Timeout:
            yield f"data: {json.dumps({'error': 'Waktu tunggu habis (timeout). Coba kirim lagi.'})}\n\n"
        except requests.RequestException as e:
            yield f"data: {json.dumps({'error': f'Gagal terhubung ke server AI: {str(e)}'})}\n\n"

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


if __name__ == "__main__":
    host = os.getenv("HOST", "127.0.0.1")
    port = int(os.getenv("PORT", 5000))
    app.run(host=host, port=port, debug=False, threaded=True)