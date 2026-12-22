"""Baixa o Raio-X FipeZAP mais recente, acha a página do percentual médio de desconto
em transações (acumulado em 12 meses), grava a imagem da página e o percentual de
todas as transações (com e sem desconto) para a Ficha do Laudo."""
import datetime
import json
import os
import re
import sys

import fitz
import requests

BASE = "https://downloads.fipe.org.br/indices/fipezap/raiox/raio-x-fipezap-{}t{}.pdf"
AQUI = os.path.dirname(os.path.abspath(__file__))
H = {"User-Agent": "Mozilla/5.0"}

hoje = datetime.date.today()
ano, tri = hoje.year, (hoje.month - 1) // 3 + 1
pdf = url = None
for _ in range(12):
    url = BASE.format(ano, tri)
    r = requests.get(url, headers=H, timeout=120, allow_redirects=False)
    if r.status_code == 200 and r.content[:4] == b"%PDF":
        pdf = r.content
        break
    tri -= 1
    if tri == 0:
        tri, ano = 4, ano - 1
if not pdf:
    sys.exit("Nenhum relatório Raio-X FipeZAP encontrado.")

doc = fitz.open(stream=pdf, filetype="pdf")
pagina = None
for p in doc:
    if re.search(r"PERCENTUAL M[ÉE]DIO DE DESCONTO EM TRANSA", p.get_text(), re.I):
        pagina = p
        break
if pagina is None:
    sys.exit("Página do percentual médio de desconto não encontrada.")

texto = " ".join(pagina.get_text().split())
# o texto muda de um relatório para outro ("atingiram 9%", "atingiram cerca de 9%"...):
# pega o mês do "encerrado em" e o primeiro percentual antes de "considerando todas as transações"
m = re.search(r"encerrado em ([a-zç]+ de \d{4})(.{0,220}?)considerando todas as transa", texto, re.I)
pct = None
if m:
    nums = re.findall(r"(\d+(?:,\d+)?)\s*%", m.group(2))
    if nums:
        pct = float(nums[-1].replace(",", "."))
if pct is None:
    sys.exit("Percentual de todas as transações não encontrado no texto da página.")
periodo = m.group(1).lower()
# confere com o rótulo do gráfico (linha "todas as transações", último mês), quando houver
g = re.search(r"TODAS AS TRANSA[ÇC][ÕO]ES \(COM E SEM DESCONTO\)(.*)", texto, re.I)
if g:
    mes = {"janeiro": "jan", "fevereiro": "fev", "março": "mar", "abril": "abr", "maio": "mai", "junho": "jun", "julho": "jul",
           "agosto": "ago", "setembro": "set", "outubro": "out", "novembro": "nov", "dezembro": "dez"}
    pm = re.match(r"([a-zç]+) de (\d{4})", periodo)
    rot = (mes.get(pm.group(1), "") + "/" + pm.group(2)[2:]) if pm else ""
    r2 = re.search(re.escape(rot) + r"\s+(\d+(?:,\d+)?)%", g.group(1)) if rot else None
    if r2 and abs(float(r2.group(1).replace(",", ".")) - pct) > 0.05:
        sys.exit(f"Texto ({pct}%) e gráfico ({r2.group(1)}%) não batem; conferir o relatório.")

# página inteira, sem a faixa roxa do rodapé
r = pagina.rect
pix = pagina.get_pixmap(dpi=200, clip=fitz.Rect(0, 0, r.width, r.height * 0.915))
pix.save(os.path.join(AQUI, "desconto.png"))

dados = {
    "ref": f"{ano}t{tri}",
    "trimestre": f"{tri}º trimestre de {ano}",
    "periodo": periodo,
    "pct": pct,
    "pagina": pagina.number + 1,
    "url": url,
    "verificado": hoje.isoformat(),
}
caminho = os.path.join(AQUI, "dados.json")
antigo = {}
if os.path.exists(caminho):
    with open(caminho, encoding="utf-8") as f:
        antigo = json.load(f)
# só regrava quando muda o relatório ou o percentual, para não gerar commit todo dia
if {k: v for k, v in antigo.items() if k != "verificado"} != {k: v for k, v in dados.items() if k != "verificado"}:
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
print(json.dumps(dados, ensure_ascii=False))
