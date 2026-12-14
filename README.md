# 🎙️ Grabadora de reuniones

Aplicación de escritorio para **Windows** que graba tus reuniones (Meet, Zoom, Teams, llamadas…) y las **transcribe al español**, gratis y **sin internet**, usando [Whisper](https://github.com/SYSTRAN/faster-whisper).

![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)

## ✨ Qué hace

- **Graba dos pistas a la vez**: tu micrófono (**Yo**) y el audio del PC (**Otra persona**), así la transcripción separa quién dijo qué.
- **Transcripción en vivo**: el texto aparece en pantalla mientras hablas y se va guardando en `transcripcion_vivo.txt`.
- **Transcripción final** más cuidada al detener la grabación (`transcripcion.txt`).
- **A prueba de apagones**: el audio se escribe en disco cada ~1 segundo. Si se va la luz o se cierra el programa, al abrirlo de nuevo ofrece **recuperar** la reunión.
- **Atajos de teclado globales**, sin abrir ventanas: **`Ctrl+Alt+G`** empieza o detiene la grabación y **`Ctrl+Alt+P`** la pausa o la reanuda. Funcionan aunque estés en Meet, Teams o Zoom; cada acción se confirma con un aviso pequeño de Windows.
- **Vive en la bandeja** (junto al reloj): la **X** esconde la ventana y el programa sigue escuchando los atajos. Icono gris = en espera, rojo = grabando, ámbar = en pausa. Clic en el icono abre la ventana; clic derecho: grabar, pausar, iniciar con Windows, salir.
- **Iniciar con Windows** (casilla abajo o menú de la bandeja): arranca escondido en la bandeja, listo para `Ctrl+Alt+G`.
- **Pausar y reanudar** sin cortar la reunión: el tiempo en pausa no se graba y las dos pistas siguen sincronizadas.
- **Lista de reuniones** con nombre, fecha, hora, duración y estado, y **los botones de cada reunión en su propia fila** (ver texto, escuchar, carpeta, renombrar, eliminar). La reunión en curso muestra ⏸ / ▶ y ■ en su fila.
- **Tú decides cuándo transcribir**: cada reunión tiene **▶ Transcribir**, **■ Parar** (se retoma después) y **🔁 Rehacer**. Con la transcripción automática apagada, la reunión queda «Sin transcribir» y no gasta procesador; **▶ Transcribir pendientes** las procesa todas, una tras otra, cuando te convenga.
- **Separa a cada persona que habla por el PC** (opcional): al transcribir, agrupa por su voz a los demás participantes y los escribe como **Persona 1, Persona 2, Persona 3…** (Persona 1 = quien más habla). Funciona sin internet con [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx); suma ~1-2 min por hora de reunión y la primera vez descarga un modelo de 25 MB. Puede equivocarse cuando dos hablan a la vez o con voces muy parecidas.
- **⚙ Configuración**: carpeta donde se guardan las reuniones (ofrece mover las que ya hay), transcribir automáticamente o no, transcripción en vivo sí/no, modelo, idioma, tu nombre y el de los demás en el texto, atajos de teclado, iniciar con Windows y tema.
- Sube automáticamente el volumen de micrófonos muy bajos (por ejemplo, el de la cámara) para que la transcripción salga bien.
- Recuerda el micrófono elegido.
- **Tema oscuro** (predeterminado) **o claro**: se cambia con el botón de arriba a la derecha y se recuerda.

## 📋 Requisitos

- Windows 10 u 11
- [Python 3.10 o superior](https://www.python.org/downloads/) — al instalar, marca **"Add python.exe to PATH"**
- ~500 MB libres para el modelo de Whisper (se descarga solo la primera vez)

## 🚀 Instalación

1. Descarga el proyecto:

   ```bash
   git clone https://github.com/lokogam/grabadora-reuniones.git
   ```

   o en GitHub: **Code → Download ZIP** y descomprímelo en una carpeta fija (por ejemplo `Documentos\grabadora-reuniones`).

2. Haz doble clic en **`instalar.bat`**. Instala las dependencias:

   ```bash
   python -m pip install -r requirements.txt
   ```

3. Haz doble clic en **`crear icono en escritorio.bat`** para tener el acceso directo (ver abajo).

## 🖥️ Crear el icono en el escritorio

Ejecuta **`crear icono en escritorio.bat`** (doble clic). Crea en tu Escritorio el acceso directo **"Grabadora de reuniones"**, que abre el programa sin ventana negra de consola.

> ⚠️ No muevas la carpeta del proyecto después de crear el icono. Si la mueves, vuelve a ejecutar el `.bat`.

Si prefieres hacerlo a mano desde **PowerShell**, ubicado dentro de la carpeta del proyecto:

```powershell
$pyw = (Get-Command pythonw).Source
$ws  = New-Object -ComObject WScript.Shell
$s   = $ws.CreateShortcut([Environment]::GetFolderPath('Desktop') + '\Grabadora de reuniones.lnk')
$s.TargetPath       = $pyw
$s.Arguments        = '"' + (Resolve-Path .\grabadora.py) + '"'
$s.WorkingDirectory = (Get-Location).Path
$s.IconLocation     = "$env:SystemRoot\System32\SndVol.exe,0"
$s.Save()
```

## ▶️ Uso

1. Abre el programa (icono del escritorio o **`Iniciar grabadora.bat`**).
2. Elige tu **micrófono** en la lista. Si conectaste o quitaste uno con el programa abierto, pulsa **🔄 Actualizar** para volver a buscarlos.
3. Pulsa **● Grabar** (o **`Ctrl+Alt+G`** desde cualquier programa). Verás el tiempo en rojo y la transcripción en vivo abajo.
4. **⏸ Pausar** (o **`Ctrl+Alt+P`**) detiene la grabación sin cerrarla; **▶ Reanudar** sigue en la misma reunión.
5. Pulsa **■ Detener** (o **`Ctrl+Alt+G`** otra vez). El audio se guarda y comienza la transcripción final; un aviso te dice cuándo termina.
6. Cada reunión tiene sus botones en su fila:

| Botón | Qué hace |
|---|---|
| 📄 Ver texto | Abre la transcripción (doble clic en la fila hace lo mismo) |
| 🔊 Escuchar | Reproduce el audio mezclado |
| 📁 Abrir carpeta | Abre la carpeta de la reunión (**📁 Carpeta de reuniones**, abajo, abre la general) |
| ▶ Transcribir · ■ Parar · 🔁 Rehacer | Inicia, detiene o repite la transcripción de esa reunión (una a la vez; las demás esperan su turno) |
| ✏ Renombrar | Cambia el nombre de la reunión |
| 🗑 Eliminar | Borra audio y transcripción. Clic selecciona, `Ctrl+clic` suma varias, `Ctrl+A` todas, `Supr` borra las seleccionadas |

Los atajos se cambian en **⚙ Configuración** (por ejemplo `ctrl+shift+f9`). Si otro programa ya usa la combinación, la grabadora lo avisa.

La configuración se guarda en `%APPDATA%\GrabadoraReuniones\config.json`, aparte de las reuniones, para que la carpeta de reuniones se pueda cambiar.

## 📁 Dónde se guarda todo

```
Documentos\Reuniones grabadas\    ← o la carpeta que elijas en ⚙ Configuración
├── errores.txt                 ← registro de errores (si los hay)
└── 2026-10-26_15-30-00\        ← una carpeta por reunión
    ├── info.json               ← nombre, fecha, duración, estado
    ├── mic.wav                 ← tu voz
    ├── sistema.wav             ← la otra persona
    ├── reunion.wav             ← ambas pistas mezcladas
    ├── transcripcion_vivo.txt  ← borrador en vivo
    └── transcripcion.txt       ← transcripción final
```

Ejemplo de transcripción:

```
Reunión del 26/10/2026 a las 15:30
Duración: 00:42:10
--------------------------------------------------

[00:00:02] Yo:
    Hola, ¿me escuchas bien?

[00:00:05] Otra persona:
    Sí, perfecto. Empecemos con el informe.
```

## ⚙️ Ajustes

Todo se cambia en **⚙ Configuración** (arriba a la derecha):

| Ajuste | Por defecto | Descripción |
|---|---|---|
| Carpeta de reuniones | `Documentos\Reuniones grabadas` | Al cambiarla ofrece mover allá las reuniones existentes |
| Transcribir automáticamente | Sí | Si se apaga, se transcribe a mano con ▶ Transcribir |
| Transcripción en vivo | Sí | Si se apaga, durante la reunión solo se graba el audio |
| Modelo | `small` | `base` = más rápido · `small` = equilibrado · `medium` = más preciso (más lento) |
| Idioma | Español | Español, inglés o detectar automáticamente |
| Nombres | `Yo` / `Otra persona` | Cómo aparece cada pista en la transcripción |
| Separar las voces de los demás | No | Persona 1, Persona 2… en vez de «Otra persona» (solo en la transcripción final) |
| Atajos | `Ctrl+Alt+G` / `Ctrl+Alt+P` | Grabar/detener y pausar/reanudar |
| Iniciar con Windows | No | Arranca escondida en la bandeja |

## 🛠️ Solución de problemas

- **"Falta instalar"** al abrir → ejecuta `instalar.bat`.
- **No se graba a la otra persona** → el audio de la reunión debe salir por el **dispositivo de salida predeterminado** de Windows (parlantes/audífonos).
- **Mi voz no aparece** → revisa que el micrófono correcto esté elegido en la lista.
- **La primera transcripción tarda** → la primera vez descarga el modelo (~500 MB).
- **"En vivo: atrasada"** → el PC no alcanza a transcribir en tiempo real; no pasa nada, se completa al detener. Puedes elegir el modelo `base` o apagar la transcripción en vivo en ⚙ Configuración.
- **Se cortó la luz / se cerró el programa** → al abrirlo pregunta si quieres recuperar la grabación. Después pulsa **▶ Transcribir** en su fila.
- Los errores quedan en `errores.txt`, dentro de la carpeta de reuniones.

## 📦 Archivos del proyecto

| Archivo | Descripción |
|---|---|
| `grabadora.py` | El programa |
| `instalar.bat` | Instala las dependencias |
| `Iniciar grabadora.bat` | Abre el programa |
| `crear icono en escritorio.bat` | Crea el acceso directo en el Escritorio |
| `requirements.txt` | Dependencias de Python |

## 🔒 Privacidad

Todo se procesa **en tu computador**. Ni el audio ni el texto se envían a internet (solo se descarga el modelo de Whisper la primera vez). Recuerda avisar a los participantes antes de grabar una reunión.
