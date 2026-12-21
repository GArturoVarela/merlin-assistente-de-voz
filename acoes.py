# -*- coding: utf-8 -*-
"""Ações de tela que o Claude usa pelo Merlin.

Uso: python acoes.py <comando> [argumentos]
  monitores                 lista os monitores (1 = principal)
  tela [N]                  print do monitor N (padrão 1)
  clicar X Y [N]            clica no ponto X,Y do último print do monitor N
  duplo X Y [N] | direito X Y [N]
  digitar TEXTO | teclas ctrl+l | rolar N
  janelas | focar TRECHO | mover N [TRECHO]
  pdf                       acha o PDF aberto (ou os mais recentes) e extrai o texto
  pdf CAMINHO_OU_LINK       extrai o texto desse PDF para area\\pdf.txt
  pdfbusca TERMO [TERMO...] procura no último PDF extraído (sem acento/maiúscula), com página
"""
import ctypes
import json
import sys
import time
from pathlib import Path

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass

import pyautogui  # noqa: E402

pyautogui.FAILSAFE = True  # mouse no canto superior esquerdo interrompe
pyautogui.PAUSE = 0.05
AREA = Path(__file__).resolve().parent / "area"
AREA.mkdir(exist_ok=True)
ESCALAS = AREA / "escalas.json"
LARGURA_MAX = 1366  # prints maiores são reduzidos (e os cliques convertidos de volta)


def monitores():
    """Lista de (esquerda, topo, largura, altura), o principal primeiro."""
    import win32api
    lista = []
    for h, _, r in win32api.EnumDisplayMonitors():
        info = win32api.GetMonitorInfo(h)
        l, t, rr, b = info["Monitor"]
        lista.append((l, t, rr - l, b - t, bool(info["Flags"] & 1)))
    lista.sort(key=lambda m: (not m[4], m[0]))
    return [m[:4] for m in lista]


def colar(texto):
    """Digita via área de transferência (funciona com acentos) e devolve o conteúdo antigo."""
    import win32clipboard as cb
    antigo = None
    cb.OpenClipboard()
    try:
        if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT):
            antigo = cb.GetClipboardData(cb.CF_UNICODETEXT)
        cb.EmptyClipboard()
        cb.SetClipboardText(texto, cb.CF_UNICODETEXT)
    finally:
        cb.CloseClipboard()
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.15)
    if antigo is not None:
        cb.OpenClipboard()
        try:
            cb.EmptyClipboard()
            cb.SetClipboardText(antigo, cb.CF_UNICODETEXT)
        finally:
            cb.CloseClipboard()


def janelas():
    import win32gui
    res = []

    def cb(h, _):
        if win32gui.IsWindowVisible(h) and win32gui.GetWindowText(h).strip():
            res.append((h, win32gui.GetWindowText(h)))
    win32gui.EnumWindows(cb, None)
    return res


PASTAS_PDF = [Path.home() / p for p in ("Downloads", "OneDrive/Desktop", "OneDrive/Documentos",
                                          "OneDrive/Documents", "Desktop", "Documents")]
PDF_TXT = AREA / "pdf.txt"
NAVEGADORES = ("google chrome", "microsoft edge", "mozilla firefox", "opera", "brave")


def sem_acento(t):
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn")


def pdfs_recentes(n=8):
    achados = []
    for pasta in PASTAS_PDF:
        if pasta.exists():
            for i, p in enumerate(pasta.rglob("*.pdf")):
                if i > 4000:
                    break
                try:
                    achados.append((p.stat().st_mtime, p))
                except OSError:
                    pass
    achados.sort(reverse=True)
    vistos, lista = set(), []
    for _, p in achados:
        if p.name not in vistos:
            vistos.add(p.name)
            lista.append(p)
    return lista[:n]


def ler_area_transferencia():
    import win32clipboard as cb
    cb.OpenClipboard()
    try:
        return cb.GetClipboardData(cb.CF_UNICODETEXT) if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT) else None
    finally:
        cb.CloseClipboard()


def escrever_area_transferencia(texto):
    import win32clipboard as cb
    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        if texto is not None:
            cb.SetClipboardText(texto, cb.CF_UNICODETEXT)
    finally:
        cb.CloseClipboard()


def endereco_do_navegador(h):
    """Copia o endereço da aba ativa do navegador (Ctrl+L, Ctrl+C, Esc) e devolve a área de transferência."""
    import win32con
    import win32gui
    antigo = ler_area_transferencia()
    try:
        win32gui.ShowWindow(h, win32con.SW_SHOW)
        pyautogui.press("alt")
        win32gui.SetForegroundWindow(h)
        time.sleep(0.25)
        escrever_area_transferencia("")
        pyautogui.hotkey("ctrl", "l")
        time.sleep(0.12)
        pyautogui.hotkey("ctrl", "c")
        time.sleep(0.15)
        pyautogui.press("esc")
        return (ler_area_transferencia() or "").strip()
    finally:
        escrever_area_transferencia(antigo)


def achar_pdf_aberto():
    """Procura o PDF que está aberto: título com .pdf (arquivo local) ou navegador mostrando um PDF."""
    import urllib.parse
    import win32gui
    import win32process
    import psutil
    # 1) janela cujo título tem o nome de um arquivo .pdf
    for h, t in janelas():
        if ".pdf" in t.lower():
            nome = t[: t.lower().index(".pdf") + 4].split(" - ")[-1].strip().lstrip("*")
            for pasta in PASTAS_PDF:
                if pasta.exists():
                    for p in pasta.rglob(nome):
                        return str(p)
    # 2) navegador na frente: pega o endereço da aba
    for h, t in janelas():  # EnumWindows vai da janela da frente para trás
        try:
            _, pid = win32process.GetWindowThreadProcessId(h)
            proc = psutil.Process(pid).name().lower()
        except Exception:
            continue
        if not any(n.split()[-1] in proc for n in NAVEGADORES) or win32gui.IsIconic(h):
            continue
        url = endereco_do_navegador(h)
        if ".pdf" in url.lower() or url.lower().startswith("file:"):
            if url.lower().startswith("file:"):
                return urllib.parse.unquote(url[8:] if url.startswith("file:///") else url[5:]).replace("/", "\\")
            return url
        return None  # só confere o navegador da frente
    return None


def baixar(url):
    import urllib.request
    destino = AREA / "pdf_baixado.pdf"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as r, open(destino, "wb") as f:
        f.write(r.read())
    return destino


def extrair_pdf(origem):
    import pymupdf as fitz
    caminho = baixar(origem) if origem.lower().startswith("http") else Path(origem)
    doc = fitz.open(str(caminho))
    partes = []
    for i, pag in enumerate(doc, 1):
        partes.append(f"=== página {i} ===\n{pag.get_text().strip()}")
    texto = "\n\n".join(partes)
    PDF_TXT.write_text(f"FONTE: {origem}\n\n{texto}", encoding="utf-8")
    vazias = sum(1 for p in doc if not p.get_text().strip())
    print(f"ok: {origem}\n{doc.page_count} páginas, {len(texto)} caracteres -> {PDF_TXT}")
    if vazias == doc.page_count:
        print("AVISO: o PDF não tem texto (é imagem escaneada). Leia o arquivo original com Read para ver as páginas.")
    elif vazias:
        print(f"AVISO: {vazias} páginas sem texto (imagens).")
    print("Para achar trechos: acoes.py pdfbusca bolsa valor prazo ... | Para ler tudo: Read em " + str(PDF_TXT))


def ponto(a):
    """Converte X Y [N] do print para coordenadas reais da área de trabalho."""
    x, y = float(a[0]), float(a[1])
    n = int(a[2]) if len(a) > 2 else 1
    l, t, w, h = monitores()[n - 1]
    esc = json.loads(ESCALAS.read_text()) if ESCALAS.exists() else {}
    f = esc.get(str(n), 1.0)
    return int(l + x * f), int(t + y * f)


def main(a):
    cmd = a[0] if a else ""
    if cmd == "monitores":
        for i, (l, t, w, h) in enumerate(monitores(), 1):
            print(f"{i}: {w}x{h} em ({l},{t}){' - principal' if i == 1 else ''}")
    elif cmd == "tela":
        from PIL import ImageGrab
        n = int(a[1]) if len(a) > 1 else 1
        l, t, w, h = monitores()[n - 1]
        img = ImageGrab.grab(bbox=(l, t, l + w, t + h), all_screens=True)
        f = 1.0
        if img.width > LARGURA_MAX:
            f = img.width / LARGURA_MAX
            img = img.resize((LARGURA_MAX, round(img.height / f)))
        esc = json.loads(ESCALAS.read_text()) if ESCALAS.exists() else {}
        esc[str(n)] = f
        ESCALAS.write_text(json.dumps(esc))
        for velho in AREA.glob(f"tela{n}_*.png"):
            velho.unlink(missing_ok=True)
        p = AREA / f"tela{n}_{int(time.time())}.png"
        img.save(p)
        print(f"{p} ({img.width}x{img.height}, monitor {n}). "
              f"Para clicar, use as coordenadas desta imagem: clicar X Y {n}")
    elif cmd in ("clicar", "duplo", "direito"):
        x, y = ponto(a[1:])
        {"clicar": pyautogui.click, "duplo": pyautogui.doubleClick,
         "direito": pyautogui.rightClick}[cmd](x, y)
        print(f"ok: {cmd} em {x},{y}")
    elif cmd == "digitar":
        colar(" ".join(a[1:]))
        print("ok: digitado")
    elif cmd == "teclas":
        pyautogui.hotkey(*a[1].lower().split("+"))
        print(f"ok: {a[1]}")
    elif cmd == "rolar":
        pyautogui.scroll(int(a[1]) * 120)
        print("ok: rolado")
    elif cmd == "janelas":
        import win32gui
        mons = monitores()
        for h, t in janelas():
            try:
                l, tp, r, b = win32gui.GetWindowRect(h)
                cx = (l + r) // 2
                n = next((i for i, m in enumerate(mons, 1) if m[0] <= cx < m[0] + m[2]), "?")
                print(f"{t}  [monitor {n}]")
            except Exception:
                print(t)
    elif cmd == "mover":
        import win32con
        import win32gui
        n = int(a[1])
        trecho = " ".join(a[2:]).lower()
        h = win32gui.GetForegroundWindow()
        if trecho:
            h = next((hh for hh, t in janelas() if trecho in t.lower()), None)
            if not h:
                print("nenhuma janela com esse título")
                return
        l, t, w, hh = monitores()[n - 1]
        win32gui.ShowWindow(h, win32con.SW_RESTORE)
        win32gui.SetWindowPos(h, 0, l + 40, t + 40, w - 80, hh - 80, win32con.SWP_NOZORDER)
        win32gui.ShowWindow(h, win32con.SW_MAXIMIZE)
        print(f"ok: '{win32gui.GetWindowText(h)}' no monitor {n}")
    elif cmd == "focar":
        import win32con
        import win32gui
        trecho = " ".join(a[1:]).lower()
        for h, t in janelas():
            if trecho in t.lower():
                win32gui.ShowWindow(h, win32con.SW_RESTORE)
                pyautogui.press("alt")  # libera o SetForegroundWindow
                win32gui.SetForegroundWindow(h)
                print(f"ok: focada '{t}'")
                return
        print("nenhuma janela com esse título")
    elif cmd == "pdf":
        origem = " ".join(a[1:]).strip().strip('"')
        if not origem:
            origem = achar_pdf_aberto()
            if not origem:
                print("Não achei um PDF aberto. PDFs mais recentes no PC:")
                for p in pdfs_recentes():
                    print(f"  {time.strftime('%d/%m %H:%M', time.localtime(p.stat().st_mtime))}  {p}")
                print("Escolha um e rode: acoes.py pdf \"CAMINHO\"")
                return
        extrair_pdf(origem)
    elif cmd == "pdfbusca":
        if not PDF_TXT.exists():
            print("Nenhum PDF extraído ainda: rode acoes.py pdf primeiro.")
            return
        termos = [sem_acento(x) for x in a[1:]]
        linhas = PDF_TXT.read_text(encoding="utf-8").splitlines()
        pagina, achados = "?", 0
        for i, linha in enumerate(linhas):
            if linha.startswith("=== página "):
                pagina = linha[11:].split()[0]
                continue
            if any(x in sem_acento(linha) for x in termos):
                trecho = " ".join(l.strip() for l in linhas[max(0, i - 1): i + 3] if not l.startswith("==="))
                print(f"[p. {pagina}] {trecho}")
                achados += 1
                if achados >= 40:
                    print("(mais resultados omitidos: refine os termos)")
                    break
        if not achados:
            print("nada encontrado com esses termos")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
