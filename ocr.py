"""Lee el texto de imagenes con el OCR de Windows (sin instalar nada).

Las fotos de las prendas suelen traer texto ("VESTIDO CUT-OUT ZARA TALLA S"):
con eso se sabe qué prenda es aunque la IA no la reconozca. (Copiado de hipertex-avisos/ocr.py.)
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

# PowerShell 5.1 trae WinRT; se espera la operacion async con AsTask.
SCRIPT = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, [Type]$tipo) { $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
[void][Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
[void][Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics, ContentType = WindowsRuntime]
[void][Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$salida = @{}
foreach ($ruta in (Get-Content -LiteralPath $env:AUTOMK_OCR_LISTA -Encoding UTF8)) {
  if (-not $ruta) { continue }
  try {
    $archivo = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($ruta)) ([Windows.Storage.StorageFile])
    $flujo = $null
    $flujo = Esperar ($archivo.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
    $deco = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($flujo)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $escala = [Math]::Max(1, [Math]::Min(4, [Math]::Floor(1600 / [Math]::Max(1, $deco.PixelWidth))))
    $tr = New-Object Windows.Graphics.Imaging.BitmapTransform
    $tr.ScaledWidth = $deco.PixelWidth * $escala
    $tr.ScaledHeight = $deco.PixelHeight * $escala
    $tr.InterpolationMode = [Windows.Graphics.Imaging.BitmapInterpolationMode]::Fant
    $bmp = Esperar ($deco.GetSoftwareBitmapAsync([Windows.Graphics.Imaging.BitmapPixelFormat]::Bgra8, [Windows.Graphics.Imaging.BitmapAlphaMode]::Premultiplied, $tr, [Windows.Graphics.Imaging.ExifOrientationMode]::IgnoreExifOrientation, [Windows.Graphics.Imaging.ColorManagementMode]::DoNotColorManage)) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $res = Esperar ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
    $salida[$ruta] = (($res.Lines | ForEach-Object { $_.Text }) -join [Environment]::NewLine)
  } catch { $salida[$ruta] = '' } finally { if ($flujo) { $flujo.Dispose() } }
}
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$salida | ConvertTo-Json -Compress
"""

RAIZ = Path(__file__).resolve().parent
TEMP = RAIZ / "logs" / "ocr"


def leer(rutas: list[Path | str], timeout: int = 45) -> dict[str, str]:
    """Texto de cada imagen (PNG/JPG). Las que fallan devuelven ''."""
    rutas = [str(Path(r).resolve()) for r in rutas if r and Path(r).exists()]
    if not rutas:
        return {}
    TEMP.mkdir(parents=True, exist_ok=True)
    import tempfile
    with tempfile.NamedTemporaryFile("w", suffix=".txt", dir=TEMP, delete=False, encoding="utf-8-sig") as fh:
        fh.write("\n".join(rutas))  # nombre único: la tarea programada y la página pueden leer a la vez
        lista = Path(fh.name)
    try:
        # El script va como argumento (-Command): no hay archivo .ps1 ni cambio de politica.
        r = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", SCRIPT],
            capture_output=True, timeout=timeout,
            env={**os.environ, "AUTOMK_OCR_LISTA": str(lista)},
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        datos = json.loads(r.stdout.decode("utf-8", "replace") or "{}")
    except subprocess.TimeoutExpired:
        print(f"   (OCR: se pasó de {timeout} s; se sigue sin el texto de la foto)")
        return {}
    except (OSError, ValueError):
        return {}
    finally:
        try:
            lista.unlink()
        except OSError:
            pass
    if isinstance(datos, str):  # una sola ruta: ConvertTo-Json no hace objeto si viene vacio
        datos = {rutas[0]: datos}
    return {k: " ".join(str(v or "").split()) for k, v in datos.items()}


def leer_una(ruta: Path | str) -> str:
    return next(iter(leer([ruta]).values()), "")
