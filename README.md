# S.I.M.P. (Server Incentive & Metrics Platform)

This is a Discord bot that turns server activity into a lightweight social economy: points, rent, leaderboards, and cycles built on top of raw activity logs (messages, mentions, voice time, etc).

## Run a single server

Use Python 3.12 and SQLite 3.38+. Install py-cord 2.8.1. Enable Server Members
and Message Content intents in Discord. Grant View Channel and Send Messages.
Run python main.py from this directory. Back up simp.db with SQLite's backup
command before upgrading. Startup adds tables and indexes, closes duplicate
open sessions at zero duration and sets user_version to 3.

Set DISCORD_TOKEN and GUILD_ID in .env. Optional settings include RENT
(default 10), REPORT_CHANNEL (text channel ID, disabled by default) and
EXCLUDED_CHANNELS (comma-separated exact message and voice channel IDs).
Exclude threads separately. Grant send permission for reports. Enabling
reports publishes pending cycles too. A crash after sending can repeat a
report, but settlement is transactional.

## Cycle scoring

The first ready tick starts a seven-day cycle. Earlier history stays in
the activity logs. Use !perfil for your last five earning cycles and
!ranking for the latest report. Each earning cycle adds one level. The first
unlocks a badge and waives rent. Subsequent earning cycles subtract RENT.
Negative balances enter debt and recover automatically at zero. Inactive
and frozen accounts skip settlement. There is no charge for idle cycles.

- Three distinct whitespace-separated words or any attachment earn one point.
  Attachments or 40 distinct words earn one extra. Cooldown is 60 seconds.
  The cap is 30 points per UTC day within a cycle.
- Every ten shared non-AFK voice samples earn one point, capped at 12 per
  UTC day within a cycle. Samples run once a minute. Solo and AFK samples
  are separate. Reconnection closes old sessions at the last heartbeat
  and starts fresh. Outages can undercount time.
- !equipe joins or creates a named group. Use sair to leave. Membership at
  settlement determines the group score for the whole cycle.
- !evento creates a 24-hour event. Its host needs Manage Events to award
  !presenca to other members. Up to three distinct events per cycle earn
  five points and one reputation each.
- The five original debug commands require Administrator or Moderate Members.

Activity metadata includes member and channel IDs, word counts, attachment
types, replies, mentions, reactions and voice samples. Message bodies are
not saved. Individual deletion events before settlement disqualify posts.
Edits and bulk deletions are not reconciled. Records persist until manually
removed. Inform members before enabling collection.

## Check locally

Install mypy and flake8 alongside py-cord. Run python -m unittest,
mypy --check-untyped-defs . and flake8 from the repository root.

## Managing cycles

These commands require Administrator permission. Use a staff channel. Commands are visible to everyone in the channel.

- !ciclo shows the active ID and dates. Set minutos (1 to 525600) to
  change subsequent cycles. SQLite retains the setting across restarts.
  The default is 10080 minutes. For a test server try 15 and close the
  initial cycle after at least one minute. Short cycles charge rent more
  often and reset scoring caps, so consider RENT=0 for testing.
- !simular runs settlement through the last complete minute and rolls it
  back. Try aluguel 0 and 10 to compare points, rent and resulting debtor
  counts for earning players. It does not forecast future activity.
- !fechar confirmar_id ends the specified active cycle at the current minute
  boundary, applies normal rent and rewards, then starts the next cycle.
  This is a real settlement. The reporting task posts it on its next tick.
- !ajustar membro valor motivo adds a signed amount to an existing balance.
  !historico membro shows the last ten manual adjustments and their IDs.
  !estornar ajuste motivo compensates one manual adjustment once. It does
  not undo a cycle. Manual entries are separate from earned points.

## Titles

Everyone can use !titulos for the latest completed cycle. Set anterior to
1 for the previous cycle, 2 for the one before, and so on. Existing reports
are preserved without retroactive titles. New reports award Tagarela for
scoring message count, Exposed for longest scoring message in characters,
Dormiu? for social voice minutes, Participante for event points and MVP
for gross earnings. Only earners qualify. Zero scores are skipped and
the lowest Discord ID breaks ties. Titles are historical awards, not roles.

## Comandos por mensagem

Use !help no servidor. O bot não processa comandos por DM. Mensagens
iniciadas por ! não pontuam. As consultas de debug (!stats, !channels,
!messages, !voice e !top) exigem Administrador ou Moderar membros no
servidor e respondem por DM. Habilite DMs para receber resultados privados.
Os argumentos enviados no canal são públicos, inclusive motivos de ajustes.
Se a DM falhar, confira o histórico antes de repetir uma operação.

Administradores podem usar os comandos abaixo. As configurações ficam
no SQLite e têm prioridade sobre RENT e REPORT_CHANNEL do .env.

| Comando | Efeito |
|---|---|
| !config | Mostra opções salvas e valores padrão |
| !ciclo 2 dias 3h 15min | Duração a partir do próximo ciclo. Aceita também 90 ou 1h30m |
| !ciclo | Exibe ID e horários por DM |
| !aluguel 25 | Aplica 25 no próximo fechamento, inclusive do ciclo aberto |
| !canal #anuncios | Define o canal do aviso e dos resultados. Use off para pausar |
| !aviso 1d | Antecedência padrão de 24 horas. Aceita outras durações ou off |
| !ping on | Ativa @everyone no aviso e fechamento recente. Exige permissão. Padrão off |
| !punicao on | Publica a lista de saldos iguais ou inferiores a zero. Padrão off |

Qualquer pessoa pode usar !quando. O bot verifica a cada minuto e envia
um aviso por ciclo com a contagem regressiva do Discord. Se o ciclo for
mais curto que a antecedência, avisa no início. Se o bot voltar tarde,
avisa na primeira verificação antes do fim. !fechar antecipa o fim sem
aviso adicional. Ajustar a antecedência não repete aviso já entregue.
Escolha um canal visível para todos. Relatórios pendentes com mais de
dois minutos são publicados sem @everyone.

A lista opcional usa o saldo após o fechamento e inclui membros cadastrados
ativos ou em dívida, inclusive novatos e quem não pontuou. Só aparecem
membros ainda presentes. Não há expulsão, mudança de cargo ou ping individual.
Desative com !punicao off. !simular não dispara avisos nem punições.

## Migrações

Faça backup antes da atualização. O schema inicial corresponde à versão 2.
O bot executa sql/migrations/003.sql em transação e preserva dados existentes.
Para cada alteração estrutural futura, adicione uma migração numerada nova,
atualize o limite de versão em db.py e teste atualização e instalação limpa.
Não altere migrações já aplicadas.
