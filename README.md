# 🎙️ Grabadora de reuniones

Aplicación de escritorio para **Windows** que graba tus reuniones (Meet, Zoom, Teams, llamadas…) y las **transcribe al español**, gratis y **sin internet**, usando [Whisper](https://github.com/SYSTRAN/faster-whisper).

![Python](https://img.shields.io/badge/Python-3.10%2B-blue) ![Windows](https://img.shields.io/badge/Windows-10%20%7C%2011-0078D6)

## ✨ Qué hace

- **Graba dos pistas a la vez**: tu micrófono (**Yo**) y el audio del PC (**Otra persona**), así la transcripción separa quién dijo qué.
- **Transcripción en vivo**: el texto aparece en pantalla mientras hablas y se va guardando en `transcripcion_vivo.txt`.
- **Transcripción final** más cuidada al detener la grabación (`transcripcion.txt`).
- **A prueba de apagones**: el audio se escribe en disco cada ~1 segundo. Si se va la luz o se cierra el programa, al abrirlo de nuevo ofrece **recuperar** la reunión.
- **Lista de reuniones** con nombre, fecha, hora, duración y estado. Puedes renombrar, escuchar, abrir la carpeta, eliminar o volver a transcribir.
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
3. Pulsa **● Grabar**. Verás el tiempo en rojo y la transcripción en vivo abajo.
4. Pulsa **■ Detener**. El audio se guarda y comienza la transcripción final (el estado se ve en la lista).
5. Con una reunión seleccionada:

| Botón | Qué hace |
|---|---|
| 📄 Ver texto | Abre la transcripción (doble clic en la fila hace lo mismo) |
| 🔊 Escuchar | Reproduce el audio mezclado |
| 📁 Abrir carpeta | Abre la carpeta de la reunión (o la general si no hay selección) |
| ✏ Renombrar | Cambia el nombre de la reunión |
| 🗑 Eliminar | Borra audio y transcripción (tecla `Supr`; `Ctrl+A` selecciona todas) |
| 🔁 Transcribir de nuevo | Repite la transcripción (útil si se interrumpió) |

## 📁 Dónde se guarda todo

```
Documentos\Reuniones grabadas\
├── config.json                 ← micrófono y tema elegidos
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

Al inicio de `grabadora.py`:

| Variable | Por defecto | Descripción |
|---|---|---|
| `MODELO` | `"small"` | `"base"` = más rápido · `"small"` = equilibrado · `"medium"` = más preciso (más lento) |
| `CARPETA` | `Documentos\Reuniones grabadas` | Dónde se guardan las reuniones |
| `SR` | `16000` | Frecuencia de muestreo (16 kHz es lo ideal para Whisper) |

## 🛠️ Solución de problemas

- **"Falta instalar"** al abrir → ejecuta `instalar.bat`.
- **No se graba a la otra persona** → el audio de la reunión debe salir por el **dispositivo de salida predeterminado** de Windows (parlantes/audífonos).
- **Mi voz no aparece** → revisa que el micrófono correcto esté elegido en la lista.
- **La primera transcripción tarda** → la primera vez descarga el modelo (~500 MB).
- **"En vivo: atrasada"** → el PC no alcanza a transcribir en tiempo real; no pasa nada, se completa al detener. Puedes usar `MODELO = "base"`.
- **Se cortó la luz / se cerró el programa** → al abrirlo pregunta si quieres recuperar la grabación. También puedes usar **🔁 Transcribir de nuevo**.
- Los errores quedan en `Documentos\Reuniones grabadas\errores.txt`.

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
