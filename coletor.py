import json
import re
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

# ---------------------------------------------------------------
# Configurações do robô
# ---------------------------------------------------------------
ENDERECOS = [
    "https://api.queridodiario.ok.org.br/gazettes",
    "https://queridodiario.ok.org.br/api/gazettes",
]
ARQUIVO = Path(__file__).parent / "dados" / "pistas.json"
FUSO = ZoneInfo("America/Sao_Paulo")
DIAS_PARA_BUSCAR = 15
DIAS_PARA_GUARDAR = 60
DIARIOS_POR_PAGINA = 50
MAX_PAGINAS = 4
PAUSA_SEGUNDOS = 2

# Tipo de pista -> o que procurar no texto dos diários
PISTAS = {
    "Emergência": '"situação de emergência" | "estado de calamidade pública"',
    "Verba liberada": '"crédito adicional suplementar" | "crédito adicional especial" | "crédito suplementar"',
    "Compra em planejamento": '"estudo técnico preliminar" | "formalização da demanda" | "plano de contratações anual"',
    "Convênio ou emenda": '"emenda parlamentar" | "contrato de repasse" | "termo de convênio"',
}

# Setor -> palavras que indicam o setor (sem acento, palavra inteira)
SETORES = {
    "Saúde": ["saude", "hospital", "hospitalar", "medicamento", "medicamentos", "ambulancia", "ubs"],
    "Obras": ["obra", "obras", "pavimentacao", "asfalto", "drenagem", "reforma", "construcao", "infraestrutura"],
    "Educação": ["educacao", "escola", "escolas", "escolar", "creche", "fundeb", "ensino"],
    "Tecnologia": ["informatica", "computador", "computadores", "notebook", "notebooks", "software", "tecnologia da informacao"],
    "Alimentação": ["merenda", "alimentacao", "alimentos", "alimenticios", "cesta basica", "cestas basicas"],
    "Veículos e transporte": ["veiculo", "veiculos", "onibus", "caminhao", "combustivel", "transporte"],
    "Limpeza e meio ambiente": ["limpeza", "residuos", "lixo", "coleta seletiva", "saneamento", "meio ambiente"],
    "Assistência social": ["assistencia social", "cras", "creas", "vulnerabilidade"],
}

# Se o trecho já fala disto, a licitação já abriu: deixou de ser pista
JA_ABRIU = ["aviso de licitacao", "pregao eletronico", "pregao presencial", "concorrencia eletronica", "homologacao"]
TIPOS_COM_FILTRO = ["Compra em planejamento", "Convênio ou emenda"]


def simplificar(texto):
    texto = unicodedata.normalize("NFD", texto or "")
    texto = "".join(c for c in texto if unicodedata.category(c) != "Mn").lower()
    return re.sub(r"\s+", " ", texto)


def contem(texto, termos):
    return any(re.search(r"\b" + re.escape(t) + r"\b", texto) for t in termos)


def consultar(parametros):
    """Pergunta à API. Tenta os dois endereços, até 3 vezes."""
    erro = None
    for tentativa in range(3):
        for endereco in ENDERECOS:
            pedido = urllib.request.Request(
                endereco + "?" + urllib.parse.urlencode(parametros),
                headers={"User-Agent": "Mozilla/5.0 (robo-faro)", "Accept": "application/json"},
            )
            try:
                with urllib.request.urlopen(pedido, timeout=60) as resposta:
                    dados = json.loads(resposta.read().decode("utf-8"))
                if "gazettes" in dados:
                    return dados
                erro = "resposta sem a lista de diários"
            except (OSError, ValueError) as problema:
                erro = problema
        time.sleep(PAUSA_SEGUNDOS * (tentativa + 1))
    raise RuntimeError(str(erro))


def coletar(tipo, busca, desde):
    encontradas = []
    for pagina in range(MAX_PAGINAS):
        dados = consultar({
            "querystring": busca,
            "published_since": desde,
            "excerpt_size": 900,
            "number_of_excerpts": 2,
            "size": DIARIOS_POR_PAGINA,
            "offset": pagina * DIARIOS_POR_PAGINA,
            "sort_by": "descending_date",
        })
        diarios = dados["gazettes"]
        for diario in diarios:
            for trecho in diario.get("excerpts") or []:
                trecho = re.sub(r"\s+", " ", trecho).strip()
                simples = simplificar(trecho)
                if not trecho or (tipo in TIPOS_COM_FILTRO and contem(simples, JA_ABRIU)):
                    continue
                encontradas.append({
                    "tipo": tipo,
                    "cidade": diario.get("territory_name") or "",
                    "uf": diario.get("state_code") or "",
                    "data": diario.get("date") or "",
                    "setores": [s for s, termos in SETORES.items() if contem(simples, termos)],
                    "trecho": trecho,
                    "link": diario.get("url") or "",
                })
        time.sleep(PAUSA_SEGUNDOS)
        if len(diarios) < DIARIOS_POR_PAGINA:
            break
    return encontradas


def ler_antigas():
    try:
        return json.loads(ARQUIVO.read_text(encoding="utf-8"))["pistas"]
    except (OSError, ValueError, KeyError):
        return []


def main():
    agora = datetime.now(FUSO)
    desde = (agora - timedelta(days=DIAS_PARA_BUSCAR)).strftime("%Y-%m-%d")
    corte = (agora - timedelta(days=DIAS_PARA_GUARDAR)).strftime("%Y-%m-%d")

    novas = []
    falhas = 0
    for tipo, busca in PISTAS.items():
        try:
            achadas = coletar(tipo, busca, desde)
            print("OK    -", tipo + ":", len(achadas), "pistas")
            novas.extend(achadas)
        except RuntimeError as problema:
            falhas += 1
            print("FALHA -", tipo + ":", problema)

    if not novas:
        print("Nenhuma pista coletada. O arquivo antigo foi mantido.")
        sys.exit(1)

    unicas = {}
    for pista in novas + ler_antigas():
        if pista["data"] >= corte:
            unicas.setdefault((pista["tipo"], pista["link"], pista["trecho"]), pista)
    pistas = sorted(unicas.values(), key=lambda p: p["data"], reverse=True)

    ARQUIVO.parent.mkdir(exist_ok=True)
    ARQUIVO.write_text(
        json.dumps(
            {"atualizado_em": agora.strftime("%Y-%m-%dT%H:%M:%S"), "falhas": falhas, "pistas": pistas},
            ensure_ascii=False, indent=0,
        ),
        encoding="utf-8",
    )
    cidades = {(p["cidade"], p["uf"]) for p in pistas}
    print("TOTAL -", len(pistas), "pistas em", len(cidades), "cidades")


if __name__ == "__main__":
    main()
