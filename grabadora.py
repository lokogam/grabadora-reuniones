"""
Grabadora de reuniones para Windows
-----------------------------------
- Graba tu micrófono y el audio del PC (la otra persona) al mismo tiempo.
- Guarda el audio EN DISCO mientras graba (cada ~1 segundo): si se va la luz
  solo se pierde un par de segundos, y al abrir el programa se recupera.
- Lo transcribe en español EN VIVO (se ve en pantalla y se va guardando en
  transcripcion_vivo.txt) y al detener hace una pasada final más cuidada.
- Todo gratis y sin internet, con Whisper.
- Separa lo que dijiste TÚ y lo que dijo LA OTRA PERSONA.
- Vive en la bandeja de Windows (junto al reloj) y se controla con atajos de
  teclado sin abrir ventanas:  Ctrl+Alt+G  grabar/detener,  Ctrl+Alt+P  pausar.
- Puede arrancar sola con Windows, escondida en la bandeja.

Todo se guarda en:  Documentos\\Reuniones grabadas
"""
import ctypes
import datetime
import gc
import json
import os
import queue
import random
import shutil
import subprocess
import sys
import threading
import time
import wave
from ctypes import wintypes
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog

try:
    # soundcard se importa PRIMERO, antes que todo lo demás, para que
    # prepare el audio de Windows a su manera (si no, da "Error 0x100000001").
    import soundcard as sc
    import numpy as np
except ImportError:
    tk.Tk().withdraw()
    messagebox.showerror("Falta instalar", "Primero ejecuta 'instalar.bat'.")
    raise SystemExit

try:
    # Icono en la bandeja y notificaciones. Si falta, el programa funciona igual (sin bandeja).
    import pystray
    from PIL import Image, ImageDraw
except ImportError:
    pystray = None

# ----------------------------- Ajustes -----------------------------
SR = 16000            # calidad del audio (16 kHz es lo ideal para transcribir)
BLOQUE = 1600         # 0.1 segundos por bloque
TEMA_PREDETERMINADO = "oscuro"   # "oscuro" o "claro"
TEMAS = {
    "oscuro": dict(fondo="#1e1f22", panel="#2b2d31", campo="#25272b", texto="#e8e8ea",
                   suave="#9aa0a6", borde="#3a3d43", boton="#34373d", boton_activo="#454950",
                   seleccion="#2f6fd6", rojo="#ff6b6b", verde="#5cd17a", ambar="#f0b429",
                   yo="#6fb3ff", otra="#ffb066"),
    "claro": dict(fondo="#f3f3f5", panel="#e4e4e8", campo="#ffffff", texto="#1b1b1f",
                  suave="#666666", borde="#c4c4ca", boton="#e4e4e8", boton_activo="#d4d4da",
                  seleccion="#2f6fd6", rojo="#d00000", verde="#1a8a1a", ambar="#9a6700",
                  yo="#0b5cad", otra="#a14b00"),
}
MODELO = "small"     # "base" = más rápido, "small" = equilibrado, "medium" = más preciso
CARPETA_PREDETERMINADA = os.path.join(os.path.expanduser("~"), "Documents", "Reuniones grabadas")

# Atajos de teclado globales (funcionan aunque la ventana esté cerrada o escondida).
# Se cambian en ⚙ Configuración.
ATAJO_GRABAR = "ctrl+alt+g"   # empezar / detener
ATAJO_PAUSA = "ctrl+alt+p"    # pausar / reanudar

# La configuración vive en un sitio fijo (AppData), así la carpeta de reuniones se puede cambiar.
DIR_CONFIG = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "GrabadoraReuniones")
RUTA_CONFIG = os.path.join(DIR_CONFIG, "config.json")

# Valores por defecto de ⚙ Configuración.
PREDETERMINADOS = {
    "transcribir_auto": True,    # transcribir solo al terminar de grabar
    "en_vivo": True,             # transcripción en vivo mientras se graba
    "modelo": MODELO,
    "idioma": "es",              # "es", "en" o "auto"
    "nombre_yo": "Yo",
    "nombre_otra": "Otra persona",
    "separar_voces": False,      # separar a los demás en Persona 1, Persona 2… (necesita sherpa-onnx)
    "umbral_voces": 0.5,         # más alto = separa más (más personas); más bajo = junta más
}
# Modelo de huellas de voz (25 MB). Se descarga solo la primera vez que se separan voces.
URL_MODELO_VOZ = ("https://github.com/k2-fsa/sherpa-onnx/releases/download/"
                  "speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx")
MODELOS = (("base", "base: rápido, menos preciso"),
           ("small", "small: equilibrado (recomendado)"),
           ("medium", "medium: más preciso, más lento (descarga ~1,5 GB)"))
IDIOMAS = (("es", "Español"), ("en", "Inglés"), ("auto", "Detectar automáticamente"))
SIN_TRANSCRIBIR = "Sin transcribir: pulsa ▶ Transcribir"
# Frases que Whisper "inventa" cuando hay silencio o música: se descartan.
ALUCINACIONES = ("amara.org", "subtítulos realizados por", "subtítulos por la comunidad")


def leer_config():
    try:
        with open(RUTA_CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def guardar_config(**cambios):
    os.makedirs(DIR_CONFIG, exist_ok=True)
    cfg = leer_config()
    cfg.update(cambios)
    with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def ajuste(clave):
    return leer_config().get(clave, PREDETERMINADOS.get(clave))


def _migrar_config():
    """Antes config.json estaba dentro de la carpeta de reuniones: se copia a AppData una vez."""
    vieja = os.path.join(CARPETA_PREDETERMINADA, "config.json")
    if not os.path.exists(RUTA_CONFIG) and os.path.exists(vieja):
        os.makedirs(DIR_CONFIG, exist_ok=True)
        shutil.copyfile(vieja, RUTA_CONFIG)


_migrar_config()
CARPETA = leer_config().get("carpeta") or CARPETA_PREDETERMINADA
try:
    os.makedirs(CARPETA, exist_ok=True)
except OSError:  # p. ej. un disco que ya no está conectado
    CARPETA = CARPETA_PREDETERMINADA
    os.makedirs(CARPETA, exist_ok=True)


def nombres_pistas():
    return {"mic": ajuste("nombre_yo") or "Yo", "sistema": ajuste("nombre_otra") or "Otra persona"}


def idioma_whisper():
    idioma = ajuste("idioma")
    return None if idioma == "auto" else idioma


def es_alucinacion(texto):
    t = texto.lower()
    return any(a in t for a in ALUCINACIONES)


RUTA_MODELO_VOZ = os.path.join(DIR_CONFIG, "modelos", "voz_wespeaker.onnx")


def hay_separador_voces():
    import importlib.util
    return importlib.util.find_spec("sherpa_onnx") is not None


def agrupar_huellas(H, umbral):
    """Junta las huellas de voz más parecidas (coseno con el promedio de cada grupo)
    mientras se parezcan más que 'umbral'. Devuelve listas de índices."""
    grupos = [[i] for i in range(len(H))]
    centros = H.copy()
    while len(grupos) > 1:
        sim = centros @ centros.T
        np.fill_diagonal(sim, -1)
        i, j = np.unravel_index(int(sim.argmax()), sim.shape)
        if sim[i, j] < umbral:
            break
        grupos[i] += grupos[j]
        c = H[grupos[i]].mean(0)
        centros[i] = c / np.linalg.norm(c)
        del grupos[j]
        centros = np.delete(centros, j, 0)
    return grupos


def separar_voces(audio, frases, revisar, avisar_estado):
    """Dice quién dijo cada frase del audio del PC: [1, 1, 2, 1, 3…] (1 = quien más habla).
    Saca una huella de voz por frase y agrupa las que se parecen. ~1-2 min por hora de audio."""
    import sherpa_onnx
    if not os.path.exists(RUTA_MODELO_VOZ):
        import urllib.request
        avisar_estado("Descargando el modelo de voces (25 MB, solo la 1.ª vez)…")
        os.makedirs(os.path.dirname(RUTA_MODELO_VOZ), exist_ok=True)
        urllib.request.urlretrieve(URL_MODELO_VOZ, RUTA_MODELO_VOZ + ".tmp")
        os.replace(RUTA_MODELO_VOZ + ".tmp", RUTA_MODELO_VOZ)
    avisar_estado("Separando las voces de los demás…")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=RUTA_MODELO_VOZ, num_threads=4))
    indices, huellas = [], []
    for k, (inicio, fin, _) in enumerate(frases):
        revisar()
        trozo = audio[int(inicio * SR):int(fin * SR)]
        if len(trozo) < SR:  # menos de 1 s: la huella no es fiable
            continue
        s = extractor.create_stream()
        s.accept_waveform(SR, trozo)
        s.input_finished()
        v = np.array(extractor.compute(s), np.float32)
        indices.append(k)
        huellas.append(v / (np.linalg.norm(v) or 1.0))
    if not huellas:
        return [1] * len(frases)
    H = np.stack(huellas)
    grupos = agrupar_huellas(H, float(ajuste("umbral_voces")))
    duracion = lambda g: sum(frases[indices[i]][1] - frases[indices[i]][0] for i in g)
    # Un "grupo" de 1-2 frases y pocos segundos suele ser una tos, un ruido o una frase
    # cortada, no una persona nueva: esas frases pasan a la persona más parecida.
    grandes = [g for g in grupos if len(g) >= 3 or duracion(g) >= 15]
    if grandes and len(grandes) < len(grupos):
        centros = np.stack([H[g].mean(0) for g in grandes])
        centros /= np.linalg.norm(centros, axis=1, keepdims=True)
        for g in grupos:
            if not any(g is x for x in grandes):
                for i in g:
                    grandes[int((centros @ H[i]).argmax())].append(i)
        grupos = grandes
    grupos.sort(key=lambda g: -duracion(g))
    persona = {indices[i]: p for p, g in enumerate(grupos, start=1) for i in g}
    resultado, anterior = [], 1
    for k in range(len(frases)):
        anterior = persona.get(k, anterior)  # frase muy corta: la misma persona de antes
        resultado.append(anterior)
    return resultado

TITULO = "Grabadora de reuniones"
RUTA_INICIO = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu",
                           "Programs", "Startup", f"{TITULO}.lnk")
NOMBRE_MUTEX = "Local\\GrabadoraReuniones_Unica"
NOMBRE_EVENTO = "Local\\GrabadoraReuniones_Mostrar"

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.CreateMutexW.restype = wintypes.HANDLE
_k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_k32.CreateEventW.restype = wintypes.HANDLE
_k32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_k32.OpenEventW.restype = wintypes.HANDLE
_k32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_k32.SetEvent.argtypes = [wintypes.HANDLE]
_k32.WaitForSingleObject.restype = wintypes.DWORD
_k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
_k32.GetCurrentThreadId.restype = wintypes.DWORD


# ----------------------------- Utilidades -----------------------------
def iniciar_com():
    """Windows necesita esto para usar el audio desde otros hilos."""
    try:
        ctypes.windll.ole32.CoInitializeEx(None, 0)
    except Exception:
        pass


def fmt_tiempo(seg):
    seg = int(seg)
    return f"{seg // 3600:02d}:{seg % 3600 // 60:02d}:{seg % 60:02d}"


def nombre_aleatorio():
    return f"Reunión {random.randint(1000, 9999)}"


def guardar_wav(ruta, audio_int16):
    with wave.open(ruta, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(audio_int16.tobytes())


def mezclar(mic, sistema):
    """Junta las dos pistas en una. Si tu voz salió muy baja, la sube para que se oiga."""
    mic = mic.astype(np.float32)
    pico = float(np.abs(mic).max()) if len(mic) else 0.0
    if 0.0015 * 32768 < pico < 0.3 * 32768:
        mic = mic * min(0.5 * 32768 / pico, 80.0)
    mezcla = mic + sistema.astype(np.float32)
    return np.clip(mezcla, -32768, 32767).astype(np.int16)


def leer_wav(ruta):
    if not os.path.exists(ruta):
        return np.zeros(0, np.float32)
    with wave.open(ruta, "rb") as w:
        datos = w.readframes(w.getnframes())
    return np.frombuffer(datos, np.int16).astype(np.float32) / 32768.0


def leer_pcm(ruta, desde=0):
    """Lee el audio crudo (int16) que el grabador va guardando, a partir de la muestra 'desde'."""
    if not os.path.exists(ruta):
        return np.zeros(0, np.int16)
    with open(ruta, "rb") as f:
        f.seek(desde * 2)
        datos = f.read()
    return np.frombuffer(datos[:len(datos) // 2 * 2], np.int16)


def igualar_pistas(carpeta):
    """Rellena con silencio la pista más corta para que mic y sistema sigan sincronizadas
    (se usa al reanudar después de una pausa)."""
    rutas = [os.path.join(carpeta, f"{k}.pcm") for k in ("mic", "sistema")]
    tamanos = [os.path.getsize(r) if os.path.exists(r) else 0 for r in rutas]
    mayor = max(tamanos)
    for r, t in zip(rutas, tamanos):
        if t < mayor:
            with open(r, "ab") as f:
                f.write(b"\0" * (mayor - t))


def finalizar_audio(carpeta):
    """Convierte los .pcm que se fueron guardando en los .wav de siempre.
    Sirve para el final normal y también para recuperar una reunión que se cortó."""
    rutas = {k: os.path.join(carpeta, f"{k}.pcm") for k in ("mic", "sistema")}
    pistas = {k: leer_pcm(r) for k, r in rutas.items()}
    n = max(len(a) for a in pistas.values())
    if n:
        for k, a in pistas.items():
            if len(a) < n:
                pistas[k] = np.concatenate([a, np.zeros(n - len(a), np.int16)])
        guardar_wav(os.path.join(carpeta, "mic.wav"), pistas["mic"])
        guardar_wav(os.path.join(carpeta, "sistema.wav"), pistas["sistema"])
        guardar_wav(os.path.join(carpeta, "reunion.wav"),
                    mezclar(pistas["mic"], pistas["sistema"]))
        guardar_info(carpeta, duracion=n / SR)
    # Los .pcm se borran solo cuando los .wav ya quedaron escritos.
    for r in rutas.values():
        if os.path.exists(r):
            os.remove(r)


def listar_mics():
    """Pregunta a Windows qué micrófonos hay conectados AHORA."""
    return [m.name for m in sc.all_microphones() if "Steam" not in m.name]


def elegir_mic(mics, preferido=None):
    if preferido in mics:
        return preferido
    try:
        predet = sc.default_microphone().name
    except Exception:
        predet = mics[0] if mics else ""
    return next((n for n in mics if "Realtek" in n), predet)


def barra_titulo(root, oscuro):
    """Pone la barra de título de Windows en oscuro o claro (Windows 10/11)."""
    try:
        root.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(root.winfo_id())
        valor = ctypes.c_int(1 if oscuro else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(valor),
                                                   ctypes.sizeof(valor))
    except Exception:
        pass


def leer_info(carpeta):
    try:
        with open(os.path.join(carpeta, "info.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def guardar_info(carpeta, **cambios):
    info = leer_info(carpeta) or {}
    info.update(cambios)
    with open(os.path.join(carpeta, "info.json"), "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=2)


# ----------------------------- Una sola copia abierta -----------------------------
_mutex = None


def otra_copia_abierta():
    """True si el programa ya está abierto (p. ej. arrancó con Windows y está en la bandeja)."""
    global _mutex
    _mutex = _k32.CreateMutexW(None, False, NOMBRE_MUTEX)
    return ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS


def pedir_a_la_otra_copia_que_se_muestre():
    ev = _k32.OpenEventW(0x0002, False, NOMBRE_EVENTO)  # EVENT_MODIFY_STATE
    if ev:
        _k32.SetEvent(ev)


def escuchar_otras_copias(al_llamar):
    """Si alguien abre el programa otra vez (icono del escritorio), se muestra esta ventana."""
    ev = _k32.CreateEventW(None, False, False, NOMBRE_EVENTO)

    def bucle():
        while True:
            if _k32.WaitForSingleObject(ev, 0xFFFFFFFF) == 0:
                al_llamar()
    threading.Thread(target=bucle, daemon=True).start()


# ----------------------------- Iniciar con Windows -----------------------------
def inicia_con_windows():
    return os.path.exists(RUTA_INICIO)


def poner_inicio_con_windows(activar):
    """Crea (o quita) el acceso directo en la carpeta Inicio de Windows.
    Arranca con --oculta: sin ventana, solo el icono en la bandeja y los atajos."""
    if not activar:
        if os.path.exists(RUTA_INICIO):
            os.remove(RUTA_INICIO)
        return
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.exists(pyw):
        pyw = sys.executable
    script = os.path.abspath(__file__)
    ps = ("$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:G_LNK);"
          "$s.TargetPath=$env:G_PYW;"
          "$s.Arguments='\"'+$env:G_PY+'\" --oculta';"
          "$s.WorkingDirectory=$env:G_DIR;"
          "$s.IconLocation=\"$env:SystemRoot\\System32\\SndVol.exe,0\";"
          "$s.Save()")
    env = dict(os.environ, G_LNK=RUTA_INICIO, G_PYW=pyw, G_PY=script,
               G_DIR=os.path.dirname(script))
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   env=env, creationflags=0x08000000, check=True, timeout=30)


# ----------------------------- Atajos de teclado globales -----------------------------
_MODIFICADORES = {"alt": 0x1, "ctrl": 0x2, "control": 0x2, "shift": 0x4, "mayus": 0x4, "win": 0x8}
_TECLAS = {"espacio": 0x20, "space": 0x20, "pausa": 0x13, "pause": 0x13, "insert": 0x2D,
           "inicio": 0x24, "home": 0x24, "fin": 0x23, "end": 0x23}


def parsear_atajo(texto):
    """'ctrl+alt+g' -> (modificadores, tecla) para RegisterHotKey."""
    mods, vk = 0x4000, None  # 0x4000 = MOD_NOREPEAT (dejarla apretada no repite)
    for parte in texto.lower().replace(" ", "").split("+"):
        if parte in _MODIFICADORES:
            mods |= _MODIFICADORES[parte]
        elif parte in _TECLAS:
            vk = _TECLAS[parte]
        elif len(parte) == 1 and parte.isalnum():
            vk = ord(parte.upper())
        elif parte[:1] == "f" and parte[1:].isdigit() and 1 <= int(parte[1:]) <= 24:
            vk = 0x6F + int(parte[1:])
    return mods, vk


def bonito(atajo):
    return "+".join(p.capitalize() for p in atajo.replace(" ", "").split("+"))


class Atajos:
    """Registra los atajos en Windows y avisa cuando se aprietan, aunque la ventana
    esté escondida o se esté usando otro programa (Meet, Teams, Zoom…)."""

    def __init__(self, atajos, al_pulsar):
        self.atajos = atajos  # [(accion, "ctrl+alt+g"), ...]
        self.al_pulsar = al_pulsar
        self.fallidos = []
        self.hilo_id = None
        self._listo = threading.Event()
        self.hilo = threading.Thread(target=self._correr, daemon=True)
        self.hilo.start()
        self._listo.wait(3)

    def _correr(self):
        u32 = ctypes.WinDLL("user32", use_last_error=True)
        self.hilo_id = _k32.GetCurrentThreadId()
        registrados = []
        for i, (_, texto) in enumerate(self.atajos, start=1):
            mods, vk = parsear_atajo(texto)
            if vk and u32.RegisterHotKey(None, i, mods, vk):
                registrados.append(i)
            else:
                self.fallidos.append(texto)
        self._listo.set()
        msg = wintypes.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312 and 1 <= msg.wParam <= len(self.atajos):  # WM_HOTKEY
                self.al_pulsar(self.atajos[msg.wParam - 1][0])
        for i in registrados:
            u32.UnregisterHotKey(None, i)

    def parar(self):
        if self.hilo_id:
            ctypes.windll.user32.PostThreadMessageW(self.hilo_id, 0x0012, 0, 0)  # WM_QUIT
            self.hilo.join(2)  # espera a que suelte los atajos antes de registrar otros


def imagen_icono(grabando, pausado):
    """Icono de la bandeja: gris = en espera, rojo = grabando, ámbar = en pausa."""
    color = (232, 160, 32) if pausado else (220, 45, 45) if grabando else (105, 110, 120)
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=color)
    d.rounded_rectangle((24, 12, 40, 38), radius=8, fill="white")   # micrófono
    d.arc((17, 22, 47, 46), 0, 180, fill="white", width=4)
    d.line((32, 46, 32, 53), fill="white", width=4)
    d.line((24, 53, 40, 53), fill="white", width=4)
    return img


class Ayuda:
    """Cartelito que aparece al dejar el mouse encima de un botón."""

    def __init__(self, widget, texto):
        self.widget, self.texto, self.ventana, self.espera = widget, texto, None, None
        widget.bind("<Enter>", self._programar, add="+")
        widget.bind("<Leave>", self._ocultar, add="+")
        widget.bind("<ButtonPress>", self._ocultar, add="+")

    def _programar(self, _e=None):
        self.espera = self.widget.after(450, self._mostrar)

    def _mostrar(self):
        if self.ventana or not self.texto:
            return
        x = self.widget.winfo_rootx() + 10
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.ventana = tk.Toplevel(self.widget)
        self.ventana.wm_overrideredirect(True)
        self.ventana.wm_geometry(f"+{x}+{y}")
        tk.Label(self.ventana, text=self.texto, bg="#111214", fg="#f0f0f0",
                 font=("Segoe UI", 9), padx=8, pady=3).pack()

    def _ocultar(self, _e=None):
        if self.espera:
            self.widget.after_cancel(self.espera)
            self.espera = None
        if self.ventana:
            self.ventana.destroy()
            self.ventana = None


# ----------------------------- Grabación -----------------------------
class Grabador:
    def __init__(self):
        self.activo = False      # los hilos están grabando ahora mismo
        self.pausado = False
        self.errores = []
        self.hilos = []
        self.inicio = 0.0        # cuándo empezó el tramo actual (sin pausas)
        self.acumulado = 0.0     # segundos grabados en tramos anteriores
        self.carpeta = None
        self.mic_nombre = None  # None = el micrófono predeterminado de Windows

    def iniciar(self, carpeta):
        self.carpeta = carpeta
        self.errores = []
        self.acumulado = 0.0
        self.pausado = False
        self._arrancar()

    def _arrancar(self):
        self.activo = True
        self.inicio = time.perf_counter()
        self.hilos = [threading.Thread(target=self._grabar, args=(k,), daemon=True)
                      for k in ("mic", "sistema")]
        for h in self.hilos:
            h.start()

    def _parar_hilos(self):
        self.activo = False
        for h in self.hilos:
            h.join(timeout=2)
        self.acumulado += time.perf_counter() - self.inicio

    def pausar(self):
        if self.activo:
            self._parar_hilos()
            self.pausado = True

    def reanudar(self):
        if self.pausado:
            igualar_pistas(self.carpeta)
            self.pausado = False
            self._arrancar()

    def transcurrido(self):
        return self.acumulado + (time.perf_counter() - self.inicio if self.activo else 0.0)

    def _grabar(self, clave):
        iniciar_com()
        archivo = None
        try:
            if clave == "mic":
                disp = (sc.get_microphone(id=self.mic_nombre) if self.mic_nombre
                        else sc.default_microphone())
            else:
                # "loopback" = escuchar lo que suena por los parlantes/audífonos
                disp = sc.get_microphone(id=str(sc.default_speaker().name), include_loopback=True)
            # El audio se escribe directo a disco (no se acumula en memoria).
            archivo = open(os.path.join(self.carpeta, f"{clave}.pcm"), "ab")
            ultimo_guardado = time.perf_counter()
            total = 0
            with disp.recorder(samplerate=SR) as rec:
                while self.activo:
                    datos = rec.record(numframes=BLOQUE)
                    mono = datos.mean(axis=1) if datos.ndim > 1 else datos
                    # Si hubo silencio total, Windows no manda nada: rellenamos con silencio
                    # para que tu voz y la de la otra persona queden sincronizadas.
                    esperado = int((time.perf_counter() - self.inicio) * SR)
                    hueco = esperado - total - len(mono)
                    if hueco > SR * 0.3:
                        archivo.write(np.zeros(hueco, np.int16).tobytes())
                        total += hueco
                    archivo.write((np.clip(mono, -1, 1) * 32767).astype(np.int16).tobytes())
                    total += len(mono)
                    # Cada ~1 s se fuerza el guardado físico (si no, Windows lo deja en caché).
                    if time.perf_counter() - ultimo_guardado >= 1.0:
                        archivo.flush()
                        os.fsync(archivo.fileno())
                        ultimo_guardado = time.perf_counter()
        except Exception as e:
            nombre = "Micrófono" if clave == "mic" else "Audio del PC"
            self.errores.append(f"{nombre}: {e}")
        finally:
            if archivo:
                try:
                    archivo.flush()
                    os.fsync(archivo.fileno())
                    archivo.close()
                except Exception:
                    pass

    def detener(self):
        if self.activo:
            self._parar_hilos()
        self.pausado = False
        return self.acumulado


# ----------------------------- Transcripción -----------------------------
_modelo = None
_modelo_nombre = None
_candado = threading.Lock()


class Cancelada(Exception):
    """Se pidió ■ Parar transcripción."""


def modelo_cargado():
    return _modelo is not None and _modelo_nombre == ajuste("modelo")


def obtener_modelo():
    """Carga Whisper (el elegido en Configuración). Llamar con _candado tomado."""
    global _modelo, _modelo_nombre
    nombre = ajuste("modelo")
    if _modelo is None or _modelo_nombre != nombre:
        _modelo = None  # suelta el anterior antes de cargar otro
        from faster_whisper import WhisperModel
        _modelo = WhisperModel(nombre, device="cpu", compute_type="int8")
        _modelo_nombre = nombre
    return _modelo


def liberar_modelo():
    """Saca Whisper de la memoria (ocupa ~1-3 GB). Se vuelve a cargar solo cuando haga falta."""
    global _modelo, _modelo_nombre
    if _modelo is not None and _candado.acquire(blocking=False):
        try:
            _modelo = None
            _modelo_nombre = None
            gc.collect()
        finally:
            _candado.release()


def tomar_candado(cancelar):
    """Espera su turno (una transcripción a la vez), pero se rinde si piden parar."""
    while not _candado.acquire(timeout=0.5):
        if cancelar is not None and cancelar.is_set():
            raise Cancelada()


def transcribir_sesion(carpeta, avisar, cancelar=None):
    """Transcribe mic.wav (Yo) y sistema.wav (Otra persona) y los junta por tiempo.
    Si 'cancelar' se activa, se detiene y deja la transcripción anterior como estaba."""
    tomar_candado(cancelar)
    try:
        def revisar():
            if cancelar is not None and cancelar.is_set():
                raise Cancelada()
        revisar()
        if not modelo_cargado():
            guardar_info(carpeta, estado="Cargando modelo (la 1.ª vez se descarga)…")
            avisar()
        modelo = obtener_modelo()
        nombres = nombres_pistas()
        idioma = idioma_whisper()

        info = leer_info(carpeta) or {}
        duracion = max(info.get("duracion", 1), 1)
        separar = bool(ajuste("separar_voces")) and hay_separador_voces()
        partes = []
        frases_pc, audio_pc = [], None  # audio del PC, para separar a las personas
        nota_voces = None
        for archivo, clave in (("mic.wav", "mic"), ("sistema.wav", "sistema")):
            quien = nombres[clave]
            revisar()
            audio = leer_wav(os.path.join(carpeta, archivo))
            pico = float(np.abs(audio).max()) if len(audio) else 0.0
            if len(audio) < SR // 2 or pico < 0.0015:
                continue  # pista vacía o en silencio
            if pico < 0.3:
                # Voz muy baja (p. ej. micrófono de cámara): se sube el volumen
                # solo para transcribir, sin modificar el audio guardado.
                audio = np.clip(audio * min(0.5 / pico, 80.0), -1, 1)
            segmentos, _ = modelo.transcribe(audio, language=idioma, vad_filter=True, beam_size=5)
            ultimo = -1
            etiqueta = "los demás" if clave == "sistema" and separar else quien
            for s in segmentos:
                revisar()
                texto = s.text.strip()
                if texto and not es_alucinacion(texto):
                    if clave == "sistema" and separar:
                        frases_pc.append((s.start, s.end, texto))
                    else:
                        partes.append((s.start, quien, texto))
                pct = min(99, int(s.end / duracion * 100))
                if pct // 5 != ultimo:
                    ultimo = pct // 5
                    guardar_info(carpeta, estado=f"Transcribiendo ({etiqueta}) {pct}%")
                    avisar()
            if clave == "sistema":
                audio_pc = audio

        if frases_pc:
            def estado(texto):
                guardar_info(carpeta, estado=texto)
                avisar()
            try:
                personas = separar_voces(audio_pc, frases_pc, revisar, estado)
                partes += [(ini, f"Persona {p}", texto)
                           for (ini, _fin, texto), p in zip(frases_pc, personas)]
                n = len(set(personas))
                nota_voces = (f"Voces del PC: {n} persona{'s' if n != 1 else ''} distinta"
                              f"{'s' if n != 1 else ''} (separadas por la voz; puede equivocarse)")
            except Cancelada:
                raise
            except Exception as e:  # sin internet para el modelo, etc.: queda como antes
                partes += [(ini, nombres["sistema"], texto) for ini, _fin, texto in frases_pc]
                nota_voces = f"(No se pudieron separar las voces: {e})"

        partes.sort(key=lambda p: p[0])
        fecha = datetime.datetime.fromisoformat(info.get("fecha"))
        lineas = [
            f"Reunión del {fecha:%d/%m/%Y} a las {fecha:%H:%M}",
            f"Duración: {fmt_tiempo(duracion)}",
        ] + ([nota_voces] if nota_voces else []) + [
            "-" * 50,
            "",
        ]
        quien_anterior = None
        for inicio, quien, texto in partes:
            if quien != quien_anterior:
                lineas.append("")
                lineas.append(f"[{fmt_tiempo(inicio)}] {quien}:")
                quien_anterior = quien
            lineas.append(f"    {texto}")
        if not partes:
            lineas.append("(No se detectó voz en la grabación)")

        revisar()
        with open(os.path.join(carpeta, "transcripcion.txt"), "w", encoding="utf-8-sig") as f:
            f.write("\n".join(lineas))
        guardar_info(carpeta, estado="✔ Listo")
        avisar()
    finally:
        _candado.release()


# ----------------------------- Transcripción en vivo -----------------------------
MIN_TROZO = 3 * SR    # no se transcribe menos de 3 s de audio...
MAX_TROZO = 15 * SR   # ...ni se espera más de 15 s sin cortar
NOMBRE_VIVO = "transcripcion_vivo.txt"


class Vivo:
    """Transcribe mientras se graba. Lee los .pcm que escribe el Grabador (así la
    grabación nunca depende de la transcripción) y corta el audio en las pausas.
    Cada frase se agrega a transcripcion_vivo.txt apenas se entiende."""

    def __init__(self, carpeta, salida):
        self.carpeta = carpeta
        self.salida = salida  # recibe ("texto", inicio, quien, texto) o ("estado", mensaje)
        self.activo = True
        self.estado = None
        self.ruta_txt = os.path.join(carpeta, NOMBRE_VIVO)
        with open(self.ruta_txt, "w", encoding="utf-8-sig") as f:
            f.write("Transcripción en vivo (borrador; al detener se genera la versión final)\n"
                    + "-" * 50 + "\n")
        self.hilo = threading.Thread(target=self._correr, daemon=True)

    def iniciar(self):
        self.hilo.start()

    def detener(self):
        self.activo = False
        self.hilo.join()
        self._estado("")

    def _estado(self, texto):
        if texto != self.estado:
            self.estado = texto
            self.salida(("estado", texto))

    def _correr(self):
        try:
            self._estado("En vivo: cargando el modelo…")
            with _candado:
                modelo = obtener_modelo()
        except Exception as e:
            self._estado(f"En vivo no disponible: {e}")
            return
        pos = {"mic": 0, "sistema": 0}
        nombres = nombres_pistas()
        self.idioma = idioma_whisper()
        pistas = (("mic", nombres["mic"]), ("sistema", nombres["sistema"]))
        while self.activo:
            trabajo = False
            for clave, quien in pistas:
                if not self.activo:
                    break
                try:
                    trabajo |= self._paso(modelo, clave, quien, pos)
                except Exception as e:
                    self._estado(f"En vivo: error ({e})")
                    time.sleep(2)
            atraso = 0
            for k, _ in pistas:
                ruta = os.path.join(self.carpeta, f"{k}.pcm")
                if os.path.exists(ruta):
                    atraso = max(atraso, (os.path.getsize(ruta) // 2 - pos[k]) / SR)
            if atraso > 20:
                self._estado(f"En vivo: atrasada ~{int(atraso)} s (se completa al detener)")
            else:
                self._estado("En vivo: escuchando…")
            if not trabajo:
                time.sleep(0.5)

    def _paso(self, modelo, clave, quien, pos):
        """Transcribe el audio nuevo de una pista si ya hay una pausa. True si hizo algo."""
        nuevo = leer_pcm(os.path.join(self.carpeta, f"{clave}.pcm"), pos[clave])
        n = len(nuevo)
        if n < MIN_TROZO:
            return False
        audio = nuevo.astype(np.float32) / 32768.0
        pico = float(np.abs(audio).max())
        if pico < 0.0015:  # silencio total: se descarta
            if n >= 8 * SR:
                pos[clave] += n
                return True
            return False
        cola = audio[-int(SR * 0.7):]
        rms_cola = float(np.sqrt(np.mean(cola ** 2)))
        hay_pausa = rms_cola < max(0.003, pico * 0.03)
        if not hay_pausa and n < MAX_TROZO:
            return False  # sigue hablando: esperamos a la pausa
        if pico < 0.3:
            audio = np.clip(audio * min(0.5 / pico, 80.0), -1, 1)
        inicio = pos[clave] / SR
        with _candado:
            segmentos, _ = modelo.transcribe(audio, language=self.idioma, vad_filter=True,
                                             beam_size=2, condition_on_previous_text=False)
            segmentos = [(s.start, s.text.strip()) for s in segmentos]
        pos[clave] += n
        for ini, texto in segmentos:
            if texto and not es_alucinacion(texto):
                self._guardar(inicio + ini, clave, quien, texto)
        return True

    def _guardar(self, inicio, clave, quien, texto):
        with open(self.ruta_txt, "a", encoding="utf-8") as f:
            f.write(f"[{fmt_tiempo(inicio)}] {quien}: {texto}\n")
            f.flush()
            os.fsync(f.fileno())
        self.salida(("texto", inicio, clave, quien, texto))


# ----------------------------- Ventana -----------------------------
COLUMNAS = (("nombre", "Nombre", 22), ("fecha", "Fecha", 10), ("hora", "Hora", 6),
            ("duracion", "Duración", 9), ("estado", "Estado", 30))
# Botón de transcripción de cada fila según en qué va: (texto, ayuda)
BOTON_TRANSCRIPCION = {
    "iniciar": ("▶ Transcribir", "Iniciar transcripción"),
    "parar": ("■ Parar", "Parar transcripción (se puede retomar después)"),
    "rehacer": ("🔁 Rehacer", "Transcribir de nuevo (renovar la transcripción)"),
    "ocupado": ("…", "Guardando el audio"),
}


class App:
    def __init__(self, root, oculta=False):
        self.root = root
        self.grabador = Grabador()
        self.grabando = False
        self.aviso_error_mostrado = False
        self.procesando = 0
        self.cola = queue.Queue()
        self.cola_vivo = queue.Queue()
        self.ordenes = queue.Queue()   # lo que piden los atajos y la bandeja (otros hilos)
        self.vivo = None
        self.quien_vivo = None
        self.carpeta_actual = None
        self.filas = {}
        self.firma_filas = None
        self.seleccion = set()
        self.icono = None
        self.estado_icono = None
        self.aviso_bandeja_dado = False
        self.trabajos = {}        # reuniones transcribiéndose (o en espera): nombre -> Event para parar
        self.ventana_config = None

        cfg = leer_config()
        self.atajo_grabar = cfg.get("atajo_grabar", ATAJO_GRABAR)
        self.atajo_pausa = cfg.get("atajo_pausa", ATAJO_PAUSA)

        root.title(TITULO)
        root.geometry("1010x700")
        root.minsize(970, 560)
        self.estilo = ttk.Style()
        self.tema = cfg.get("tema", TEMA_PREDETERMINADO)
        if self.tema not in TEMAS:
            self.tema = TEMA_PREDETERMINADO

        # --- arriba: grabar / pausar ---
        arriba = ttk.Frame(root, padding=12)
        arriba.pack(fill="x")
        self.boton = ttk.Button(arriba, text="●  Grabar", style="Grande.TButton",
                                width=12, command=lambda: self.alternar("ventana"))
        self.boton.pack(side="left")
        self.ayuda_boton = Ayuda(self.boton, "")
        self.boton_pausa = ttk.Button(arriba, text="⏸  Pausar", style="Grande.TButton",
                                      width=13, command=lambda: self.alternar_pausa("ventana"))
        self.boton_pausa.pack(side="left", padx=(8, 0))
        self.ayuda_boton_pausa = Ayuda(self.boton_pausa, "")
        self.etiqueta = ttk.Label(arriba, text="Listo para grabar", font=("Segoe UI", 12, "bold"))
        self.etiqueta.pack(side="left", padx=15)
        ttk.Button(arriba, text="⚙ Configuración",
                   command=self.abrir_configuracion).pack(side="right")
        self.boton_tema = ttk.Button(arriba, command=self.cambiar_tema)
        self.boton_tema.pack(side="right", padx=(0, 6))

        # --- micrófono ---
        fila_mic = ttk.Frame(root, padding=(12, 0, 12, 8))
        fila_mic.pack(fill="x")
        ttk.Label(fila_mic, text="Micrófono:").pack(side="left")
        self.mics = listar_mics()
        elegido = elegir_mic(self.mics, cfg.get("micrófono"))
        self.var_mic = tk.StringVar(value=elegido)
        self.aviso_mic = ttk.Label(fila_mic, text="")
        self.aviso_mic.pack(side="right", padx=(8, 0))
        ttk.Button(fila_mic, text="🔄 Actualizar", command=self.actualizar_mics).pack(side="right")
        self.combo_mic = ttk.Combobox(fila_mic, textvariable=self.var_mic, values=self.mics,
                                      state="readonly")
        self.combo_mic.pack(side="left", fill="x", expand=True, padx=8)
        self.combo_mic.bind("<<ComboboxSelected>>", self.cambiar_mic)
        self.grabador.mic_nombre = elegido

        # --- lista de reuniones (cada fila con sus botones al frente) ---
        marco = ttk.Frame(root, padding=(12, 0))
        marco.pack(fill="x")
        self.encabezado = tk.Frame(marco)
        self.encabezado.pack(fill="x")
        cuerpo = ttk.Frame(marco)
        cuerpo.pack(fill="x")
        self.lienzo = tk.Canvas(cuerpo, height=250, highlightthickness=1, bd=0,
                                yscrollincrement=20)
        barra = ttk.Scrollbar(cuerpo, orient="vertical", command=self.lienzo.yview)
        self.lienzo.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.lienzo.pack(side="left", fill="x", expand=True)
        self.filas_marco = tk.Frame(self.lienzo)
        self.lienzo.create_window((0, 0), window=self.filas_marco, anchor="nw", tags="filas")
        self.filas_marco.bind("<Configure>", lambda e: self.lienzo.configure(
            scrollregion=self.lienzo.bbox("all")))
        self.lienzo.bind("<Configure>", lambda e: self.lienzo.itemconfigure("filas", width=e.width))
        root.bind_all("<MouseWheel>", self.rueda)
        root.bind("<Control-a>", self.seleccionar_todas)
        root.bind("<Delete>", lambda e: self.eliminar(sorted(self.seleccion)))

        # --- abajo: atajos e inicio con Windows ---
        abajo = ttk.Frame(root, padding=(12, 8, 12, 10))
        abajo.pack(side="bottom", fill="x")
        self.ayuda_atajos = ttk.Label(abajo, text="")
        self.ayuda_atajos.pack(side="left")
        ttk.Button(abajo, text="📁 Carpeta de reuniones",
                   command=lambda: os.startfile(CARPETA)).pack(side="right")
        self.boton_pendientes = ttk.Button(abajo, text="▶ Transcribir pendientes",
                                           command=self.transcribir_pendientes)
        self.boton_pendientes.pack(side="right", padx=6)
        Ayuda(self.boton_pendientes, "Transcribe, una tras otra, las reuniones que aún no lo están")
        self.var_inicio = tk.BooleanVar(value=inicia_con_windows())  # se cambia en ⚙ Configuración
        self.textos_atajos()

        # --- transcripción en vivo ---
        panel = ttk.LabelFrame(root, text="Transcripción en vivo", padding=6)
        panel.pack(fill="both", expand=True, padx=12, pady=(8, 0))
        self.estado_vivo = ttk.Label(panel, text="")
        self.estado_vivo.pack(anchor="w")
        self.texto_vivo = tk.Text(panel, height=6, wrap="word", state="disabled",
                                  font=("Segoe UI", 11), relief="flat", borderwidth=0,
                                  highlightthickness=1, padx=6, pady=4)
        barra_vivo = ttk.Scrollbar(panel, orient="vertical", command=self.texto_vivo.yview)
        self.texto_vivo.configure(yscrollcommand=barra_vivo.set)
        barra_vivo.pack(side="right", fill="y")
        self.texto_vivo.pack(side="left", fill="both", expand=True)
        self.texto_vivo.tag_configure("mic", font=("Segoe UI", 10, "bold"))
        self.texto_vivo.tag_configure("sistema", font=("Segoe UI", 10, "bold"))

        self.aplicar_tema()
        self.marcar_interrumpidas()
        self.nombrar_sin_nombre()
        self.refrescar(forzar=True)
        root.protocol("WM_DELETE_WINDOW", self.cerrar_ventana)

        # Bandeja, atajos y "ya estaba abierto".
        self.crear_icono()
        self.atajos = Atajos([("grabar", self.atajo_grabar), ("pausa", self.atajo_pausa)],
                             lambda accion: self.ordenes.put((accion, "atajo")))
        escuchar_otras_copias(lambda: self.ordenes.put(("mostrar", None)))
        if oculta and not self.icono:
            root.deiconify()  # sin bandeja no hay dónde esconderse
        if self.atajos.fallidos:
            texto = (f"Otro programa ya usa {', '.join(bonito(a) for a in self.atajos.fallidos)}. "
                     "Cámbialo en config.json (\"atajo_grabar\" / \"atajo_pausa\").")
            root.after(1500, lambda: self.notificar(texto, "Atajo no disponible")
                       if not self.visible() else
                       messagebox.showwarning("Atajo no disponible", texto))
        elif oculta and self.icono:
            root.after(1500, lambda: self.notificar(
                f"Lista en segundo plano. {bonito(self.atajo_grabar)} para grabar."))
        root.after(300, self.revisar_cola)
        root.after(700, self.ofrecer_recuperar)

    # --- bandeja y notificaciones ---
    def crear_icono(self):
        if pystray is None:
            return
        menu = pystray.Menu(
            pystray.MenuItem("Abrir ventana", lambda: self.ordenes.put(("mostrar", None)),
                             default=True),
            pystray.MenuItem(lambda _i: "■  Detener grabación" if self.grabando else "●  Grabar",
                             lambda: self.ordenes.put(("grabar", "bandeja"))),
            pystray.MenuItem(lambda _i: "▶  Reanudar" if self.grabador.pausado else "⏸  Pausar",
                             lambda: self.ordenes.put(("pausa", "bandeja")),
                             enabled=lambda _i: self.grabando),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Iniciar con Windows",
                             lambda: self.ordenes.put(("autoinicio", None)),
                             checked=lambda _i: inicia_con_windows()),
            pystray.MenuItem("Salir", lambda: self.ordenes.put(("salir", None))),
        )
        try:
            self.icono = pystray.Icon("grabadora_reuniones", imagen_icono(False, False),
                                      TITULO, menu)
            threading.Thread(target=self.icono.run, daemon=True).start()
            self.estado_icono = (False, False)
        except Exception:
            self.icono = None

    def visible(self):
        try:
            return self.root.state() == "normal"
        except tk.TclError:
            return False

    def notificar(self, texto, titulo=TITULO, solo_si_oculta=False):
        """Aviso pequeño de Windows (abajo a la derecha), sin abrir ventanas."""
        if not self.icono or (solo_si_oculta and self.visible()):
            return
        try:
            self.icono.notify(texto, titulo)
        except Exception:
            pass

    def mostrar(self):
        self.root.deiconify()
        self.root.lift()
        self.root.attributes("-topmost", True)
        self.root.after(200, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()
        barra_titulo(self.root, self.tema == "oscuro")

    def cerrar_ventana(self):
        """La X esconde la ventana en la bandeja: los atajos siguen funcionando."""
        if not self.icono:
            self.salir()
            return
        self.root.withdraw()
        if not self.aviso_bandeja_dado:
            self.aviso_bandeja_dado = True
            estado = "Sigue grabando" if self.grabando else "Sigo activa"
            self.notificar(f"{estado} en la bandeja (junto al reloj). "
                           f"{bonito(self.atajo_grabar)} para grabar o detener.")

    def cambiar_inicio(self):
        try:
            poner_inicio_con_windows(self.var_inicio.get())
        except Exception as e:
            messagebox.showerror("Iniciar con Windows", f"No se pudo cambiar:\n\n{e}")
        self.var_inicio.set(inicia_con_windows())
        if self.icono:
            self.icono.update_menu()

    def textos_atajos(self):
        g, p = bonito(self.atajo_grabar), bonito(self.atajo_pausa)
        self.ayuda_atajos.configure(text=f"⌨  {g}: grabar / detener     {p}: pausar / reanudar")
        self.ayuda_boton.texto = f"Empezar / detener  ({g})"
        self.ayuda_boton_pausa.texto = f"Pausar / reanudar  ({p})"

    # --- ⚙ Configuración ---
    def abrir_configuracion(self):
        if self.ventana_config is not None and self.ventana_config.winfo_exists():
            self.ventana_config.lift()
            return
        t = TEMAS[self.tema]
        v = tk.Toplevel(self.root)
        self.ventana_config = v
        v.withdraw()
        v.title("Configuración")
        v.configure(bg=t["fondo"])
        v.transient(self.root)
        v.resizable(False, False)
        var = {
            "carpeta": tk.StringVar(value=CARPETA),
            "transcribir_auto": tk.BooleanVar(value=bool(ajuste("transcribir_auto"))),
            "en_vivo": tk.BooleanVar(value=bool(ajuste("en_vivo"))),
            "modelo": tk.StringVar(value=dict(MODELOS).get(ajuste("modelo"), MODELOS[1][1])),
            "idioma": tk.StringVar(value=dict(IDIOMAS).get(ajuste("idioma"), IDIOMAS[0][1])),
            "nombre_yo": tk.StringVar(value=ajuste("nombre_yo")),
            "nombre_otra": tk.StringVar(value=ajuste("nombre_otra")),
            "separar_voces": tk.BooleanVar(value=bool(ajuste("separar_voces"))
                                           and hay_separador_voces()),
            "atajo_grabar": tk.StringVar(value=self.atajo_grabar),
            "atajo_pausa": tk.StringVar(value=self.atajo_pausa),
            "inicio": tk.BooleanVar(value=inicia_con_windows()),
            "tema": tk.StringVar(value="Oscuro" if self.tema == "oscuro" else "Claro"),
        }
        cuerpo = ttk.Frame(v, padding=16)
        cuerpo.pack(fill="both", expand=True)

        def seccion(titulo):
            f = ttk.LabelFrame(cuerpo, text=titulo, padding=10)
            f.pack(fill="x", pady=(0, 10))
            f.columnconfigure(1, weight=1)
            return f

        def nota(f, texto, fila):
            ttk.Label(f, text=texto, foreground=t["suave"], wraplength=500,
                      justify="left").grid(row=fila, column=0, columnspan=3, sticky="w",
                                           padx=(22, 0), pady=(0, 4))

        def campo(f, fila, etiqueta, widget):
            ttk.Label(f, text=etiqueta).grid(row=fila, column=0, sticky="w", pady=3, padx=(0, 10))
            widget.grid(row=fila, column=1, columnspan=2, sticky="ew", pady=3)

        # Archivos
        f = seccion("📁  Dónde se guardan las reuniones")
        ttk.Entry(f, textvariable=var["carpeta"], state="readonly", width=60).grid(
            row=0, column=0, columnspan=2, sticky="ew")

        def elegir_carpeta():
            from tkinter import filedialog
            d = filedialog.askdirectory(parent=v, initialdir=var["carpeta"].get(),
                                        title="Carpeta para las reuniones")
            if d:
                var["carpeta"].set(os.path.normpath(d))
        ttk.Button(f, text="Cambiar…", command=elegir_carpeta).grid(row=0, column=2, padx=(6, 0))
        ttk.Label(f, text="Si la cambias, te pregunto si muevo allá las reuniones que ya tienes.",
                  foreground=t["suave"]).grid(row=1, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # Transcripción
        f = seccion("📝  Transcripción")
        ttk.Checkbutton(f, text="Transcribir automáticamente al terminar de grabar",
                        variable=var["transcribir_auto"]).grid(row=0, column=0, columnspan=3, sticky="w")
        nota(f, "Apagado: la reunión queda «Sin transcribir» y la transcribes cuando quieras "
                "con ▶ Transcribir (o ▶ Transcribir pendientes).", 1)
        ttk.Checkbutton(f, text="Transcripción en vivo mientras grabo",
                        variable=var["en_vivo"]).grid(row=2, column=0, columnspan=3, sticky="w")
        nota(f, "Apagado: durante la reunión solo se graba el audio y casi no usa el procesador.", 3)
        campo(f, 4, "Modelo:", ttk.Combobox(f, textvariable=var["modelo"], state="readonly",
                                            values=[m[1] for m in MODELOS]))
        campo(f, 5, "Idioma:", ttk.Combobox(f, textvariable=var["idioma"], state="readonly",
                                            values=[i[1] for i in IDIOMAS]))
        campo(f, 6, "Tu nombre (micrófono):", ttk.Entry(f, textvariable=var["nombre_yo"]))
        caja_voces = ttk.Checkbutton(
            f, text="Separar las voces de los demás (Persona 1, Persona 2, Persona 3…)",
            variable=var["separar_voces"])
        caja_voces.grid(row=7, column=0, columnspan=3, sticky="w", pady=(8, 0))
        if hay_separador_voces():
            nota(f, "Al transcribir, agrupa por su voz a quienes hablan por el PC. Suma ~1-2 min "
                    "por hora de reunión y solo corre en la reunión que transcribas. "
                    "En la transcripción en vivo siguen saliendo juntos.", 8)
        else:
            caja_voces.state(["disabled"])
            nota(f, "Falta instalar: ejecuta instalar.bat (paquete sherpa-onnx).", 8)
        campo(f, 9, "Si no se separan, llamarlos:", ttk.Entry(f, textvariable=var["nombre_otra"]))

        # Atajos
        f = seccion("⌨  Atajos de teclado")
        campo(f, 0, "Grabar / detener:", ttk.Entry(f, textvariable=var["atajo_grabar"]))
        campo(f, 1, "Pausar / reanudar:", ttk.Entry(f, textvariable=var["atajo_pausa"]))
        ttk.Label(f, text="Ejemplos: ctrl+alt+g · ctrl+shift+f9 · ctrl+alt+r. "
                          "Debe llevar Ctrl, Alt, Shift o Win más una tecla.",
                  foreground=t["suave"]).grid(row=2, column=0, columnspan=3, sticky="w", pady=(4, 0))

        # Sistema
        f = seccion("🖥  Sistema")
        ttk.Checkbutton(f, text="Iniciar con Windows (escondida en la bandeja, lista para los atajos)",
                        variable=var["inicio"]).grid(row=0, column=0, columnspan=3, sticky="w")
        campo(f, 1, "Tema:", ttk.Combobox(f, textvariable=var["tema"], state="readonly",
                                          values=["Oscuro", "Claro"], width=12))

        botones = ttk.Frame(cuerpo)
        botones.pack(fill="x", pady=(4, 0))
        ttk.Button(botones, text="Cancelar", command=v.destroy).pack(side="right")
        ttk.Button(botones, text="💾  Guardar",
                   command=lambda: self.guardar_configuracion(var, v)).pack(side="right", padx=8)

        v.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - v.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + 30
        v.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        v.deiconify()
        barra_titulo(v, self.tema == "oscuro")
        v.grab_set()
        v.bind("<Escape>", lambda e: v.destroy())

    def guardar_configuracion(self, var, v):
        g = var["atajo_grabar"].get().strip().lower()
        p = var["atajo_pausa"].get().strip().lower()
        for a in (g, p):
            mods, vk = parsear_atajo(a)
            if not vk or mods == 0x4000:
                messagebox.showerror("Atajo no válido",
                                     f"«{a}» no sirve. Usa Ctrl, Alt, Shift o Win más una tecla, "
                                     "por ejemplo ctrl+alt+g.", parent=v)
                return
        if parsear_atajo(g) == parsear_atajo(p):
            messagebox.showerror("Atajo repetido", "Grabar y pausar deben usar atajos distintos.",
                                 parent=v)
            return
        nueva = var["carpeta"].get()
        if os.path.normcase(os.path.abspath(nueva)) != os.path.normcase(os.path.abspath(CARPETA)):
            if not self.cambiar_carpeta(nueva, v):
                return
        guardar_config(
            transcribir_auto=var["transcribir_auto"].get(),
            en_vivo=var["en_vivo"].get(),
            modelo=next(k for k, txt in MODELOS if txt == var["modelo"].get()),
            idioma=next(k for k, txt in IDIOMAS if txt == var["idioma"].get()),
            nombre_yo=var["nombre_yo"].get().strip() or "Yo",
            nombre_otra=var["nombre_otra"].get().strip() or "Otra persona",
            separar_voces=var["separar_voces"].get(),
            atajo_grabar=g, atajo_pausa=p)
        if (g, p) != (self.atajo_grabar, self.atajo_pausa):
            self.atajos.parar()
            self.atajo_grabar, self.atajo_pausa = g, p
            self.atajos = Atajos([("grabar", g), ("pausa", p)],
                                 lambda accion: self.ordenes.put((accion, "atajo")))
            self.textos_atajos()
            if self.atajos.fallidos:
                messagebox.showwarning(
                    "Atajo no disponible",
                    f"Otro programa ya usa {', '.join(bonito(a) for a in self.atajos.fallidos)}. "
                    "Elige otra combinación.", parent=v)
        if var["inicio"].get() != inicia_con_windows():
            self.var_inicio.set(var["inicio"].get())
            self.cambiar_inicio()
        tema = "oscuro" if var["tema"].get() == "Oscuro" else "claro"
        if tema != self.tema:
            self.tema = tema
            guardar_config(tema=tema)
            self.aplicar_tema()
        v.destroy()
        self.refrescar(forzar=True)
        if self.grabando:
            messagebox.showinfo("Configuración guardada",
                                "Los cambios de transcripción se aplican desde la próxima grabación.")

    def cambiar_carpeta(self, nueva, padre):
        """Cambia la carpeta de reuniones y, si se quiere, mueve allá las que ya hay."""
        global CARPETA
        if self.grabando or self.trabajos or self.procesando:
            messagebox.showinfo("Espera un momento", "Cambia la carpeta cuando no estés grabando "
                                "ni transcribiendo.", parent=padre)
            return False
        try:
            os.makedirs(nueva, exist_ok=True)
        except OSError as e:
            messagebox.showerror("Carpeta", f"No se pudo usar esa carpeta:\n\n{e}", parent=padre)
            return False
        actuales = self.sesiones()
        mover = False
        if actuales:
            r = messagebox.askyesnocancel(
                "Cambiar carpeta",
                f"Tienes {len(actuales)} reuniones en:\n{CARPETA}\n\n¿Las muevo a la carpeta nueva?\n\n"
                "Sí: se mueven (puede tardar unos minutos; te aviso al terminar).\n"
                "No: se quedan donde están y la lista mostrará solo las de la carpeta nueva.",
                parent=padre)
            if r is None:
                return False
            mover = r
        vieja = CARPETA
        CARPETA = nueva
        guardar_config(carpeta=nueva)
        self.seleccion.clear()
        if mover:
            def tarea():
                self.procesando += 1
                fallos = []
                try:
                    for n in actuales:
                        destino = os.path.join(nueva, n)
                        if os.path.exists(destino):
                            fallos.append(f"{n}: ya existe en la carpeta nueva")
                            continue
                        try:
                            shutil.move(os.path.join(vieja, n), destino)
                        except Exception as e:
                            fallos.append(f"{n}: {e}")
                        self.ordenes.put(("refrescar",))
                finally:
                    self.procesando -= 1
                if fallos:
                    texto = (f"Se movieron {len(actuales) - len(fallos)} de {len(actuales)} reuniones. "
                             "No se pudieron mover:\n\n" + "\n".join(fallos[:10]))
                else:
                    texto = f"✔ Las {len(actuales)} reuniones quedaron en:\n{nueva}"
                self.ordenes.put(("aviso", "Mover reuniones", texto))
            threading.Thread(target=tarea, daemon=True).start()
        return True

    # --- lista ---
    def sesiones(self):
        nombres = [n for n in os.listdir(CARPETA) if os.path.isdir(os.path.join(CARPETA, n))]
        return sorted(nombres, reverse=True)

    def marcar_interrumpidas(self):
        for n in self.sesiones():
            c = os.path.join(CARPETA, n)
            info = leer_info(c)
            if info and not info.get("estado", "").startswith(("✔", "Error", "Sin transcribir", "⏹")):
                guardar_info(c, estado="Interrumpida: pulsa ▶ Transcribir")

    # --- tema oscuro / claro ---
    def color(self, nombre):
        return TEMAS[self.tema][nombre]

    def aplicar_tema(self):
        t = TEMAS[self.tema]
        s = self.estilo
        s.theme_use("clam")
        s.configure(".", background=t["fondo"], foreground=t["texto"], fieldbackground=t["campo"],
                    bordercolor=t["borde"], lightcolor=t["fondo"], darkcolor=t["fondo"],
                    troughcolor=t["panel"], focuscolor=t["seleccion"], arrowcolor=t["texto"],
                    selectbackground=t["seleccion"], selectforeground="#ffffff",
                    insertcolor=t["texto"], font=("Segoe UI", 10))
        s.map(".", background=[("disabled", t["fondo"])], foreground=[("disabled", t["suave"])])
        s.configure("TButton", background=t["boton"], lightcolor=t["boton"],
                    darkcolor=t["boton"], padding=(10, 5))
        s.map("TButton", background=[("pressed", t["boton_activo"]), ("active", t["boton_activo"])],
              lightcolor=[("active", t["boton_activo"])], darkcolor=[("active", t["boton_activo"])])
        s.configure("Grande.TButton", font=("Segoe UI", 12, "bold"), padding=8)
        s.configure("Icono.TButton", font=("Segoe UI", 10), padding=(5, 1), width=3)
        s.configure("Accion.TButton", font=("Segoe UI", 9, "bold"), padding=(6, 2))
        s.configure("TEntry", fieldbackground=t["campo"], foreground=t["texto"],
                    insertcolor=t["texto"], padding=4)
        s.map("TEntry", fieldbackground=[("readonly", t["panel"])])
        s.configure("TCheckbutton", background=t["fondo"], foreground=t["texto"],
                    indicatorbackground=t["campo"], indicatorforeground=t["texto"])
        s.map("TCheckbutton", background=[("active", t["fondo"])])
        s.configure("TLabelframe", background=t["fondo"], bordercolor=t["borde"])
        s.configure("TLabelframe.Label", background=t["fondo"], foreground=t["texto"],
                    font=("Segoe UI", 10, "bold"))
        s.configure("TCombobox", background=t["boton"], fieldbackground=t["campo"],
                    foreground=t["texto"], arrowcolor=t["texto"], padding=4)
        s.map("TCombobox", fieldbackground=[("readonly", t["campo"])],
              foreground=[("readonly", t["texto"])], background=[("active", t["boton_activo"])],
              selectbackground=[("readonly", t["campo"])], selectforeground=[("readonly", t["texto"])])
        s.configure("TScrollbar", background=t["boton"], troughcolor=t["panel"],
                    bordercolor=t["fondo"], arrowcolor=t["texto"])
        s.map("TScrollbar", background=[("active", t["boton_activo"])])

        self.root.configure(bg=t["fondo"])
        # Lista desplegable del micrófono (es un widget de Tk clásico, no de ttk).
        for opcion, valor in (("background", t["campo"]), ("foreground", t["texto"]),
                              ("selectBackground", t["seleccion"]), ("selectForeground", "#ffffff")):
            self.root.option_add(f"*TCombobox*Listbox.{opcion}", valor)
        try:
            lista = self.root.tk.call("ttk::combobox::PopdownWindow", self.combo_mic) + ".f.l"
            self.root.tk.call(lista, "configure", "-background", t["campo"],
                              "-foreground", t["texto"], "-selectbackground", t["seleccion"],
                              "-selectforeground", "#ffffff")
        except tk.TclError:
            pass

        # Encabezado de la lista
        for w in self.encabezado.winfo_children():
            w.destroy()
        self.encabezado.configure(bg=t["boton"])
        # Misma letra que las filas (no negrita): así el ancho en caracteres coincide.
        for _, titulo, ancho in COLUMNAS:
            tk.Label(self.encabezado, text=titulo, width=ancho, anchor="w", bg=t["boton"],
                     fg=t["suave"], font=("Segoe UI", 10), padx=4, pady=4).pack(side="left")
        tk.Label(self.encabezado, text="Acciones", anchor="e", bg=t["boton"], fg=t["suave"],
                 font=("Segoe UI", 10), padx=24, pady=4).pack(side="right")
        self.lienzo.configure(bg=t["campo"], highlightbackground=t["borde"])
        self.filas_marco.configure(bg=t["campo"])

        self.texto_vivo.configure(bg=t["campo"], fg=t["texto"], insertbackground=t["texto"],
                                  selectbackground=t["seleccion"], selectforeground="#ffffff",
                                  highlightbackground=t["borde"], highlightcolor=t["borde"])
        self.texto_vivo.tag_configure("mic", foreground=t["yo"])
        self.texto_vivo.tag_configure("sistema", foreground=t["otra"])
        self.estado_vivo.configure(foreground=t["suave"])
        self.aviso_mic.configure(foreground=t["suave"])
        self.ayuda_atajos.configure(foreground=t["suave"])
        self.pintar_etiqueta()
        self.boton_tema.configure(text="☀ Tema claro" if self.tema == "oscuro" else "🌙 Tema oscuro")
        barra_titulo(self.root, self.tema == "oscuro")

    def cambiar_tema(self):
        self.tema = "claro" if self.tema == "oscuro" else "oscuro"
        guardar_config(tema=self.tema)
        self.aplicar_tema()
        self.refrescar(forzar=True)

    # --- micrófono ---
    def actualizar_mics(self):
        """Vuelve a buscar micrófonos (por si conectaste o quitaste uno con el programa abierto)."""
        try:
            self.mics = listar_mics()
        except Exception as e:
            messagebox.showerror("Micrófonos", f"No se pudo leer la lista de micrófonos:\n\n{e}")
            return
        self.combo_mic.configure(values=self.mics)
        if self.var_mic.get() not in self.mics:
            self.var_mic.set(elegir_mic(self.mics))
            if not self.grabando:
                self.grabador.mic_nombre = self.var_mic.get() or None
            guardar_config(micrófono=self.var_mic.get())
        n = len(self.mics)
        self.aviso_mic.configure(text=f"{n} micrófono{'s' if n != 1 else ''} encontrado{'s' if n != 1 else ''}")
        if getattr(self, "_borrar_aviso", None):
            self.root.after_cancel(self._borrar_aviso)
        self._borrar_aviso = self.root.after(4000, lambda: self.aviso_mic.configure(text=""))

    def cambiar_mic(self, _evento=None):
        if self.grabando:
            messagebox.showinfo("Grabando", "El cambio se aplicará en la próxima grabación.")
        else:
            self.grabador.mic_nombre = self.var_mic.get()
        guardar_config(micrófono=self.var_mic.get())

    def nombrar_sin_nombre(self):
        """Las reuniones viejas que no tienen nombre reciben uno aleatorio."""
        for n in self.sesiones():
            c = os.path.join(CARPETA, n)
            info = leer_info(c)
            if info and not info.get("nombre"):
                guardar_info(c, nombre=nombre_aleatorio())

    def datos_sesiones(self):
        datos = []
        for n in self.sesiones():
            info = leer_info(os.path.join(CARPETA, n))
            if not info:
                continue
            try:
                fecha = datetime.datetime.fromisoformat(info["fecha"])
            except Exception:
                continue
            datos.append((n, {"nombre": info.get("nombre", ""), "fecha": f"{fecha:%d/%m/%Y}",
                              "hora": f"{fecha:%H:%M}",
                              "duracion": fmt_tiempo(info.get("duracion", 0)),
                              "estado": info.get("estado", "")}))
        return datos

    def sesion_grabando(self):
        if self.grabando and self.carpeta_actual:
            return os.path.basename(self.carpeta_actual)
        return None

    def refrescar(self, forzar=False):
        datos = self.datos_sesiones()
        en_curso = self.sesion_grabando()
        firma = [(n, n == en_curso) for n, _ in datos]
        if forzar or firma != self.firma_filas:
            for w in self.filas_marco.winfo_children():
                w.destroy()
            self.filas = {}
            for n, _ in datos:
                self.crear_fila(n, n == en_curso)
            if not datos:
                tk.Label(self.filas_marco, text="Todavía no hay reuniones. Pulsa ● Grabar o "
                         f"{bonito(self.atajo_grabar)}.", bg=self.color("campo"),
                         fg=self.color("suave"), font=("Segoe UI", 10), pady=20).pack(fill="x")
            self.firma_filas = firma
            self.lienzo.yview_moveto(0)
        for n, valores in datos:
            fila = self.filas[n]
            for clave, etiqueta in fila["etiquetas"].items():
                if etiqueta.cget("text") != valores[clave]:
                    etiqueta.configure(text=valores[clave])
            if fila.get("transcribir"):
                modo = self.modo_transcripcion(n, valores["estado"])
                if modo != fila["modo"]:
                    fila["modo"] = modo
                    texto, ayuda = BOTON_TRANSCRIPCION[modo]
                    fila["transcribir"].configure(
                        text=texto, state="disabled" if modo == "ocupado" else "normal")
                    fila["ayuda_transcribir"].texto = ayuda
        pendientes = self.pendientes(datos)
        self.boton_pendientes.configure(
            text=f"▶ Transcribir pendientes ({len(pendientes)})" if pendientes
            else "▶ Transcribir pendientes", state="normal" if pendientes else "disabled")
        self.seleccion &= set(self.filas)
        self.pintar_seleccion()
        self.actualizar_controles()

    # --- transcripción a mano ---
    def modo_transcripcion(self, n, estado):
        if n in self.trabajos:
            return "parar"
        if estado.startswith("✔"):
            return "rehacer"
        if estado.startswith(("Guardando", "Recuperando")):
            return "ocupado"
        return "iniciar"

    def pendientes(self, datos=None):
        datos = self.datos_sesiones() if datos is None else datos
        en_curso = self.sesion_grabando()
        return [n for n, v in reversed(datos)  # de la más vieja a la más nueva
                if n != en_curso and self.modo_transcripcion(n, v["estado"]) == "iniciar"]

    def transcribir_pendientes(self):
        for n in self.pendientes():
            self.transcribir(n, refrescar=False)
        self.refrescar()

    def boton_transcripcion(self, n):
        if n in self.trabajos:
            self.parar_transcripcion(n)
        else:
            self.transcribir(n)

    def transcribir(self, n, refrescar=True):
        """Pone una reunión en la fila para transcribir (de a una a la vez)."""
        if n in self.trabajos or n == self.sesion_grabando():
            return
        c = os.path.join(CARPETA, n)
        previo = (leer_info(c) or {}).get("estado", "")
        cancelar = threading.Event()
        self.trabajos[n] = cancelar
        guardar_info(c, estado="En espera para transcribir…")

        def tarea():
            try:
                finalizar_audio(c)  # si quedaron .pcm de una grabación cortada, los convierte
                transcribir_sesion(c, self.avisar, cancelar)
                nombre = (leer_info(c) or {}).get("nombre", "")
                self.ordenes.put(("notificar", f"📄 Transcripción lista: «{nombre}»."))
            except Cancelada:
                # Si ya tenía una transcripción buena, se queda con esa.
                hay_texto = os.path.exists(os.path.join(c, "transcripcion.txt"))
                guardar_info(c, estado=previo if previo.startswith("✔") and hay_texto
                             else "⏹ Transcripción detenida: pulsa ▶ para retomar")
            except Exception as e:
                guardar_info(c, estado=f"Error: {e}")
            finally:
                self.trabajos.pop(n, None)
                self.avisar()
                self.ordenes.put(("liberar",))
        threading.Thread(target=tarea, daemon=True).start()
        if refrescar:
            self.refrescar()

    def parar_transcripcion(self, n):
        cancelar = self.trabajos.get(n)
        if cancelar and not cancelar.is_set():
            cancelar.set()
            guardar_info(os.path.join(CARPETA, n), estado="Deteniendo la transcripción…")
            self.refrescar()

    def crear_fila(self, n, en_curso):
        t = TEMAS[self.tema]
        fila = tk.Frame(self.filas_marco, bg=t["campo"])
        fila.pack(fill="x")
        etiquetas = {}
        for clave, _, ancho in COLUMNAS:
            l = tk.Label(fila, width=ancho, anchor="w", bg=t["campo"], fg=t["texto"],
                         font=("Segoe UI", 10), padx=4, pady=5)
            l.pack(side="left")
            etiquetas[clave] = l
        acciones = tk.Frame(fila, bg=t["campo"])
        acciones.pack(side="right", padx=4)
        datos = {"marco": fila, "acciones": acciones, "etiquetas": etiquetas, "pausa": None}
        if en_curso:
            b_pausa = ttk.Button(acciones, style="Icono.TButton",
                                 command=lambda: self.alternar_pausa("ventana"))
            b_pausa.pack(side="left", padx=1, pady=2)
            datos["pausa"] = b_pausa
            datos["ayuda_pausa"] = Ayuda(b_pausa, "")
            b_stop = ttk.Button(acciones, text="■", style="Icono.TButton",
                                command=lambda: self.alternar("ventana"))
            b_stop.pack(side="left", padx=1, pady=2)
            Ayuda(b_stop, f"Detener y guardar  ({bonito(self.atajo_grabar)})")
            b_txt = ttk.Button(acciones, text="📄", style="Icono.TButton",
                               command=lambda: self.abrir(n, "transcripcion.txt"))
            b_txt.pack(side="left", padx=1, pady=2)
            Ayuda(b_txt, "Ver lo transcrito hasta ahora")
        else:
            # Transcripción a mano: ▶ Transcribir / ■ Parar / 🔁 Rehacer (cambia según el estado).
            b_trans = ttk.Button(acciones, style="Accion.TButton", width=12,
                                 command=lambda: self.boton_transcripcion(n))
            b_trans.pack(side="left", padx=(1, 10), pady=2)
            datos["transcribir"] = b_trans
            datos["ayuda_transcribir"] = Ayuda(b_trans, "")
            datos["modo"] = None
            for icono, ayuda, orden in (
                    ("📄", "Ver texto", lambda: self.abrir(n, "transcripcion.txt")),
                    ("🔊", "Escuchar", lambda: self.abrir(n, "reunion.wav")),
                    ("📁", "Abrir carpeta", lambda: self.abrir(n, "")),
                    ("✏", "Renombrar", lambda: self.renombrar(n)),
                    ("🗑", "Eliminar", lambda: self.eliminar([n]))):
                b = ttk.Button(acciones, text=icono, style="Icono.TButton", command=orden)
                b.pack(side="left", padx=1, pady=2)
                Ayuda(b, ayuda)
        tk.Frame(self.filas_marco, height=1, bg=t["borde"]).pack(fill="x")
        for w in (fila, acciones, *etiquetas.values()):
            w.bind("<Button-1>", lambda e, n=n: self.clic_fila(n))
            w.bind("<Control-Button-1>", lambda e, n=n: self.clic_fila(n, sumar=True))
            w.bind("<Double-1>", lambda e, n=n: self.abrir(n, "transcripcion.txt"))
        self.filas[n] = datos

    def pintar_seleccion(self):
        t = TEMAS[self.tema]
        en_curso = self.sesion_grabando()
        for n, d in self.filas.items():
            sel = n in self.seleccion
            fondo = t["seleccion"] if sel else t["campo"]
            for w in (d["marco"], d["acciones"]):
                w.configure(bg=fondo)
            for clave, l in d["etiquetas"].items():
                color = "#ffffff" if sel else t["texto"]
                if clave == "estado" and not sel:
                    texto = l.cget("text")
                    if n == en_curso:
                        color = t["ambar"] if self.grabador.pausado else t["rojo"]
                    elif texto.startswith("✔"):
                        color = t["verde"]
                    elif texto.startswith(("Sin transcribir", "⏹")):
                        color = t["suave"]
                    elif texto.startswith(("Error", "Interrumpida")):
                        color = t["rojo"]
                    else:
                        color = t["ambar"]
                l.configure(bg=fondo, fg=color)

    def clic_fila(self, n, sumar=False):
        if sumar:
            self.seleccion ^= {n}
        else:
            self.seleccion = {n}
        self.pintar_seleccion()

    def seleccionar_todas(self, _e=None):
        if self.root.focus_get() is self.texto_vivo:
            return
        self.seleccion = set(self.filas)
        self.pintar_seleccion()

    def rueda(self, e):
        try:
            w = self.root.winfo_containing(e.x_root, e.y_root)
        except (KeyError, tk.TclError):
            return
        if w is not None and str(w).startswith(str(self.lienzo)):
            self.lienzo.yview_scroll(int(-e.delta / 120), "units")

    def actualizar_controles(self):
        pausado = self.grabador.pausado
        self.boton.configure(text="■  Detener" if self.grabando else "●  Grabar")
        self.boton_pausa.configure(text="▶  Reanudar" if pausado else "⏸  Pausar",
                                   state="normal" if self.grabando else "disabled")
        d = self.filas.get(self.sesion_grabando() or "")
        if d and d["pausa"]:
            d["pausa"].configure(text="▶" if pausado else "⏸")
            d["ayuda_pausa"].texto = (f"Reanudar  ({bonito(self.atajo_pausa)})" if pausado
                                      else f"Pausar  ({bonito(self.atajo_pausa)})")
        estado = (self.grabando, pausado)
        if self.icono and estado != self.estado_icono:
            self.estado_icono = estado
            try:
                self.icono.icon = imagen_icono(*estado)
                self.icono.update_menu()
            except Exception:
                pass
        if self.icono and not self.grabando:
            self.icono.title = TITULO

    def pintar_etiqueta(self):
        if not self.grabando:
            return self.etiqueta.configure(foreground=self.color("verde"))
        self.etiqueta.configure(foreground=self.color("ambar" if self.grabador.pausado else "rojo"))

    # --- cola: avisos de otros hilos, atajos y bandeja ---
    def revisar_cola(self):
        hay = False
        while not self.cola.empty():
            self.cola.get_nowait()
            hay = True
        if hay:
            self.refrescar()
        while not self.cola_vivo.empty():
            tipo, *datos = self.cola_vivo.get_nowait()
            if tipo == "texto":
                self.agregar_vivo(*datos)
            else:
                self.estado_vivo.configure(text=datos[0])
        while not self.ordenes.empty():
            orden, *datos = self.ordenes.get_nowait()
            if orden == "grabar":
                self.alternar(datos[0])
            elif orden == "pausa":
                self.alternar_pausa(datos[0])
            elif orden == "mostrar":
                self.mostrar()
            elif orden == "autoinicio":
                self.var_inicio.set(not inicia_con_windows())
                self.cambiar_inicio()
            elif orden == "notificar":
                self.notificar(*datos, solo_si_oculta=True)
            elif orden == "transcribir":
                self.transcribir(datos[0])
            elif orden == "refrescar":
                self.refrescar(forzar=True)
            elif orden == "liberar":
                self.liberar_si_libre()
            elif orden == "aviso":
                if self.visible() or not self.icono:
                    messagebox.showinfo(datos[0], datos[1])
                else:
                    self.notificar(datos[1], datos[0])
            elif orden == "salir":
                if self.salir():
                    return
        self.root.after(300, self.revisar_cola)

    def agregar_vivo(self, inicio, clave, quien, texto):
        t = self.texto_vivo
        t.configure(state="normal")
        if clave != self.quien_vivo:
            if t.index("end-1c") != "1.0":
                t.insert("end", "\n")
            t.insert("end", f"[{fmt_tiempo(inicio)}] {quien}:\n", clave)
            self.quien_vivo = clave
        t.insert("end", f"    {texto}\n")
        t.configure(state="disabled")
        t.see("end")

    def limpiar_vivo(self):
        self.texto_vivo.configure(state="normal")
        self.texto_vivo.delete("1.0", "end")
        self.texto_vivo.configure(state="disabled")
        self.quien_vivo = None

    # --- recuperar reuniones cortadas (apagón, cierre forzado) ---
    def ofrecer_recuperar(self):
        pendientes = [os.path.join(CARPETA, n) for n in self.sesiones()
                      if any(os.path.exists(os.path.join(CARPETA, n, f"{k}.pcm"))
                             for k in ("mic", "sistema"))]
        if not pendientes:
            return
        auto = ajuste("transcribir_auto")
        if not messagebox.askyesno(
                "Reunión interrumpida",
                f"Se encontró{'ron' if len(pendientes) > 1 else ''} {len(pendientes)} "
                f"grabación{'es' if len(pendientes) > 1 else ''} que se cortó "
                "(por ejemplo, por un apagón).\n\n¿Recuperar el audio"
                + (" y transcribir ahora?" if auto else "? (La transcribes después con ▶)")):
            return

        def tarea():
            self.procesando += 1
            try:
                for c in pendientes:
                    try:
                        guardar_info(c, estado="Recuperando audio…")
                        self.avisar()
                        finalizar_audio(c)
                        guardar_info(c, estado=SIN_TRANSCRIBIR)
                        if auto:
                            self.ordenes.put(("transcribir", os.path.basename(c)))
                    except Exception as e:
                        guardar_info(c, estado=f"Error: {e}")
                    self.avisar()
            finally:
                self.procesando -= 1
        threading.Thread(target=tarea, daemon=True).start()

    def avisar(self):
        self.cola.put(1)

    def abrir(self, n, archivo):
        c = os.path.join(CARPETA, n)
        ruta = os.path.join(c, archivo) if archivo else c
        if archivo == "transcripcion.txt" and not os.path.exists(ruta):
            ruta = os.path.join(c, NOMBRE_VIVO)  # todavía no hay versión final: se abre el borrador
        if os.path.exists(ruta):
            os.startfile(ruta)
        else:
            messagebox.showinfo("Todavía no", "Ese archivo aún no está listo.")

    def renombrar(self, n):
        c = os.path.join(CARPETA, n)
        actual = (leer_info(c) or {}).get("nombre", "")
        nuevo = simpledialog.askstring("Renombrar", "Nombre de la reunión:",
                                       initialvalue=actual, parent=self.root)
        if nuevo is None:
            return
        guardar_info(c, nombre=nuevo.strip())
        self.refrescar()

    def eliminar(self, nombres):
        ocupadas = [n for n in nombres if n in self.trabajos]
        if ocupadas:
            messagebox.showinfo("Transcribiendo", "Primero para la transcripción (■ Parar) "
                                "de la reunión que quieres eliminar.")
        nombres = [n for n in nombres if n != self.sesion_grabando() and n not in self.trabajos]
        if not nombres:
            if ocupadas:
                return
            if not self.seleccion:
                messagebox.showinfo("Elige una", "Haz clic en una reunión (Ctrl+clic para varias).")
            return
        if len(nombres) == 1:
            nombre = (leer_info(os.path.join(CARPETA, nombres[0])) or {}).get("nombre") or nombres[0]
            pregunta = f"¿Eliminar la reunión «{nombre}»?"
        else:
            pregunta = f"¿Eliminar las {len(nombres)} reuniones seleccionadas?"
        if not messagebox.askyesno(
                "Confirmar eliminación",
                pregunta + "\n\nSe borrarán el audio y la transcripción. No se puede deshacer.",
                icon="warning", default="no"):
            return
        fallos = []
        for n in nombres:
            try:
                shutil.rmtree(os.path.join(CARPETA, n))
            except Exception as e:
                fallos.append(f"{n}: {e}")
        if fallos:
            messagebox.showerror("No se pudo eliminar",
                                 "\n".join(fallos) + "\n\n(¿Se está transcribiendo o reproduciendo?)")
        self.refrescar()

    # --- grabar / pausar ---
    def alternar(self, origen="ventana"):
        if not self.grabando:
            self.fecha_inicio = datetime.datetime.now()
            # La carpeta se crea YA: así, si se corta la luz, queda algo que recuperar.
            carpeta = os.path.join(CARPETA, f"{self.fecha_inicio:%Y-%m-%d_%H-%M-%S}")
            os.makedirs(carpeta, exist_ok=True)
            guardar_info(carpeta, fecha=self.fecha_inicio.isoformat(timespec="seconds"),
                         duracion=0, nombre=nombre_aleatorio(), estado="🔴 Grabando…")
            self.carpeta_actual = carpeta
            self.grabador.iniciar(carpeta)
            self.limpiar_vivo()
            if ajuste("en_vivo"):
                self.vivo = Vivo(carpeta, self.cola_vivo.put)
                self.vivo.iniciar()
            else:
                self.vivo = None
                self.estado_vivo.configure(
                    text="Transcripción en vivo apagada (⚙ Configuración): solo se graba el audio.")
            self.grabando = True
            self.aviso_error_mostrado = False
            self.refrescar()
            self.tic()
            if origen != "ventana":
                self.notificar(f"🔴 Grabando. {bonito(self.atajo_grabar)} para detener, "
                               f"{bonito(self.atajo_pausa)} para pausar.")
        else:
            self.grabando = False
            self.etiqueta.configure(text="Guardando…")
            duracion = self.grabador.detener()
            carpeta, vivo = self.carpeta_actual, self.vivo
            self.vivo = None
            guardar_info(carpeta, duracion=duracion, estado="Guardando audio…")
            self.refrescar()
            self.etiqueta.configure(text="Listo para grabar")
            self.pintar_etiqueta()
            threading.Thread(target=self.procesar, args=(carpeta, vivo), daemon=True).start()
            if origen != "ventana":
                siguiente = ("Transcribiendo; te aviso cuando termine." if ajuste("transcribir_auto")
                             else "Transcríbela cuando quieras con ▶ Transcribir.")
                self.notificar(f"✔ Reunión guardada ({fmt_tiempo(duracion)}). {siguiente}")

    def alternar_pausa(self, origen="ventana"):
        if not self.grabando:
            if origen != "ventana":
                self.notificar(f"No hay grabación en curso. {bonito(self.atajo_grabar)} para empezar.")
            return
        if self.grabador.pausado:
            self.grabador.reanudar()
            guardar_info(self.carpeta_actual, estado="🔴 Grabando…")
            aviso = "▶ Grabación reanudada."
        else:
            self.grabador.pausar()
            guardar_info(self.carpeta_actual, estado="⏸ En pausa")
            aviso = f"⏸ En pausa. {bonito(self.atajo_pausa)} para seguir grabando."
        self.refrescar()
        self.pintar_etiqueta()
        if origen != "ventana":
            self.notificar(aviso)

    def tic(self):
        if not self.grabando:
            return
        seg = self.grabador.transcurrido()
        if self.grabador.pausado:
            texto = f"⏸ En pausa  {fmt_tiempo(seg)}"
        else:
            texto = f"🔴 Grabando…  {fmt_tiempo(seg)}"
        self.etiqueta.configure(text=texto)
        self.pintar_etiqueta()
        d = self.filas.get(self.sesion_grabando() or "")
        if d:
            d["etiquetas"]["duracion"].configure(text=fmt_tiempo(seg))
        if self.icono:
            self.icono.title = f"{TITULO}: {texto}"
        if self.grabador.errores and not self.aviso_error_mostrado:
            self.aviso_error_mostrado = True
            detalle = "No se pudo grabar:\n\n" + "\n".join(self.grabador.errores)
            if self.visible() or not self.icono:
                messagebox.showwarning("Problema con el audio", detalle)
            else:
                self.notificar(detalle, "Problema con el audio")
        self.root.after(500, self.tic)

    def procesar(self, carpeta, vivo):
        self.procesando += 1
        try:
            if vivo:
                vivo.detener()  # termina el trozo que está transcribiendo y se aparta
            finalizar_audio(carpeta)
            guardar_info(carpeta, estado=SIN_TRANSCRIBIR)
            if ajuste("transcribir_auto"):
                self.ordenes.put(("transcribir", os.path.basename(carpeta)))
        except Exception as e:
            guardar_info(carpeta, estado=f"Error: {e}")
        finally:
            self.procesando -= 1
            self.avisar()
            self.ordenes.put(("liberar",))

    def liberar_si_libre(self):
        """Si no se está grabando ni transcribiendo nada, suelta la memoria del modelo."""
        if not self.grabando and not self.trabajos and not self.procesando:
            liberar_modelo()

    def salir(self):
        """Cierra el programa de verdad (menú de la bandeja → Salir). True si cerró."""
        if self.grabando:
            if not messagebox.askyesno(
                    "Grabando",
                    "Estás grabando. ¿Detener y cerrar?\n\nLo grabado hasta ahora está guardado: "
                    "la próxima vez que abras el programa podrás recuperarlo y transcribirlo."):
                return False
            self.grabando = False
            self.grabador.detener()  # deja los archivos de audio bien cerrados
            if self.vivo:
                self.vivo.activo = False
        elif self.procesando or self.trabajos:
            if not messagebox.askyesno("Transcribiendo",
                                       "Todavía se está transcribiendo. Si cierras, después puedes "
                                       "retomarla con ▶ Transcribir. ¿Cerrar igual?"):
                return False
        self.atajos.parar()
        if self.icono:
            try:
                self.icono.stop()
            except Exception:
                pass
        self.root.destroy()
        return True


def mostrar_error(tipo, valor, rastro):
    """Si algo falla, lo muestra en pantalla y lo guarda en errores.txt."""
    import traceback
    texto = "".join(traceback.format_exception(tipo, valor, rastro))
    with open(os.path.join(CARPETA, "errores.txt"), "a", encoding="utf-8") as f:
        f.write(f"\n--- {datetime.datetime.now():%d/%m/%Y %H:%M} ---\n{texto}")
    messagebox.showerror("Error", f"{valor}\n\n(Detalle guardado en errores.txt)")


if __name__ == "__main__":
    oculta = "--oculta" in sys.argv
    if otra_copia_abierta():
        # Ya está abierta (p. ej. en la bandeja): se muestra esa en vez de abrir otra.
        if not oculta:
            pedir_a_la_otra_copia_que_se_muestre()
        raise SystemExit
    ventana = tk.Tk()
    if oculta:
        ventana.withdraw()
    ventana.report_callback_exception = mostrar_error
    App(ventana, oculta=oculta)
    ventana.mainloop()
