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
- Guarda todo en una lista con fecha, hora y duración.

Todo se guarda en:  Documentos\\Reuniones grabadas
"""
import ctypes
import datetime
import json
import os
import queue
import random
import shutil
import threading
import time
import wave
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

# ----------------------------- Ajustes -----------------------------
SR = 16000            # calidad del audio (16 kHz es lo ideal para transcribir)
BLOQUE = 1600         # 0.1 segundos por bloque
TEMA_PREDETERMINADO = "oscuro"   # "oscuro" o "claro"
TEMAS = {
    "oscuro": dict(fondo="#1e1f22", panel="#2b2d31", campo="#25272b", texto="#e8e8ea",
                   suave="#9aa0a6", borde="#3a3d43", boton="#34373d", boton_activo="#454950",
                   seleccion="#2f6fd6", rojo="#ff6b6b", verde="#5cd17a",
                   yo="#6fb3ff", otra="#ffb066"),
    "claro": dict(fondo="#f3f3f5", panel="#e4e4e8", campo="#ffffff", texto="#1b1b1f",
                  suave="#666666", borde="#c4c4ca", boton="#e4e4e8", boton_activo="#d4d4da",
                  seleccion="#2f6fd6", rojo="#d00000", verde="#1a8a1a",
                  yo="#0b5cad", otra="#a14b00"),
}
MODELO = "small"     # "base" = más rápido, "small" = equilibrado, "medium" = más preciso
CARPETA = os.path.join(os.path.expanduser("~"), "Documents", "Reuniones grabadas")
os.makedirs(CARPETA, exist_ok=True)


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


RUTA_CONFIG = os.path.join(CARPETA, "config.json")


def leer_config():
    try:
        with open(RUTA_CONFIG, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def guardar_config(**cambios):
    cfg = leer_config()
    cfg.update(cambios)
    with open(RUTA_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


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


# ----------------------------- Grabación -----------------------------
class Grabador:
    def __init__(self):
        self.activo = False
        self.errores = []
        self.hilos = []
        self.inicio = 0.0
        self.carpeta = None
        self.mic_nombre = None  # None = el micrófono predeterminado de Windows

    def iniciar(self, carpeta):
        self.carpeta = carpeta
        self.errores = []
        self.activo = True
        self.inicio = time.perf_counter()
        self.hilos = [threading.Thread(target=self._grabar, args=(k,), daemon=True)
                      for k in ("mic", "sistema")]
        for h in self.hilos:
            h.start()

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
        self.activo = False
        duracion = time.perf_counter() - self.inicio
        for h in self.hilos:
            h.join(timeout=2)
        return duracion


# ----------------------------- Transcripción -----------------------------
_modelo = None
_candado = threading.Lock()


def obtener_modelo():
    """Carga Whisper la 1.ª vez. Llamar con _candado tomado."""
    global _modelo
    if _modelo is None:
        from faster_whisper import WhisperModel
        _modelo = WhisperModel(MODELO, device="cpu", compute_type="int8")
    return _modelo


def transcribir_sesion(carpeta, avisar):
    """Transcribe mic.wav (Yo) y sistema.wav (Otra persona) y los junta por tiempo."""
    with _candado:  # una transcripción a la vez
        if _modelo is None:
            guardar_info(carpeta, estado="Cargando modelo (la 1.ª vez descarga ~500 MB)…")
            avisar()
            obtener_modelo()

        info = leer_info(carpeta) or {}
        duracion = max(info.get("duracion", 1), 1)
        partes = []
        for archivo, quien in (("mic.wav", "Yo"), ("sistema.wav", "Otra persona")):
            audio = leer_wav(os.path.join(carpeta, archivo))
            pico = float(np.abs(audio).max()) if len(audio) else 0.0
            if len(audio) < SR // 2 or pico < 0.0015:
                continue  # pista vacía o en silencio
            if pico < 0.3:
                # Voz muy baja (p. ej. micrófono de cámara): se sube el volumen
                # solo para transcribir, sin modificar el audio guardado.
                audio = np.clip(audio * min(0.5 / pico, 80.0), -1, 1)
            segmentos, _ = _modelo.transcribe(audio, language="es", vad_filter=True, beam_size=5)
            ultimo = -1
            for s in segmentos:
                texto = s.text.strip()
                if texto:
                    partes.append((s.start, quien, texto))
                pct = min(99, int(s.end / duracion * 100))
                if pct // 5 != ultimo:
                    ultimo = pct // 5
                    guardar_info(carpeta, estado=f"Transcribiendo ({quien}) {pct}%")
                    avisar()

        partes.sort(key=lambda p: p[0])
        fecha = datetime.datetime.fromisoformat(info.get("fecha"))
        lineas = [
            f"Reunión del {fecha:%d/%m/%Y} a las {fecha:%H:%M}",
            f"Duración: {fmt_tiempo(duracion)}",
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

        with open(os.path.join(carpeta, "transcripcion.txt"), "w", encoding="utf-8-sig") as f:
            f.write("\n".join(lineas))
        guardar_info(carpeta, estado="✔ Listo")
        avisar()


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
        pistas = (("mic", "Yo"), ("sistema", "Otra persona"))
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
            segmentos, _ = modelo.transcribe(audio, language="es", vad_filter=True,
                                             beam_size=2, condition_on_previous_text=False)
            segmentos = [(s.start, s.text.strip()) for s in segmentos]
        pos[clave] += n
        for ini, texto in segmentos:
            if texto:
                self._guardar(inicio + ini, quien, texto)
        return True

    def _guardar(self, inicio, quien, texto):
        with open(self.ruta_txt, "a", encoding="utf-8") as f:
            f.write(f"[{fmt_tiempo(inicio)}] {quien}: {texto}\n")
            f.flush()
            os.fsync(f.fileno())
        self.salida(("texto", inicio, quien, texto))


# ----------------------------- Ventana -----------------------------
class App:
    def __init__(self, root):
        self.root = root
        self.grabador = Grabador()
        self.grabando = False
        self.aviso_error_mostrado = False
        self.procesando = 0
        self.cola = queue.Queue()
        self.cola_vivo = queue.Queue()
        self.vivo = None
        self.quien_vivo = None
        self.carpeta_actual = None

        root.title("Grabadora de reuniones")
        root.geometry("760x640")
        root.minsize(620, 520)
        self.estilo = ttk.Style()
        self.tema = leer_config().get("tema", TEMA_PREDETERMINADO)
        if self.tema not in TEMAS:
            self.tema = TEMA_PREDETERMINADO

        arriba = ttk.Frame(root, padding=12)
        arriba.pack(fill="x")
        self.boton = ttk.Button(arriba, text="●  Grabar", style="Grande.TButton",
                                width=14, command=self.alternar)
        self.boton.pack(side="left")
        self.etiqueta = ttk.Label(arriba, text="Listo para grabar", font=("Segoe UI", 12, "bold"))
        self.etiqueta.pack(side="left", padx=15)
        self.boton_tema = ttk.Button(arriba, command=self.cambiar_tema)
        self.boton_tema.pack(side="right")

        fila_mic = ttk.Frame(root, padding=(12, 0, 12, 8))
        fila_mic.pack(fill="x")
        ttk.Label(fila_mic, text="Micrófono:").pack(side="left")
        self.mics = listar_mics()
        elegido = elegir_mic(self.mics, leer_config().get("micrófono"))
        self.var_mic = tk.StringVar(value=elegido)
        self.aviso_mic = ttk.Label(fila_mic, text="")
        self.aviso_mic.pack(side="right", padx=(8, 0))
        ttk.Button(fila_mic, text="🔄 Actualizar", command=self.actualizar_mics).pack(side="right")
        self.combo_mic = ttk.Combobox(fila_mic, textvariable=self.var_mic, values=self.mics,
                                      state="readonly")
        self.combo_mic.pack(side="left", fill="x", expand=True, padx=8)
        self.combo_mic.bind("<<ComboboxSelected>>", self.cambiar_mic)
        self.grabador.mic_nombre = elegido

        marco = ttk.Frame(root, padding=(12, 0))
        marco.pack(fill="x")
        columnas = ("nombre", "fecha", "hora", "duracion", "estado")
        self.tabla = ttk.Treeview(marco, columns=columnas, show="headings", selectmode="extended",
                                  height=5)
        for col, titulo, ancho in (("nombre", "Nombre", 180), ("fecha", "Fecha", 90),
                                   ("hora", "Hora", 60), ("duracion", "Duración", 80),
                                   ("estado", "Estado", 260)):
            self.tabla.heading(col, text=titulo)
            self.tabla.column(col, width=ancho, anchor="w")
        barra = ttk.Scrollbar(marco, orient="vertical", command=self.tabla.yview)
        self.tabla.configure(yscrollcommand=barra.set)
        self.tabla.pack(side="left", fill="both", expand=True)
        barra.pack(side="right", fill="y")
        self.tabla.bind("<Double-1>", lambda e: self.abrir("transcripcion.txt"))
        self.tabla.bind("<Control-a>", lambda e: self.tabla.selection_set(self.tabla.get_children()))
        self.tabla.bind("<Delete>", lambda e: self.eliminar())

        abajo = ttk.Frame(root, padding=12)
        abajo.pack(side="bottom", fill="x")

        panel = ttk.LabelFrame(root, text="Transcripción en vivo", padding=6)
        panel.pack(fill="both", expand=True, padx=12, pady=(8, 0))
        self.estado_vivo = ttk.Label(panel, text="")
        self.estado_vivo.pack(anchor="w")
        self.texto_vivo = tk.Text(panel, height=8, wrap="word", state="disabled",
                                  font=("Segoe UI", 11), relief="flat", borderwidth=0,
                                  highlightthickness=1, padx=6, pady=4)
        barra_vivo = ttk.Scrollbar(panel, orient="vertical", command=self.texto_vivo.yview)
        self.texto_vivo.configure(yscrollcommand=barra_vivo.set)
        barra_vivo.pack(side="right", fill="y")
        self.texto_vivo.pack(side="left", fill="both", expand=True)
        self.texto_vivo.tag_configure("Yo", font=("Segoe UI", 10, "bold"))
        self.texto_vivo.tag_configure("Otra persona", font=("Segoe UI", 10, "bold"))
        ttk.Button(abajo, text="📄 Ver texto",
                   command=lambda: self.abrir("transcripcion.txt")).pack(side="left")
        ttk.Button(abajo, text="🔊 Escuchar",
                   command=lambda: self.abrir("reunion.wav")).pack(side="left", padx=6)
        ttk.Button(abajo, text="📁 Abrir carpeta",
                   command=lambda: self.abrir("")).pack(side="left")
        ttk.Button(abajo, text="✏ Renombrar", command=self.renombrar).pack(side="left", padx=6)
        ttk.Button(abajo, text="🗑 Eliminar", command=self.eliminar).pack(side="left")
        ttk.Button(abajo, text="🔁 Transcribir de nuevo",
                   command=self.retranscribir).pack(side="right")

        self.aplicar_tema()
        self.marcar_interrumpidas()
        self.nombrar_sin_nombre()
        self.refrescar()
        root.protocol("WM_DELETE_WINDOW", self.cerrar)
        root.after(400, self.revisar_cola)
        root.after(700, self.ofrecer_recuperar)

    # --- lista ---
    def sesiones(self):
        nombres = [n for n in os.listdir(CARPETA) if os.path.isdir(os.path.join(CARPETA, n))]
        return sorted(nombres, reverse=True)

    def marcar_interrumpidas(self):
        for n in self.sesiones():
            c = os.path.join(CARPETA, n)
            info = leer_info(c)
            if info and not info.get("estado", "").startswith(("✔", "Error")):
                guardar_info(c, estado="Interrumpida → usa 'Transcribir de nuevo'")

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
        s.configure("TLabelframe", background=t["fondo"], bordercolor=t["borde"])
        s.configure("TLabelframe.Label", background=t["fondo"], foreground=t["texto"],
                    font=("Segoe UI", 10, "bold"))
        s.configure("Treeview", background=t["campo"], fieldbackground=t["campo"],
                    foreground=t["texto"], rowheight=24)
        s.map("Treeview", background=[("selected", t["seleccion"])],
              foreground=[("selected", "#ffffff")])
        s.configure("Treeview.Heading", background=t["boton"], foreground=t["texto"],
                    relief="flat", font=("Segoe UI", 10, "bold"))
        s.map("Treeview.Heading", background=[("active", t["boton_activo"])])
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

        self.texto_vivo.configure(bg=t["campo"], fg=t["texto"], insertbackground=t["texto"],
                                  selectbackground=t["seleccion"], selectforeground="#ffffff",
                                  highlightbackground=t["borde"], highlightcolor=t["borde"])
        self.texto_vivo.tag_configure("Yo", foreground=t["yo"])
        self.texto_vivo.tag_configure("Otra persona", foreground=t["otra"])
        self.estado_vivo.configure(foreground=t["suave"])
        self.aviso_mic.configure(foreground=t["suave"])
        self.etiqueta.configure(foreground=t["rojo"] if self.grabando else t["verde"])
        self.boton_tema.configure(text="☀ Tema claro" if self.tema == "oscuro" else "🌙 Tema oscuro")
        barra_titulo(self.root, self.tema == "oscuro")

    def cambiar_tema(self):
        self.tema = "claro" if self.tema == "oscuro" else "oscuro"
        guardar_config(tema=self.tema)
        self.aplicar_tema()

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

    def refrescar(self):
        seleccion = self.tabla.selection()
        self.tabla.delete(*self.tabla.get_children())
        for n in self.sesiones():
            info = leer_info(os.path.join(CARPETA, n))
            if not info:
                continue
            fecha = datetime.datetime.fromisoformat(info["fecha"])
            self.tabla.insert("", "end", iid=n, values=(
                info.get("nombre", ""), f"{fecha:%d/%m/%Y}", f"{fecha:%H:%M}",
                fmt_tiempo(info.get("duracion", 0)), info.get("estado", "")))
        existentes = [s for s in seleccion if self.tabla.exists(s)]
        if existentes:
            self.tabla.selection_set(existentes)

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
        self.root.after(400, self.revisar_cola)

    def agregar_vivo(self, inicio, quien, texto):
        t = self.texto_vivo
        t.configure(state="normal")
        if quien != self.quien_vivo:
            if t.index("end-1c") != "1.0":
                t.insert("end", "\n")
            t.insert("end", f"[{fmt_tiempo(inicio)}] {quien}:\n", quien)
            self.quien_vivo = quien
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
        if not messagebox.askyesno(
                "Reunión interrumpida",
                f"Se encontró{'ron' if len(pendientes) > 1 else ''} {len(pendientes)} "
                f"grabación{'es' if len(pendientes) > 1 else ''} que se cortó "
                "(por ejemplo, por un apagón).\n\n¿Recuperar el audio y transcribir ahora?"):
            return

        def tarea():
            self.procesando += 1
            try:
                for c in pendientes:
                    try:
                        guardar_info(c, estado="Recuperando audio…")
                        self.avisar()
                        finalizar_audio(c)
                        transcribir_sesion(c, self.avisar)
                    except Exception as e:
                        guardar_info(c, estado=f"Error: {e}")
                        self.avisar()
            finally:
                self.procesando -= 1
        threading.Thread(target=tarea, daemon=True).start()

    def avisar(self):
        self.cola.put(1)

    def seleccionada(self):
        sel = self.tabla.selection()
        if not sel:
            messagebox.showinfo("Elige una", "Primero selecciona una reunión de la lista.")
            return None
        if len(sel) > 1:
            messagebox.showinfo("Elige solo una", "Esta opción funciona con una reunión a la vez.")
            return None
        return os.path.join(CARPETA, sel[0])

    def abrir(self, archivo):
        if archivo == "" and not self.tabla.selection():
            os.startfile(CARPETA)
            return
        c = self.seleccionada()
        if not c:
            return
        ruta = os.path.join(c, archivo) if archivo else c
        if archivo == "transcripcion.txt" and not os.path.exists(ruta):
            ruta = os.path.join(c, NOMBRE_VIVO)  # todavía no hay versión final: se abre el borrador
        if os.path.exists(ruta):
            os.startfile(ruta)
        else:
            messagebox.showinfo("Todavía no", "Ese archivo aún no está listo.")

    def renombrar(self):
        c = self.seleccionada()
        if not c:
            return
        actual = (leer_info(c) or {}).get("nombre", "")
        nuevo = simpledialog.askstring("Renombrar", "Nombre de la reunión:",
                                       initialvalue=actual, parent=self.root)
        if nuevo is None:
            return
        guardar_info(c, nombre=nuevo.strip())
        self.refrescar()

    def eliminar(self):
        sel = self.tabla.selection()
        if not sel:
            messagebox.showinfo("Elige una", "Primero selecciona una o más reuniones de la lista.")
            return
        if len(sel) == 1:
            nombre = (leer_info(os.path.join(CARPETA, sel[0])) or {}).get("nombre") or sel[0]
            pregunta = f"¿Eliminar la reunión «{nombre}»?"
        else:
            pregunta = f"¿Eliminar las {len(sel)} reuniones seleccionadas?"
        if not messagebox.askyesno(
                "Confirmar eliminación",
                pregunta + "\n\nSe borrarán el audio y la transcripción. No se puede deshacer.",
                icon="warning", default="no"):
            return
        fallos = []
        for n in sel:
            try:
                shutil.rmtree(os.path.join(CARPETA, n))
            except Exception as e:
                fallos.append(f"{n}: {e}")
        if fallos:
            messagebox.showerror("No se pudo eliminar",
                                 "\n".join(fallos) + "\n\n(¿Se está transcribiendo o reproduciendo?)")
        self.refrescar()

    # --- grabar ---
    def alternar(self):
        if not self.grabando:
            self.fecha_inicio = datetime.datetime.now()
            # La carpeta se crea YA: así, si se corta la luz, queda algo que recuperar.
            carpeta = os.path.join(CARPETA, f"{self.fecha_inicio:%Y-%m-%d_%H-%M-%S}")
            os.makedirs(carpeta, exist_ok=True)
            guardar_info(carpeta, fecha=self.fecha_inicio.isoformat(timespec="seconds"),
                         duracion=0, nombre=nombre_aleatorio(), estado="Grabando…")
            self.carpeta_actual = carpeta
            self.grabador.iniciar(carpeta)
            self.limpiar_vivo()
            self.vivo = Vivo(carpeta, self.cola_vivo.put)
            self.vivo.iniciar()
            self.grabando = True
            self.aviso_error_mostrado = False
            self.boton.configure(text="■  Detener")
            self.refrescar()
            self.tic()
        else:
            self.grabando = False
            self.boton.configure(text="●  Grabar")
            self.etiqueta.configure(text="Guardando…")
            duracion = self.grabador.detener()
            carpeta, vivo = self.carpeta_actual, self.vivo
            self.vivo = None
            guardar_info(carpeta, duracion=duracion, estado="Guardando audio…")
            self.refrescar()
            self.etiqueta.configure(text="Listo para grabar", foreground=self.color("verde"))
            threading.Thread(target=self.procesar, args=(carpeta, vivo), daemon=True).start()

    def tic(self):
        if not self.grabando:
            return
        seg = time.perf_counter() - self.grabador.inicio
        self.etiqueta.configure(text=f"🔴 Grabando…  {fmt_tiempo(seg)}", foreground=self.color("rojo"))
        if self.grabador.errores and not self.aviso_error_mostrado:
            self.aviso_error_mostrado = True
            messagebox.showwarning("Problema con el audio",
                                   "No se pudo grabar:\n\n" + "\n".join(self.grabador.errores))
        self.root.after(500, self.tic)

    def procesar(self, carpeta, vivo):
        self.procesando += 1
        try:
            if vivo:
                vivo.detener()  # termina el trozo que está transcribiendo y se aparta
            finalizar_audio(carpeta)
            guardar_info(carpeta, estado="En espera para transcribir…")
            self.avisar()
            transcribir_sesion(carpeta, self.avisar)
        except Exception as e:
            guardar_info(carpeta, estado=f"Error: {e}")
            self.avisar()
        finally:
            self.procesando -= 1

    def retranscribir(self):
        c = self.seleccionada()
        if not c:
            return
        guardar_info(c, estado="En espera para transcribir…")
        self.refrescar()

        def tarea():
            self.procesando += 1
            try:
                finalizar_audio(c)  # si quedaron .pcm de una grabación cortada, los convierte
                transcribir_sesion(c, self.avisar)
            except Exception as e:
                guardar_info(c, estado=f"Error: {e}")
                self.avisar()
            finally:
                self.procesando -= 1
        threading.Thread(target=tarea, daemon=True).start()

    def cerrar(self):
        if self.grabando:
            if not messagebox.askyesno(
                    "Grabando",
                    "Estás grabando. ¿Detener y cerrar?\n\nLo grabado hasta ahora está guardado: "
                    "la próxima vez que abras el programa podrás recuperarlo y transcribirlo."):
                return
            self.grabando = False
            self.grabador.detener()  # deja los archivos de audio bien cerrados
            if self.vivo:
                self.vivo.activo = False
        elif self.procesando:
            if not messagebox.askyesno("Transcribiendo",
                                       "Todavía se está transcribiendo. Si cierras, después puedes "
                                       "usar 'Transcribir de nuevo'. ¿Cerrar igual?"):
                return
        self.root.destroy()


def mostrar_error(tipo, valor, rastro):
    """Si algo falla, lo muestra en pantalla y lo guarda en errores.txt."""
    import traceback
    texto = "".join(traceback.format_exception(tipo, valor, rastro))
    with open(os.path.join(CARPETA, "errores.txt"), "a", encoding="utf-8") as f:
        f.write(f"\n--- {datetime.datetime.now():%d/%m/%Y %H:%M} ---\n{texto}")
    messagebox.showerror("Error", f"{valor}\n\n(Detalle guardado en errores.txt)")


if __name__ == "__main__":
    ventana = tk.Tk()
    ventana.report_callback_exception = mostrar_error
    App(ventana)
    ventana.mainloop()