import json
import pathlib
import requests

# Configurações de caminhos e endpoint
arquivo_entrada = pathlib.Path("humandata/jokers/jokers.json")
arquivo_saida = pathlib.Path("humandata/jokers/jokers_processados.json")
endpoint = "http://127.0.0.1:8080/v1"

with open(arquivo_entrada, "r", encoding="utf-8") as f:
    dados_originais = json.load(f)

resultados = []
prompt = "descreva o seguinte efeito dentro de uma dessas variáveis:"
for item in dados_originais:
    try:
        response = requests.post(f"{endpoint}/seu-endpoint", json=item, timeout=None)
        response.raise_for_status()

        # Obtém o retorno JSON da API
        dados_saida = response.json()

        # Adiciona o resultado à nossa lista
        resultados.append(dados_saida)

        # 3. Salva incrementalmente no novo JSON a cada iteração (evita perda de dados em caso de erro)
        with open(arquivo_saida, "w", encoding="utf-8") as f_out:
            json.dump(resultados, f_out, indent=4, ensure_ascii=False)

        print(f"Item processado com sucesso!")

    except requests.exceptions.RequestException as e:
        print(f"Erro ao processar o item {item}: {e}")

print("Processamento concluído!")