import html
import json
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import streamlit as st

# ---------------------------------------------------------------
# Configurações do Faro
# ---------------------------------------------------------------
ARQUIVO = Path(__file__).parent / "dados" / "pistas.json"
FUSO = ZoneInfo("America/Sao_Paulo")
MAX_NA_TELA = 40
HORAS_PARA_AVISAR = 48

EXPLICACAO = {
    "Emergência": "Em emergência, a cidade pode comprar com mais rapidez e até sem licitação.",
    "Verba liberada": "A prefeitura colocou mais dinheiro no orçamento. Pode virar compra.",
    "Convênio ou emenda": "Há dinheiro de convênio ou emenda para este objeto. Pode virar compra.",
    "Compra em planejamento": "O órgão está estudando esta compra. O edital pode vir depois.",
}
COR = {
    "Emergência": "vermelho",
    "Verba liberada": "verde",
    "Convênio ou emenda": "azul",
    "Compra em planejamento": "laranja",
}

# ---------------------------------------------------------------
# Filtro de qualidade: só passa o que parece sinal de compra
# ---------------------------------------------------------------
DECLARA = re.compile(
    r"\b(declara|decreta|declarada|decretada|prorroga|fica declarad[ao]|fica decretad[ao])\b"
    r".{0,60}(situacao de emergencia|estado de calamidade)"
)
ABRE = re.compile(
    r"\b(abre|abertura de|aberto|abrir|abertos)\b.{0,140}credito[s]? (adicional |adicionais )?(suplementar|especial)"
)
VALOR = re.compile(r"R\$\s*(\d{1,3}(?:\.\d{3})*,\d{2})")
OBJETO = re.compile(r"\bobjeto\b(?: d[oa] \w+)?\s*(?::|e a|e o|a)\s", re.IGNORECASE)
NAO_E_COMPRA = [
    "termo de fomento", "termo de colaboracao", "13.019", "organizacao da sociedade civil",
    "termo aditivo", "comissao de monitoramento", "soma do programa", "soma programa",
    "rescisao", "prestacao de contas", "ordem cronologica", "aditamento",
    "contratada:", "extrato de contrato", "extrato do contrato", "vencedora", "homologa",
]
COMECO_DE_COMPRA = re.compile(
    r"^\W*(a |o )?(futura |eventual )*(aquisicao|contratacao|compra|execucao|construcao|reforma|"
    r"pavimentacao|recapeamento|implantacao|ampliacao|restauracao|fornecimento|locacao)\b"
)
VALOR_MINIMO = 10_000

CSS = """
<style>
.block-container, [data-testid="stMainBlockContainer"] {
  padding-top: 4rem !important; max-width: 720px !important;
}
footer { visibility: hidden; }
.fr-topo { background: #0F2A1D; border-radius: 20px; padding: 18px; margin-bottom: 12px; }
.fr-nome { color: #FFFFFF; font-size: 28px; font-weight: 800; line-height: 1.1; }
.fr-frase { color: #CFE3D6; font-size: 14px; margin-top: 6px; line-height: 1.4; }
.fr-status { font-size: 13px; margin: 0 2px 8px; opacity: 0.8; }
.fr-card {
  background: #FFFFFF; color: #14211A; border: 1px solid #DDE6E0;
  border-radius: 16px; padding: 14px; margin: 12px 0;
}
.fr-linha { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 10px; }
.fr-selo { font-size: 12px; font-weight: 700; padding: 4px 10px; border-radius: 999px; }
.fr-vermelho { background: #FDECEA; color: #B42318; }
.fr-verde { background: #DCF5E4; color: #14532D; }
.fr-azul { background: #E0E9FA; color: #1E3A8A; }
.fr-laranja { background: #FFEDD5; color: #9A3412; }
.fr-cinza { background: #EEF2EF; color: #3B4A41; }
.fr-titulo { font-size: 17px; font-weight: 700; line-height: 1.35; }
.fr-explica { font-size: 14px; color: #4A5A50; margin: 6px 0 10px; line-height: 1.4; }
.fr-card details { font-size: 13.5px; line-height: 1.5; margin-bottom: 12px; }
.fr-card summary { cursor: pointer; font-weight: 600; padding: 6px 0; }
.fr-botao {
  display: block; text-align: center; text-decoration: none !important;
  background: #14532D; color: #FFFFFF !important;
  font-size: 15px; font-weight: 700; padding: 12px; border-radius: 12px;
}
</style>
"""


def simplificar(texto):
    texto = unicodedata.normalize("NFD", texto or "")
    return "".join(c for c in texto if unicodedata.category(c) != "Mn").lower()


def achar_valor(texto):
    achado = VALOR.search(texto)
    if not achado:
        return None
    return float(achado.group(1).replace(".", "").replace(",", "."))


def analisar(pista):
    """Devolve a pista com valor e título, ou None se não parecer sinal de compra."""
    trecho = pista.get("trecho") or ""
    simples = simplificar(trecho)
    tipo = pista.get("tipo")
    cidade = pista.get("cidade") or "Cidade não informada"
    valor = None

    if tipo == "Emergência":
        if not DECLARA.search(simples):
            return None
        titulo = cidade + " declarou emergência"
    elif tipo == "Verba liberada":
        achado = ABRE.search(simples)
        if not achado:
            return None
        # O texto simplificado pode mudar de tamanho, então o início é aproximado
        valor = achar_valor(trecho[max(0, achado.start() - 5):])
        if valor is None or valor < VALOR_MINIMO:
            return None
        titulo = cidade + " reforçou o orçamento em " + formatar_valor(valor)
    elif tipo == "Convênio ou emenda":
        objeto = OBJETO.search(trecho)
        if not objeto or any(p in simples for p in NAO_E_COMPRA):
            return None
        descricao = trecho[objeto.end():]
        if not COMECO_DE_COMPRA.match(simplificar(descricao)):
            return None
        titulo = cidade + ": " + cortar(descricao, 130)
    else:
        titulo = cidade + " está planejando uma compra"

    nova = dict(pista)
    nova["valor"] = valor
    nova["titulo"] = titulo
    return nova


def cortar(texto, limite):
    texto = texto.strip()
    if len(texto) <= limite:
        return texto
    return texto[:limite].rsplit(" ", 1)[0] + "…"


def formatar_valor(valor):
    if valor >= 1_000_000:
        numero = f"{valor / 1_000_000:.1f}".replace(".", ",").replace(",0", "")
        return "R$ " + numero + (" milhão" if valor < 1_950_000 else " milhões")
    if valor >= 1_000:
        return "R$ " + f"{valor / 1_000:.0f}" + " mil"
    return "R$ " + f"{valor:.2f}".replace(".", ",")


@st.cache_data(ttl=600, show_spinner=False)
def carregar():
    dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    boas = {}
    for pista in dados["pistas"]:
        analisada = analisar(pista)
        if analisada:
            boas.setdefault((analisada["uf"], analisada["titulo"]), analisada)
    lista = sorted(boas.values(), key=lambda p: (p["data"], p["valor"] or 0), reverse=True)
    return dados.get("atualizado_em", ""), lista


def esc(texto):
    return html.escape(str(texto), quote=True)


def montar_cartao(pista):
    data = "/".join(reversed(pista["data"].split("-")))
    partes = [
        '<div class="fr-card"><div class="fr-linha">',
        '<span class="fr-selo fr-' + COR.get(pista["tipo"], "cinza") + '">' + esc(pista["tipo"]) + "</span>",
        '<span class="fr-selo fr-cinza">' + esc(pista["cidade"] + "/" + pista["uf"]) + "</span>",
        '<span class="fr-selo fr-cinza">' + esc(data) + "</span></div>",
        '<div class="fr-titulo">' + esc(pista["titulo"]) + "</div>",
        '<div class="fr-explica">' + esc(EXPLICACAO.get(pista["tipo"], "")) + "</div>",
        "<details><summary>Ler o trecho do diário</summary>" + esc(pista["trecho"]) + "</details>",
    ]
    if pista["link"].startswith("https://"):
        partes.append(
            '<a class="fr-botao" href="' + esc(pista["link"])
            + '" target="_blank" rel="noopener noreferrer">Abrir o diário oficial</a>'
        )
    partes.append("</div>")
    # O cifrão é trocado para o Streamlit não confundir com fórmula
    return "".join(partes).replace("$", "&#36;")


def main():
    st.set_page_config(page_title="Faro", page_icon="🐾")
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="fr-topo"><div class="fr-nome">🐾 Faro</div>'
        '<div class="fr-frase">Sinais de compra das prefeituras, antes do edital.</div></div>',
        unsafe_allow_html=True,
    )

    try:
        atualizado, pistas = carregar()
    except (OSError, ValueError, KeyError):
        st.error("Ainda não há dados. Rode o robô no GitHub: Actions, Coletar pistas, Run workflow.")
        return

    try:
        momento = datetime.fromisoformat(atualizado)
        horas = (datetime.now(FUSO).replace(tzinfo=None) - momento).total_seconds() / 3600
        if horas > HORAS_PARA_AVISAR:
            st.warning("Os dados têm mais de 2 dias. O robô pode ter falhado.")
        texto = "Atualizado em " + momento.strftime("%d/%m às %H:%M")
    except ValueError:
        texto = "Data da atualização desconhecida"
    st.markdown(
        '<div class="fr-status">' + texto + " · " + str(len(pistas)) + " sinais</div>",
        unsafe_allow_html=True,
    )

    setores = sorted({s for p in pistas for s in p["setores"]})
    estados = sorted({p["uf"] for p in pistas if p["uf"]})
    setor = st.selectbox("O que você vende?", ["Todos os setores"] + setores)
    uf = st.selectbox("Em qual estado?", ["Todos os estados"] + estados)

    achadas = [
        p for p in pistas
        if (setor == "Todos os setores" or setor in p["setores"])
        and (uf == "Todos os estados" or p["uf"] == uf)
    ]
    if not achadas:
        st.info("Nenhum sinal com esses filtros. Tente outro setor ou todos os estados.")
        return

    st.markdown("**" + str(len(achadas)) + " sinais**, do mais recente ao mais antigo")
    for pista in achadas[:MAX_NA_TELA]:
        st.markdown(montar_cartao(pista), unsafe_allow_html=True)
    if len(achadas) > MAX_NA_TELA:
        st.caption("Mostrando os " + str(MAX_NA_TELA) + " primeiros. Escolha um setor ou estado para refinar.")
    st.caption(
        "Sinal não é garantia de compra. Confira sempre o diário oficial. "
        "Fonte: Querido Diário, que não cobre todas as cidades."
    )


if __name__ == "__main__":
    main()
