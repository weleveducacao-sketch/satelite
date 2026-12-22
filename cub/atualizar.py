"""Baixa a tabela do CUB/m² de cada Sinduscon no site da CBIC (cub.org.br), sem desoneração da
mão de obra, e publica, por estado e mês, a imagem da tabela e o valor de cada projeto-padrão
para a Ficha do Laudo (cub/<UF>/<AAAA-MM>.json e .png).

Variáveis de ambiente:
  CUB_MESES   quantos meses para trás buscar (padrão 3)
  CUB_UF      estados separados por vírgula (padrão: todos os que a CBIC publica)
  CUB_FORCAR  "1" para baixar de novo o que já existe
"""
import datetime
import json
import os
import re
import sys
import time

import fitz
import requests

AQUI = os.path.dirname(os.path.abspath(__file__))
BASE = "http://www.cub.org.br/cub-m2-estadual/{}/"
H = {"User-Agent": "Mozilla/5.0"}
UFS = ["AC", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MG", "PR", "PB", "PA", "PE", "PI",
       "RN", "RJ", "RO", "RR", "SC", "SE"]
MESES = ["janeiro", "fevereiro", "março", "abril", "maio", "junho", "julho", "agosto",
         "setembro", "outubro", "novembro", "dezembro"]
NUM = re.compile(r"^\d{1,2}\.\d{3},\d{2}$")
# rótulo na tabela -> código usado na ficha (o sufixo -B/-N/-A vem da coluna do padrão)
ROT = {"R-1": "R1", "PP-4": "PP-4", "R-8": "R8", "R-16": "R16", "PIS": "PIS",
       "CAL-8": "CAL-8", "CSL-8": "CSL-8", "CSL-16": "CSL-16", "RP1Q": "RP1Q", "GI": "GI"}
DPI = 120


def meses(n):
    hoje = datetime.date.today()
    a, m = hoje.year, hoje.month
    for _ in range(n):
        yield a, m
        m -= 1
        if m == 0:
            a, m = a - 1, 12


def sinduscons(s, uf):
    r = s.get(BASE.format(uf), timeout=60)
    r.raise_for_status()
    tok = re.search(r"csrfmiddlewaretoken'\s+value='([^']+)", r.text) or re.search(
        r'csrfmiddlewaretoken"\s+value="([^"]+)', r.text)
    sel = re.search(r'<select id="sinduscon"[^>]*>(.*?)</select>', r.text, re.S)
    ops = re.findall(r'<option value="(\d+)">([^<]+)</option>', sel.group(1)) if sel else []
    return (tok.group(1) if tok else None), ops


def baixar(s, uf, tok, sid, ano, mes):
    dados = {"csrfmiddlewaretoken": tok, "uf": uf, "sinduscon": sid, "relatorio": "tabela-cub-m2",
             "ano": ano, "mes": mes, "ano_i": ano, "ano_f": ano, "desoneracao": "sem-desoneracao",
             "variacao": "sem-variacao", "cimento": "1", "projeto": "1"}
    r = s.post(BASE.format(uf), data=dados, headers={"Referer": BASE.format(uf)}, timeout=120)
    if r.status_code != 200 or r.content[:4] != b"%PDF":
        return None
    return r.content


def ler(pdf):
    """Lê os valores por projeto-padrão e a caixa (em pixels da imagem) de cada um."""
    doc = fitz.open(stream=pdf, filetype="pdf")
    p = doc[0]
    ws = p.get_text("words")  # x0, y0, x1, y1, texto, bloco, linha, n
    texto = " ".join(p.get_text().split())
    ref = re.search(r"CUB 2006\)\s*-\s*([A-Za-zçÇ]+)/(\d{4})", texto) or re.search(
        r"m[êe]s de\s+([A-Za-zçÇ]+)/(\d{4})", texto)  # alguns Sinduscons (SC) não põem o mês no título
    # seções e cabeçalhos de coluna
    def acha(pal):
        return [w for w in ws if w[4].upper() == pal]
    y_com = min([w[1] for w in acha("COMERCIAIS")] or [1e9])
    y_gal = min([w[1] for w in acha("GALPÃO")] or [1e9])
    cabec = []  # (x0, y, padrão)
    for w in ws:
        if w[4].upper() in ("BAIXO", "NORMAL", "ALTO"):
            antes = [v for v in ws if abs(v[1] - w[1]) < 2 and v[4].upper() == "PADRÃO" and 0 < w[0] - v[2] < 15]
            if antes:
                cabec.append((antes[0][0], w[1], w[4].upper()[0]))
    valores, caixas = {}, {}
    k = DPI / 72
    for w in ws:
        rot = w[4]
        if rot not in ROT:
            continue
        nums = [v for v in ws if abs(v[1] - w[1]) < 2 and NUM.match(v[4]) and 0 < v[0] - w[2] < 160]
        if not nums:
            continue
        n = min(nums, key=lambda v: v[0])
        val = float(n[4].replace(".", "").replace(",", "."))
        if rot in ("RP1Q", "GI"):
            cod = ROT[rot]
        else:
            if w[1] > y_gal:
                continue
            sec = [c for c in cabec if c[1] < w[1] and ((c[1] > y_com) == (w[1] > y_com))]
            col = [c for c in sec if c[0] <= w[0] + 2]
            if not col:
                continue
            pad = max(col, key=lambda c: c[0])[2]
            cod = ROT[rot] + "-" + pad
            if rot == "PIS":
                cod = "PIS"
        valores[cod] = val
        caixas[cod] = [round((w[0] - 6) * k), round((w[1] - 3) * k), round((n[2] + 6) * k), round((n[3] + 3) * k)]
    # imagem: do topo até um pouco abaixo da última tabela (galpão), com o rodapé de emissão colado embaixo
    fim = max([w[3] for w in ws if w[4] in ("GI", "RP1Q")] or [p.rect.height * 0.7]) + 14
    corpo = p.get_pixmap(dpi=DPI, clip=fitz.Rect(0, 0, p.rect.width, fim))
    rod_y = [w for w in ws if w[4].lower().startswith("emiss")]
    png = corpo.tobytes("png")
    emissao = None
    if rod_y:
        y = rod_y[0][1]
        m = re.search(r"Data de emiss[ãa]o:\s*([\d/]+\s*[\d:]*)", texto)
        emissao = m.group(1).strip() if m else None
        rod = p.get_pixmap(dpi=DPI, clip=fitz.Rect(0, y - 6, p.rect.width, y + 14))
        # junta corpo + rodapé numa só imagem
        tot = fitz.Pixmap(corpo.colorspace, fitz.IRect(0, 0, corpo.width, corpo.height + rod.height), corpo.alpha)
        tot.set_rect(tot.irect, (255, 255, 255))
        corpo.set_origin(0, 0)
        tot.copy(corpo, corpo.irect)
        rod.set_origin(0, corpo.height)
        tot.copy(rod, rod.irect)
        png = tot.tobytes("png")
    return valores, caixas, png, (ref.group(1), ref.group(2)) if ref else None, emissao


def main():
    n = int(os.environ.get("CUB_MESES", "3"))
    forcar = os.environ.get("CUB_FORCAR") == "1"
    ufs = [u.strip().upper() for u in os.environ.get("CUB_UF", "").split(",") if u.strip()] or UFS
    s = requests.Session()
    s.headers.update(H)
    indice_p = os.path.join(AQUI, "indice.json")
    indice = json.load(open(indice_p, encoding="utf-8")) if os.path.exists(indice_p) else {}
    novos = 0
    for uf in ufs:
        try:
            tok, ops = sinduscons(s, uf)
        except Exception as e:
            print(uf, "página indisponível:", e)
            continue
        if not tok or not ops:
            print(uf, "sem Sinduscon na CBIC")
            continue
        # o Sinduscon estadual ("Sinduscon-UF"); se houver só um, ele; se só houver regionais (MG), pula
        est = [o for o in ops if re.sub(r"\s", "", o[1]).upper() == "SINDUSCON-" + uf]
        if est:
            sid, nome = est[0]
        elif len(ops) == 1:
            sid, nome = ops[0]
        else:
            print(uf, "só Sinduscons regionais na CBIC:", [o[1] for o in ops])
            continue
        os.makedirs(os.path.join(AQUI, uf), exist_ok=True)
        for i, (ano, mes) in enumerate(meses(n)):
            ref = "%04d-%02d" % (ano, mes)
            dest = os.path.join(AQUI, uf, ref)
            # o mês corrente e o anterior são conferidos de novo (podem sair ou ser corrigidos)
            if os.path.exists(dest + ".json") and not forcar and i > 1:
                continue
            try:
                pdf = baixar(s, uf, tok, sid, ano, mes)
            except Exception as e:
                print(uf, ref, "erro:", e)
                continue
            if not pdf:
                print(uf, ref, "sem PDF")
                continue
            try:
                valores, caixas, png, rmes, emissao = ler(pdf)
            except Exception as e:
                print(uf, ref, "PDF ilegível:", e)
                continue
            if len(valores) < 10 or not rmes or rmes[1] != str(ano) or rmes[0].lower() != MESES[mes - 1]:
                print(uf, ref, "tabela incompleta ou de outro mês:", len(valores), rmes)
                continue
            info = {"uf": uf, "sinduscon": nome.strip(), "ref": ref, "mes": "%s/%d" % (MESES[mes - 1].capitalize(), ano),
                    "desoneracao": "sem desoneração da mão de obra", "valores": valores, "caixas": caixas,
                    "emissao": emissao, "fonte": "CBIC – www.cub.org.br (tabela do %s)" % nome.strip(),
                    "verificado": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
            velho = None
            if os.path.exists(dest + ".json"):
                velho = json.load(open(dest + ".json", encoding="utf-8"))
            if velho and velho.get("valores") == valores and os.path.exists(dest + ".png"):
                print(uf, ref, "sem mudança")
                continue
            open(dest + ".png", "wb").write(png)
            json.dump(info, open(dest + ".json", "w", encoding="utf-8"), ensure_ascii=False, indent=1)
            indice.setdefault(uf, [])
            if ref not in indice[uf]:
                indice[uf] = sorted(indice[uf] + [ref], reverse=True)
            novos += 1
            print(uf, ref, "ok", len(valores), "valores")
            time.sleep(0.5)
    json.dump(indice, open(indice_p, "w", encoding="utf-8"), ensure_ascii=False, indent=1, sort_keys=True)
    print("gravados:", novos)


if __name__ == "__main__":
    main()
