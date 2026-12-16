"""Verifica se os links do repositório continuam funcionando.

Lê todos os arquivos .md e .csv e testa:
  1. links internos (para outros arquivos do repositório);
  2. URLs http(s) e ftp externas.

Cada link recebe uma de três classificações:
  ✅ OK        — respondeu normalmente.
  ⚠️ AVISO     — o site recusou o robô ou não respondeu (403, 429, 999,
                 erro de rede, tempo esgotado). Comum em sites do governo e
                 no LinkedIn, que bloqueiam acessos automáticos de fora do
                 Brasil. Confira no navegador; não falha a verificação.
  ❌ QUEBRADO  — o arquivo interno não existe, a página não existe mais
                 (404, 410) ou a pasta do FTP sumiu. Falha a verificação.

Sai com código 1 só se houver link QUEBRADO (usado no GitHub Actions).
No GitHub Actions também escreve um resumo na página da execução.

Uso:
    python scripts/verificar_links.py
"""
from __future__ import annotations

import ftplib
import os
import re
import socket
import sys
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

RAIZ = Path(__file__).resolve().parents[1]
# URLs terminam antes de espaço, parênteses, colchetes, aspas, crase, barra vertical, vírgula ou >
PADRAO_URL = re.compile(r"(?:https?|ftp)://[^\s)\]\"'`|,<>]+")
# Links internos em Markdown: [texto](caminho) que não começam com protocolo nem #
PADRAO_INTERNO = re.compile(r"\]\((?!https?://|ftp://|mailto:|#)([^)\s]+)\)")
IGNORAR = ("localhost", "example.com", "SEU-USUARIO", "linkedin.com")
CABECALHO = {"User-Agent": "Mozilla/5.0 (verificador de links Guia-de-dados-publicos-SUS)"}
CODIGOS_QUEBRADO = {404, 410}

OK, AVISO, QUEBRADO = "✅ OK", "⚠️ AVISO", "❌ QUEBRADO"


def arquivos() -> list[Path]:
    lista = list(RAIZ.rglob("*.md")) + list(RAIZ.rglob("*.csv"))
    return [a for a in lista if ".git" not in a.parts]


def coletar_urls() -> dict[str, set[str]]:
    urls: dict[str, set[str]] = {}
    for arq in arquivos():
        for u in PADRAO_URL.findall(arq.read_text(encoding="utf-8")):
            u = u.rstrip(".;:")
            if not any(i in u for i in IGNORAR):
                urls.setdefault(u, set()).add(str(arq.relative_to(RAIZ)))
    return urls


def verificar_internos() -> list[tuple[str, str, str]]:
    resultados = []
    for arq in arquivos():
        if arq.suffix != ".md":
            continue
        for alvo in PADRAO_INTERNO.findall(arq.read_text(encoding="utf-8")):
            caminho = unquote(alvo.split("#")[0])
            if not caminho:
                continue
            existe = (arq.parent / caminho).exists()
            origem = str(arq.relative_to(RAIZ))
            resultados.append((OK if existe else QUEBRADO,
                               "ok" if existe else "não existe", f"{origem} → {alvo}"))
    return resultados


def testar_http(url: str) -> tuple[str, str]:
    for metodo in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, method=metodo, headers=CABECALHO)
            with urllib.request.urlopen(req, timeout=30) as r:
                return OK, str(r.status)
        except urllib.error.HTTPError as e:
            if metodo == "GET":
                return (QUEBRADO if e.code in CODIGOS_QUEBRADO else
                        OK if e.code < 400 else AVISO), str(e.code)
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError) as e:
            if metodo == "GET":
                return AVISO, type(e).__name__
    return AVISO, "?"


def testar_ftp(url: str) -> tuple[str, str]:
    p = urlparse(url)
    try:
        with ftplib.FTP(p.hostname, timeout=30) as ftp:
            ftp.login()
            ftp.cwd(p.path or "/")
        return OK, "ok"
    except ftplib.error_perm as e:  # 550: pasta não existe
        return QUEBRADO, str(e)[:3]
    except Exception as e:  # noqa: BLE001 — servidor fora do ar, rede etc.
        return AVISO, type(e).__name__


def escrever_resumo(linhas: list[tuple[str, str, str]]) -> None:
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if not destino:
        return
    problemas = [l for l in linhas if l[0] != OK]
    with open(destino, "a", encoding="utf-8") as f:
        f.write("## Verificação de links\n\n")
        cont = {s: sum(1 for l in linhas if l[0] == s) for s in (OK, AVISO, QUEBRADO)}
        f.write(" · ".join(f"{s}: {n}" for s, n in cont.items()) + "\n\n")
        if problemas:
            f.write("| Situação | Resposta | Link |\n|---|---|---|\n")
            for s, info, alvo in problemas:
                f.write(f"| {s} | {info} | {alvo} |\n")
            f.write("\n⚠️ AVISO = o site recusou o robô ou não respondeu: confira no navegador. "
                    "❌ QUEBRADO = precisa de correção.\n")


def main() -> None:
    linhas: list[tuple[str, str, str]] = []

    print("== Links internos")
    for s, info, alvo in verificar_internos():
        if s != OK:
            print(f"{s:12} {info:>12}  {alvo}")
        linhas.append((s, info, alvo))

    print("\n== Links externos")
    for u, origens in sorted(coletar_urls().items()):
        s, info = testar_ftp(u) if u.startswith("ftp") else testar_http(u)
        print(f"{s:12} {info:>12}  {u}")
        linhas.append((s, info, u))
        if s != OK and os.environ.get("GITHUB_ACTIONS"):
            nivel = "error" if s == QUEBRADO else "warning"
            print(f"::{nivel} file={sorted(origens)[0]}::{s} ({info}) {u}")

    n_ok = sum(1 for l in linhas if l[0] == OK)
    n_aviso = sum(1 for l in linhas if l[0] == AVISO)
    n_quebrado = sum(1 for l in linhas if l[0] == QUEBRADO)
    print(f"\n{n_ok} OK · {n_aviso} aviso(s) · {n_quebrado} quebrado(s)")
    escrever_resumo(linhas)
    sys.exit(1 if n_quebrado else 0)


if __name__ == "__main__":
    main()
