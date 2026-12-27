# Vitória Nail Design

Site, agendamento online e painel da profissional. Python (Flask), PostgreSQL (SQLite só no computador) e HTML, CSS e JavaScript.

| Endereço | Para quem |
|---|---|
| `/` | Clientes: serviços, catálogo, agendamento e "Meus horários" |
| `/admin` | Profissional: agenda, aprovações, clientes, serviços, fotos, horários e textos |

## 1. Rodar no computador

Precisa do Python 3.11 ou mais novo.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
source .venv/bin/activate        # Mac/Linux
pip install -r requirements.txt
cp .env.example .env             # Windows: copy .env.example .env
python app.py
```

Preencha `ADMIN_PASSWORD` no `.env` e abra http://127.0.0.1:5000 (painel em `/admin`).

Testes: `python -m unittest discover tests -v`

## 2. Enviar ao GitHub

```bash
git clone https://github.com/theodoro2115/Site-Vitoria.git
cd Site-Vitoria
git checkout -b modernizacao
git rm index.html script.js style.css
# copie para dentro desta pasta todo o conteúdo do zip (inclusive os arquivos que começam com ponto)
git add .
git commit -m "Moderniza site, agenda e painel"
git push -u origin modernizacao
```

Abra o Pull Request, confira e faça o merge na branch principal.

**A senha antiga do painel está no histórico público do repositório.** Não a reutilize em lugar nenhum.

## 3. Publicar no Render

O site atual é só de arquivos; este tem servidor, então é preciso um **Web Service** novo.

1. Em https://dashboard.render.com escolha **New > Blueprint** e selecione o repositório (usa o `render.yaml`).
2. Informe `ADMIN_PASSWORD`. As variáveis do WhatsApp podem ficar vazias por enquanto.
3. Depois da publicação, coloque o endereço gerado em `PUBLIC_URL`.
4. Teste um agendamento completo e só então desative o site antigo. O endereço novo pode ser diferente do atual.

Limites do plano gratuito (confira em https://render.com/docs/free):
- O banco gratuito **expira em 30 dias** e os dados são apagados depois do prazo de carência. Para uso real, contrate o plano pago do banco ou use outro PostgreSQL.
- O servidor gratuito dorme após 15 minutos sem acesso; o primeiro acesso depois disso demora cerca de um minuto.

Atualizações: cada `git push` na branch principal publica de novo. Os dados ficam no banco e não se perdem.

## 4. WhatsApp automático (Meta Cloud API)

Sem esta etapa o site funciona, mas **nada é enviado sozinho**: o painel mostra o botão para enviar pelo seu próprio WhatsApp.

1. Crie uma conta no [Meta for Developers](https://developers.facebook.com), um app do tipo empresa e adicione o produto **WhatsApp**.
2. Cadastre o número remetente. Verifique com a Meta se ele pode continuar no aplicativo; o mais simples é usar um número só para o sistema.
3. Cadastre uma forma de pagamento: a Meta cobra por mensagem de modelo. A verificação da empresa pode ser exigida.
4. Gere um **token permanente** (usuário do sistema, permissão `whatsapp_business_messaging`).
5. Preencha `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID` e `PROFESSIONAL_WHATSAPP` (diferente do remetente).
6. No Gerenciador do WhatsApp, crie os modelos abaixo (idioma **Português (BR)**) e aguarde a aprovação.

**Modelo de autenticação:** nome `codigo_confirmacao`, categoria *Autenticação*, botão *Copiar código*. O texto é fixo da Meta.

**Modelos de utilidade:** categoria *Utilidade*, nome e texto exatamente como abaixo. Se mudar um texto, mantenha a quantidade e a ordem das variáveis.

#### `pro_novo_agendamento`
```
Novo agendamento recebido!

Cliente: {{1}}
Serviço: {{2}}
Data: {{3}}
Horário: {{4}}
Atendimento: {{5}}
WhatsApp: {{6}}

Acesse o painel administrativo para aprovar ou recusar.
```
#### `pro_solicitacao`
```
Atenção: {{1}} registrada por {{2}}.
Serviço: {{3}}
Horário atual: {{4}}

Acesse o painel administrativo.
```
#### `pro_confirmado`
```
Agendamento confirmado pela cliente {{1}}.
Serviço: {{2}}
Quando: {{3}}

Confira no painel.
```
#### `cliente_recebido`
```
Olá, {{1}}!

Recebemos sua solicitação de agendamento na Vitória Nail Design.

Seu horário está aguardando confirmação. Assim que a profissional aprovar, você receberá seu código de confirmação.

Protocolo: {{2}}. Até breve!
```
#### `cliente_aprovado`
```
Olá, {{1}}! Seu agendamento foi aprovado.

Serviço: {{2}}
Quando: {{3}}

Você receberá um código de confirmação na próxima mensagem. Informe-o em {{4}} para confirmar seu horário.
```
#### `cliente_confirmado`
```
Tudo certo, {{1}}! Seu horário está confirmado: {{2}} em {{3}}. Esperamos por você.
```
#### `cliente_cancelado`
```
Olá, {{1}}. Seu agendamento de {{2}} em {{3}} foi cancelado.
Motivo: {{4}}

Para escolher outro horário, acesse nosso site.
```
#### `cliente_alterado`
```
Olá, {{1}}. Seu agendamento de {{2}} mudou para {{3}}.

Em caso de dúvida, responda pelo nosso contato.
```

Status de entrega (opcional): em *Configuração > Webhooks*, use `https://SEU-SITE/webhooks/whatsapp`, o mesmo valor de `WHATSAPP_VERIFY_TOKEN`, assine o campo `messages` e preencha `WHATSAPP_APP_SECRET`.

Situação no painel: *aceito* quer dizer que a Meta recebeu o pedido; *entregue* e *lido* só aparecem com o webhook.

## 5. Uso no dia a dia

1. A cliente cria a conta (nome, sobrenome, senha) e pede um horário: **Pendente**.
2. Você recebe o aviso no sino e aprova: **Aguardando confirmação**, com código válido por 24 h.
3. A cliente digita o código em "Meus horários": **Confirmado**. Você também pode validar pelo painel.
4. Depois do atendimento, marque **Concluído**.

- O horário fica reservado desde o pedido. Se a cliente não confirmar, cancele para liberar.
- Cancelamento e troca de horário pedidos pela cliente só valem depois que você aceitar.
- **Senha esquecida:** aba *Clientes > Redefinir senha*. Confirme antes que o pedido veio do WhatsApp dela.
- O sino atualiza a cada 15 segundos com o painel aberto. Aviso com o painel fechado só pelo WhatsApp.

### Preencher antes de divulgar (aba Serviços e Configurações)
- Preço de Esmaltação, Alongamento e Manutenção (hoje "Sob consulta").
- Endereço do estabelecimento (ou desative essa opção).
- Link do Pinterest (hoje aponta para a página inicial do Pinterest).
- Horários: o inicial é segunda a sábado, 09h–12h e 14h–18h.
- Deslocamento em domicílio: 30 min antes e depois.
- Uma foto própria para cada serviço e o catálogo novo.

## Segurança

Senhas guardadas com hash; código de confirmação guardado cifrado, temporário e de uso único; limite de tentativas; painel protegido por sessão; segredos só em variáveis de ambiente. Faça cópias de segurança do banco.

O site coleta nome, telefone e endereço: publique um aviso de privacidade e apague os dados de quem pedir (LGPD).
