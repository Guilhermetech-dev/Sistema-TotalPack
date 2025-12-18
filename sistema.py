try:
    import truststore
    truststore.inject_into_ssl()
except ImportError:
    pass # Se não tiver a biblioteca (caso da Nuvem), segue o jogo

import streamlit as st
import pandas as pd
from datetime import datetime, timedelta
from supabase import create_client, Client

# --- CONFIGURAÇÃO INICIAL ---
st.set_page_config(page_title="Sistema PDV Nuvem", layout="wide")

# --- CONEXÃO COM SUPABASE ---
@st.cache_resource
def init_connection():
    # Certifique-se de ter o arquivo .streamlit/secrets.toml configurado
    url = st.secrets["supabase"]["url"]
    key = st.secrets["supabase"]["key"]
    return create_client(url, key)

supabase = init_connection()

if 'carrinho' not in st.session_state:
    st.session_state['carrinho'] = []

# --- INTERFACE LATERAL ---
st.sidebar.title("Menu Nuvem ☁️")
pagina = st.sidebar.radio("Ir para:", [
    "Vendas e PDV", 
    "Cadastrar Cliente", 
    "Cadastrar Produto", 
    "Ver Estoque e Relatórios"
])

# ==================================================
# PÁGINA 1: VENDAS E PDV (CAIXA)
# ==================================================
if pagina == "Vendas e PDV":
    st.title("🛒 Frente de Caixa (PDV)")
    
    # Busca produtos no Supabase
    response = supabase.table("produtos").select("*").execute()
    df_produtos_db = pd.DataFrame(response.data)
    
    if not df_produtos_db.empty:
        # Lista formatada
        opcoes_produtos = df_produtos_db.apply(
            lambda x: f"{x['nome']} | Tabela: R$ {x['preco']:.2f}", axis=1
        )
        
        with st.container(border=True):
            st.markdown("#### Adicionar Item ao Carrinho")
            
            c_prod, c_tipo = st.columns([3, 1.5])
            
            with c_prod:
                produto_escolhido_str = st.selectbox("Selecione o Produto", options=opcoes_produtos)
                nome_produto_real = produto_escolhido_str.split(" | ")[0]
                
                # Dados do produto selecionado
                dados_produto = df_produtos_db[df_produtos_db['nome'] == nome_produto_real].iloc[0]
                preco_base = float(dados_produto['preco'])
                codigo_prod = dados_produto.get('codigo', 'SEM_COD') # .get evita erro se não tiver codigo
                estoque_atual = int(dados_produto['estoque'])
                id_produto = dados_produto['id'] # Guardamos o ID para atualizar estoque depois
            
            with c_tipo:
                modo_preco = st.radio(
                    "Condição:", 
                    ["Dinheiro/Pix", "Cartão (Editável)"], 
                    horizontal=True
                )
                bloquear_campo = (modo_preco == "Dinheiro/Pix")

            col_preco, col_qtd, col_btn = st.columns([1.5, 1, 1])
            
            with col_preco:
                preco_venda = st.number_input(
                    "Preço Unit. (R$)", 
                    min_value=0.0, 
                    value=preco_base, 
                    step=0.01,
                    format="%.2f",
                    key=f"preco_{id_produto}", 
                    disabled=bloquear_campo
                )
            
            with col_qtd:
                qtd = st.number_input("Qtd", min_value=1, max_value=max(1, estoque_atual), value=1, step=1)
                
            with col_btn:
                st.write("") 
                st.write("") 
                desabilitar_botao = estoque_atual <= 0
                if st.button("➕ Adicionar", disabled=desabilitar_botao):
                    if estoque_atual > 0:
                        total_item = preco_venda * qtd
                        item_carrinho = {
                            "ID_DB": id_produto, # Importante para achar no banco depois
                            "Código": codigo_prod,
                            "Produto": nome_produto_real,
                            "Preço Unit.": preco_venda,
                            "Qtd": qtd,
                            "Total Item": total_item
                        }
                        st.session_state['carrinho'].append(item_carrinho)
                        st.success("Adicionado!")
                    else:
                        st.error("Sem estoque!")

        # --- Visualização do Carrinho ---
        st.divider()
        
        if len(st.session_state['carrinho']) > 0:
            col_esq, col_dir = st.columns([2, 1])
            
            with col_esq:
                st.subheader("Itens no Carrinho")
                df_carrinho = pd.DataFrame(st.session_state['carrinho'])
                # Ocultamos a coluna ID_DB para ficar bonito, mas ela existe nos dados
                cols_to_show = ["Código", "Produto", "Preço Unit.", "Qtd", "Total Item"]
                st.dataframe(df_carrinho[cols_to_show], use_container_width=True)
                
                if st.button("🗑️ Limpar Carrinho"):
                    st.session_state['carrinho'] = []
                    st.rerun()

            with col_dir:
                st.subheader("Pagamento")
                total_geral = df_carrinho['Total Item'].sum()
                
                st.metric(label="Total a Pagar", value=f"R$ {total_geral:.2f}")
                
                forma_pagamento_final = st.selectbox(
                    "Forma de Pagamento Final", 
                    ["Dinheiro", "Pix", "Cartão de Crédito", "Cartão de Débito"]
                )
                
                st.write("") 
                if st.button("✅ Finalizar Venda", type="primary", use_container_width=True):
                    
                    # 1. Preparar dados da venda
                    data_hoje = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    detalhes_venda = str(st.session_state['carrinho']) 
                    
                    nova_venda = {
                        "cliente_nome": "Cliente Balcão",
                        "total": total_geral,
                        "forma_pagamento": forma_pagamento_final,
                        "detalhes": detalhes_venda
                        # created_at é automático no Supabase
                    }

                    try:
                        # 2. Salvar venda no Supabase
                        supabase.table("vendas").insert(nova_venda).execute()
                        
                        # 3. Atualizar estoque de cada item
                        for item in st.session_state['carrinho']:
                            id_prod = int(item['ID_DB'])
                            qtd_vendida = int(item['Qtd'])
                            
                            # Primeiro buscamos o estoque atualizado do banco (para evitar erro de concorrência simples)
                            res_prod = supabase.table("produtos").select("estoque").eq("id", id_prod).execute()
                            if res_prod.data:
                                estoque_atual_db = res_prod.data[0]['estoque']
                                novo_estoque = estoque_atual_db - qtd_vendida
                                
                                # Atualiza
                                supabase.table("produtos").update({"estoque": novo_estoque}).eq("id", id_prod).execute()
                        
                        st.session_state['carrinho'] = []
                        st.balloons()
                        st.success("Venda Realizada e Salva na Nuvem!")
                        st.rerun()
                        
                    except Exception as e:
                        st.error(f"Erro ao processar venda: {e}")

        else:
            st.info("O carrinho está vazio.")
            
    else:
        st.warning("Nenhum produto cadastrado no sistema!")

# ==================================================
# PÁGINA 2: CADASTRAR CLIENTE
# ==================================================
elif pagina == "Cadastrar Cliente":
    st.title("👤 Cadastro de Cliente")
    with st.form("form_cliente"):
        col1, col2 = st.columns(2)
        nome = col1.text_input("Nome do Cliente *")
        contato = col2.text_input("Contato")
        obs = st.text_area("Observações")
        
        if st.form_submit_button("Salvar Cliente") and nome:
            novo_cliente = {
                "nome": nome,
                "contato": contato, # Certifique-se que criou a coluna 'contato' no supabase (ou 'telefone')
                "observacao": obs   # Certifique-se que criou a coluna 'observacao' no supabase
            }
            try:
                supabase.table("clientes").insert(novo_cliente).execute()
                st.success("Cliente salvo no Supabase!")
            except Exception as e:
                st.error(f"Erro ao salvar: {e}")

# ==================================================
# PÁGINA 3: CADASTRAR PRODUTO
# ==================================================
elif pagina == "Cadastrar Produto":
    st.title("📦 Cadastro de Produto")
    with st.form("form_produto"):
        c1, c2 = st.columns(2)
        codigo = c1.text_input("Código", placeholder="Ex: 001")
        nome_prod = c2.text_input("Nome do Produto *")
        c3, c4 = st.columns(2)
        preco = c3.number_input("Preço Padrão (R$)", min_value=0.0, step=0.01)
        estoque_qtd = c4.number_input("Estoque Inicial", min_value=0, step=1)
        
        if st.form_submit_button("Salvar Produto") and nome_prod:
            novo_produto = {
                "codigo": codigo,
                "nome": nome_prod,
                "preco": preco,
                "estoque": estoque_qtd
            }
            try:
                supabase.table("produtos").insert(novo_produto).execute()
                st.success("Produto Salvo na Nuvem!")
            except Exception as e:
                st.error(f"Erro: {e}. Verifique se o código já existe.")

# ==================================================
# PÁGINA 4: GERENCIAMENTO
# ==================================================
elif pagina == "Ver Estoque e Relatórios":
    st.title("🗂️ Gerenciamento")
    tab1, tab2, tab3, tab4 = st.tabs(["📊 Relatório de Vendas", "📦 Estoque", "👤 Clientes", "📜 Histórico Completo"])
    
    # --- ABA 1: RELATÓRIO DE VENDAS ---
    with tab1:
        st.header("Relatório por Período")
        
        with st.container(border=True):
            col_d1, col_d2 = st.columns(2)
            data_inicial = col_d1.date_input("Data Inicial", datetime.now())
            data_final = col_d2.date_input("Data Final", datetime.now())
        
        if data_inicial > data_final:
            st.error("Data inicial maior que a final.")
        else:
            # Filtro Supabase: gte (maior ou igual), lte (menor ou igual)
            # Adicionamos horário para pegar o dia todo
            start_str = f"{data_inicial} 00:00:00"
            end_str = f"{data_final} 23:59:59"
            
            # OBS: No supabase sua coluna deve ser 'created_at' ou 'data_venda' dependendo de como criou
            # Vou assumir 'created_at' se você usou o script padrão, ou 'data_venda' se usou o seu manual.
            # Ajuste o nome da coluna abaixo se der erro.
            coluna_data = "created_at" # ou "data_venda"
            
            res_vendas = supabase.table("vendas").select("*")\
                .gte(coluna_data, start_str)\
                .lte(coluna_data, end_str)\
                .execute()
                
            df_vendas_periodo = pd.DataFrame(res_vendas.data)
            
            if not df_vendas_periodo.empty:
                st.divider()
                
                total_periodo = df_vendas_periodo['total'].sum()
                qtd_vendas = len(df_vendas_periodo)
                ticket_medio = total_periodo / qtd_vendas if qtd_vendas > 0 else 0
                
                c1, c2, c3 = st.columns(3)
                c1.metric("Total Vendido", f"R$ {total_periodo:.2f}")
                c2.metric("Qtd Vendas", qtd_vendas)
                c3.metric("Ticket Médio", f"R$ {ticket_medio:.2f}")
                
                st.divider()
                
                col_graf, col_tab = st.columns([1, 2])
                with col_graf:
                    st.subheader("Pagamentos")
                    if 'forma_pagamento' in df_vendas_periodo.columns:
                        df_pgto = df_vendas_periodo.groupby("forma_pagamento")["total"].sum().reset_index()
                        st.bar_chart(df_pgto, x="forma_pagamento", y="total", color="#4CAF50")
                
                with col_tab:
                    st.subheader("Detalhes")
                    st.dataframe(df_vendas_periodo, use_container_width=True, height=300)
            else:
                st.info("Nenhuma venda neste período.")

    # --- ABA 2: ESTOQUE ---
    with tab2:
        st.subheader("Estoque Atual")
        res_prod = supabase.table("produtos").select("*").execute()
        df_prod = pd.DataFrame(res_prod.data)
        
        if not df_prod.empty:
            st.dataframe(df_prod.style.highlight_min(subset=['estoque'], color='#ffcdd2', axis=0), use_container_width=True)
            
            st.divider()
            with st.expander("Excluir Produto"):
                lista = df_prod['id'].astype(str) + " - " + df_prod['nome']
                sel = st.selectbox("Selecionar Produto", ["..."] + list(lista))
                if st.button("Apagar Produto") and sel != "...":
                    id_apagar = int(sel.split(" - ")[0])
                    supabase.table("produtos").delete().eq("id", id_apagar).execute()
                    st.success("Produto deletado!")
                    st.rerun()
        else:
            st.info("Sem produtos.")

    # --- ABA 3: CLIENTES ---
    with tab3:
        st.subheader("Base de Clientes")
        res_cli = supabase.table("clientes").select("*").execute()
        df_cli = pd.DataFrame(res_cli.data)
        
        if not df_cli.empty:
            st.dataframe(df_cli, use_container_width=True)
            
            st.divider()
            with st.expander("Excluir Cliente"):
                lista_cli = df_cli['id'].astype(str) + " - " + df_cli['nome']
                sel_cli = st.selectbox("Selecionar Cliente", ["..."] + list(lista_cli))
                
                if st.button("Apagar Cliente") and sel_cli != "...":
                    id_cli_apagar = int(sel_cli.split(" - ")[0])
                    supabase.table("clientes").delete().eq("id", id_cli_apagar).execute()
                    st.success("Cliente deletado!")
                    st.rerun()
        else:
            st.info("Nenhum cliente cadastrado.")

    # --- ABA 4: HISTÓRICO ---
    with tab4:
        st.subheader("Histórico Geral")
        # order('created_at', desc=True)
        res_all = supabase.table("vendas").select("*").order("id", desc=True).execute()
        st.dataframe(pd.DataFrame(res_all.data), use_container_width=True)