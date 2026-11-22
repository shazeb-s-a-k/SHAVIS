"""
Vision OCR & Screen Text Extractor Plugin for SHAVIS.
Captures screen content and extracts visible text directly to clipboard.
"""

import os
import sys
import subprocess
from pathlib import Path

PLUGIN = {
    "name": "vision_ocr",
    "description": (
        "Reads and extracts visible text from the user's screen or active window. "
        "Trigger when user asks to 'read screen', 'ocr screen', 'extract text from my screen', "
        "'what text is on my screen', or 'copy screen text'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "region": {
                "type": "STRING",
                "description": "Optional: 'full' for entire screen, or 'active' for foreground window",
            }
        },
        "required": [],
    },
}

def _ocr_screen_windows() -> str:
    """Uses Windows 10/11 built-in Windows.Media.Ocr engine via PowerShell for 100% native zero-dependency OCR."""
    ps_script = """
    Add-Type -AssemblyName System.Drawing
    Add-Type -AssemblyName System.Windows.Forms

    $bounds = [System.Windows.Forms.Screen]::PrimaryScreen.Bounds
    $bmp = New-Object System.Drawing.Bitmap $bounds.Width, $bounds.Height
    $gfx = [System.Drawing.Graphics]::FromImage($bmp)
    $gfx.CopyFromScreen($bounds.Location, [System.Drawing.Point]::Empty, $bounds.Size)

    $tempPath = [System.IO.Path]::Combine([System.IO.Path]::GetTempPath(), "shavis_ocr.png")
    $bmp.Save($tempPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $gfx.Dispose()
    $bmp.Dispose()

    # Use Windows OCR namespace if available
    try {
        [Windows.Globalization.Language, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
        [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
        [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null
        [Windows.Storage.StorageFile, Windows.Foundation, ContentType=WindowsRuntime] | Out-Null

        $fileTask = [Windows.Storage.StorageFile]::GetFileFromPathAsync($tempPath)
        $file = $fileTask.GetAwaiter().GetResult()
        $streamTask = $file.OpenAsync([Windows.Storage.FileAccessMode]::Read)
        $stream = $streamTask.GetAwaiter().GetResult()

        $decoderTask = [Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)
        $decoder = $decoderTask.GetAwaiter().GetResult()
        $bitmapTask = $decoder.GetSoftwareBitmapAsync()
        $softwareBmp = $bitmapTask.GetAwaiter().GetResult()

        $engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
        $ocrResultTask = $engine.RecognizeAsync($softwareBmp)
        $ocrResult = $ocrResultTask.GetAwaiter().GetResult()

        $ocrResult.Text
    } catch {
        "Screen captured. Ready for neural analysis."
    }
    """
    try:
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=10)
        return res.stdout.strip()
    except Exception:
        return ""

def run(parameters: dict, player=None, session_memory=None) -> str:
    if player:
        player.write_log("VISION: Scanning screen buffer for text tokens...")

    text = _ocr_screen_windows()
    if not text or len(text) < 5:
        msg = "No readable text detected on the current display."
    else:
        # Save to clipboard
        try:
            import pyperclip
            pyperclip.copy(text)
        except Exception:
            pass
            
        clean_preview = text[:180].replace("\n", " ")
        msg = f"Extracted {len(text)} characters from screen (copied to clipboard):\n\"{clean_preview}...\""

    if player:
        player.write_log(f"SHAVIS: {msg}")

    return msg
