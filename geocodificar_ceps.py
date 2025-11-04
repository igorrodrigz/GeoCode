#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import pandas as pd
import time
import re
from geopy.geocoders import Nominatim
from geopy.exc import GeocoderTimedOut, GeocoderServiceError
import logging

# Configuração de logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

class GeocodificadorCEP:
    """Classe para geocodificação de CEPs brasileiros"""
    
    def __init__(self, user_agent="cep_geocoder_v1.0"):
        """
        Inicializa o geocodificador
        
        Args:
            user_agent (str): Identificador do usuário para a API
        """
        self.geolocator = Nominatim(user_agent=user_agent, timeout=10)
        self.cache_coordenadas = {}
        self.tentativas_max = 3
        self.delay_requisicao = 1.5  # Delay entre requisições para respeitar limites da API
        
    def limpar_cep(self, cep):
        """
        Limpa e formata o CEP removendo caracteres não numéricos
        
        Args:
            cep: CEP a ser limpo
            
        Returns:
            str: CEP limpo ou None se inválido
        """
        if pd.isna(cep) or cep == '':
            return None
            
        # Remove todos os caracteres não numéricos
        cep_limpo = re.sub(r'\D', '', str(cep))
        
        # Verifica se tem 8 dígitos
        if len(cep_limpo) == 8:
            return cep_limpo
        
        return None
    
    def obter_coordenadas(self, cep):
        """
        Obtém coordenadas geográficas a partir do CEP
        
        Args:
            cep: CEP para geocodificação
            
        Returns:
            tuple: (latitude, longitude) ou (None, None) se não encontrado
        """
        cep_limpo = self.limpar_cep(cep)
        
        if not cep_limpo:
            return None, None
            
        # Verifica cache
        if cep_limpo in self.cache_coordenadas:
            logger.debug(f"CEP {cep_limpo} encontrado no cache")
            return self.cache_coordenadas[cep_limpo]
        
        # Formata CEP para consulta (formato XXXXX-XXX)
        cep_formatado = f"{cep_limpo[:5]}-{cep_limpo[5:]}"
        
        for tentativa in range(self.tentativas_max):
            try:
                logger.debug(f"Geocodificando CEP {cep_formatado} (tentativa {tentativa + 1})")
                
                # Consulta usando CEP + Brasil
                location = self.geolocator.geocode(
                    f"{cep_formatado}, Brasil",
                    exactly_one=True,
                    country_codes=['br']
                )
                
                if location:
                    coordenadas = (location.latitude, location.longitude)
                    self.cache_coordenadas[cep_limpo] = coordenadas
                    logger.info(f"CEP {cep_formatado} geocodificado: {coordenadas}")
                    
                    # Delay para respeitar limites da API
                    time.sleep(self.delay_requisicao)
                    return coordenadas
                else:
                    logger.warning(f"CEP {cep_formatado} não encontrado")
                    
            except GeocoderTimedOut:
                logger.warning(f"Timeout na geocodificação do CEP {cep_formatado} (tentativa {tentativa + 1})")
                time.sleep(2 ** tentativa)  # Backoff exponencial
                
            except GeocoderServiceError as e:
                logger.error(f"Erro no serviço de geocodificação para CEP {cep_formatado}: {e}")
                time.sleep(5)
                
            except Exception as e:
                logger.error(f"Erro inesperado na geocodificação do CEP {cep_formatado}: {e}")
                break
        
        # Se chegou até aqui, não conseguiu geocodificar
        self.cache_coordenadas[cep_limpo] = (None, None)
        return None, None

def processar_arquivo_csv(arquivo_entrada, arquivo_saida):
    """
    Processa o arquivo CSV adicionando colunas de Latitude e Longitude
    
    Args:
        arquivo_entrada (str): Caminho do arquivo CSV de entrada
        arquivo_saida (str): Caminho do arquivo CSV de saída
    """
    import os
    logger.info(f"Iniciando processamento do arquivo: {arquivo_entrada}")
    try:
        # Carrega o arquivo de entrada
        df = pd.read_csv(arquivo_entrada, encoding='utf-8')
        logger.info(f"Arquivo carregado com {len(df)} registros")

        # Inicializa o geocodificador
        geocodificador = GeocodificadorCEP()

        # Adiciona colunas para as coordenadas se não existirem
        if 'Latitude' not in df.columns:
            df['Latitude'] = None
        if 'Longitude' not in df.columns:
            df['Longitude'] = None

        # Se arquivo de saída já existe, carrega para identificar progresso
        start_index = 0
        total_geocodificados_anteriores = 0
        if os.path.exists(arquivo_saida):
            df_saida = pd.read_csv(arquivo_saida, encoding='utf-8')
            logger.info(f"Arquivo de saída existente encontrado com {len(df_saida)} registros já processados.")
            # Marca os registros já processados
            df['Latitude'] = df_saida['Latitude']
            df['Longitude'] = df_saida['Longitude']
            # Conta linhas já geocodificadas
            linhas_geocodificadas = df_saida['Latitude'].notna() & df_saida['Longitude'].notna()
            total_geocodificados_anteriores = linhas_geocodificadas.sum()
            logger.info(f"Total de linhas já geocodificadas: {total_geocodificados_anteriores}")
            # Identifica a última linha geocodificada
            if total_geocodificados_anteriores > 0:
                ult_index = df_saida[linhas_geocodificadas].index.max()
                start_index = ult_index + 1
                logger.info(f"Retomando a partir da linha {start_index}")
        else:
            df_saida = df.copy()

        total_geocodificados = total_geocodificados_anteriores
        for index, row in df.iloc[start_index:].iterrows():
            # Pula se já tem coordenadas válidas
            if pd.notna(row.get('Latitude')) and pd.notna(row.get('Longitude')):
                continue
            # Limpa e valida o CEP
            cep_limpo = geocodificador.limpar_cep(row['cep']) if pd.notna(row['cep']) and row['cep'] != '' else None
            if cep_limpo:
                lat, lon = geocodificador.obter_coordenadas(cep_limpo)
                df.at[index, 'Latitude'] = lat
                df.at[index, 'Longitude'] = lon
                # Salva incrementalmente
                df.to_csv(arquivo_saida, index=False, encoding='utf-8')
                if lat is not None and lon is not None:
                    total_geocodificados += 1
                if (index + 1) % 10 == 0:
                    logger.info(f"Processados {index + 1}/{len(df)} registros. Geocodificados nesta execução: {total_geocodificados - total_geocodificados_anteriores}")
            else:
                # Se CEP inválido, marca como None
                df.at[index, 'Latitude'] = None
                df.at[index, 'Longitude'] = None

        logger.info(f"Arquivo salvo como: {arquivo_saida}")
        logger.info(f"Total de registros geocodificados nesta execução: {total_geocodificados - total_geocodificados_anteriores}")
        logger.info(f"Total geral de registros geocodificados: {total_geocodificados}/{len(df)}")

        # Estatísticas finais
        registros_com_coordenadas = df.dropna(subset=['Latitude', 'Longitude'])
        percentual_sucesso = (len(registros_com_coordenadas) / len(df)) * 100
        # Contagem de CEPs únicos geocodificados
        ceps_geocodificados = df.loc[df['Latitude'].notna() & df['Longitude'].notna(), 'cep'].dropna().apply(lambda x: str(x).zfill(8))
        ceps_unicos = ceps_geocodificados.nunique()
        logger.info(f"CEPs únicos geocodificados: {ceps_unicos}")
        logger.info(f"Taxa de sucesso: {percentual_sucesso:.2f}%")
    except Exception as e:
        logger.error(f"Erro no processamento do arquivo: {e}")
        raise

def main():
    """Função principal"""
    arquivo_entrada = "geoloc/usuarios_endereco.csv"
    arquivo_saida = "usuarios_localizados.csv"
    
    logger.info("=== GEOCODIFICADOR DE CEPs ===")
    logger.info("Convertendo CEPs em coordenadas geográficas...")
    
    try:
        processar_arquivo_csv(arquivo_entrada, arquivo_saida)
        logger.info("Processamento concluído com sucesso!")
        
    except FileNotFoundError:
        logger.error(f"Arquivo não encontrado: {arquivo_entrada}")
        logger.error("Verifique se o arquivo existe no diretório correto")
        
    except Exception as e:
        logger.error(f"Erro durante a execução: {e}")

if __name__ == "__main__":
    main()
