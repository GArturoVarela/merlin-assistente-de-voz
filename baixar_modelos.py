# -*- coding: utf-8 -*-
"""Baixa o que o Merlin precisa e que não vai no repositório: a voz, o modelo de reconhecimento
de voz e os modelos do Whisper. Rodado pelo instalar.bat; pode rodar de novo sem problema."""
import sys
import urllib.request
from pathlib import Path

BASE = Path(__file__).resolve().parent
PIPER = "https://huggingface.co/rhasspy/piper-voices/resolve/main/pt/pt_BR/faber/medium/"
ARQUIVOS = [
    (PIPER + "pt_BR-faber-medium.onnx", BASE / "vozes" / "pt_BR-faber-medium.onnx"),
    (PIPER + "pt_BR-faber-medium.onnx.json", BASE / "vozes" / "pt_BR-faber-medium.onnx.json"),
    ("https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/"
     "wespeaker_en_voxceleb_resnet34_LM.onnx", BASE / "modelos" / "voz" / "wespeaker_resnet34.onnx"),
]


def baixar(url, destino):
    if destino.exists() and destino.stat().st_size > 0:
        print(f"  já existe: {destino.relative_to(BASE)}")
        return
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(destino.suffix + ".parcial")

    def progresso(blocos, tam, total):
        if total > 0:
            print(f"\r  {destino.name}: {min(100, blocos * tam * 100 // total)}%", end="", flush=True)
    urllib.request.urlretrieve(url, tmp, progresso)
    tmp.replace(destino)
    print()


def whisper(cuda):
    """Baixa os modelos do Whisper agora, para o primeiro uso não demorar."""
    from faster_whisper import download_model
    nomes = ["small"] + (["large-v3-turbo"] if cuda else [])
    for n in nomes:
        print(f"  Whisper {n}...", flush=True)
        download_model(n, cache_dir=str(BASE / "modelos"))


def tem_cuda():
    import glob
    import os
    for d in glob.glob(str(BASE / ".venv" / "Lib" / "site-packages" / "nvidia" / "*" / "bin")):
        os.add_dll_directory(d)
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


if __name__ == "__main__":
    print("Baixando a voz e o modelo de reconhecimento de voz...")
    for url, destino in ARQUIVOS:
        baixar(url, destino)
    cuda = tem_cuda()
    print("Placa NVIDIA encontrada: o Whisper vai rodar na GPU." if cuda else
          "Sem placa NVIDIA (ou sem driver): o Whisper vai rodar no processador, com o modelo 'small'.")
    print("Baixando os modelos do Whisper (pode levar alguns minutos)...")
    whisper(cuda)
    print("Pronto.")
    sys.exit(0)
