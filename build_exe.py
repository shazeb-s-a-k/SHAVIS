import os
import sys
import subprocess

def build():
    print("=======================================================")
    print("    Building Standalone Executable for SHAVIS")
    print("=======================================================")
    
    # Check PyInstaller
    try:
        import PyInstaller
    except ImportError:
        print("[*] PyInstaller not detected. Installing...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
    
    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--name=SHAVIS",
        "--noconfirm",
        "--onedir",
        "--windowed",
        "--add-data=face.png;.",
        "--add-data=config;config",
        "--add-data=plugins;plugins",
        "--add-data=actions;actions",
        "--add-data=core;core",
        "--add-data=dashboard;dashboard",
        "--add-data=memory;memory",
        "--add-data=models;models",
        "--hidden-import=PyQt6",
        "--hidden-import=PyQt6.QtCore",
        "--hidden-import=PyQt6.QtGui",
        "--hidden-import=PyQt6.QtWidgets",
        "--hidden-import=numpy",
        "--hidden-import=sounddevice",
        "--hidden-import=google.genai",
        "--hidden-import=requests",
        "--hidden-import=bs4",
        "main.py"
    ]
    
    print("[*] Running PyInstaller command:")
    print(" ".join(cmd))
    subprocess.check_call(cmd)
    print("\n[SUCCESS] Build complete! Executable located in 'dist/SHAVIS/SHAVIS.exe'")

if __name__ == "__main__":
    build()
