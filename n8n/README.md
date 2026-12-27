# n8n workflows

| File | What it does |
|---|---|
| `chase-loop.json` | Every 15 seconds: asks ReachAll who is due, then takes the next step for each buyer (message, reminder, channel switch or human call). |
| `team-alerts.json` | Receives signed events, refuses anything with a bad or old signature, and posts to team chat. When a recall closes it fetches the proof summary first. |

## Set up

1. In `.env`, set:
   ```
   AUTOMATION_KEY=<24+ random characters>
   N8N_SIGNING_SECRET=<random characters>
   N8N_WEBHOOK_URL=http://n8n:5678/webhook/reachall
   CHASE_ENGINE=n8n
   TEAM_WEBHOOK_URL=<optional Slack or Discord incoming webhook>
   ```
2. `docker compose --profile n8n up --build`
3. Import and publish both workflows:
   ```
   docker compose exec n8n n8n import:workflow --separate --input=/workflows
   docker compose exec n8n n8n publish:workflow --id=reachallChase001
   docker compose exec n8n n8n publish:workflow --id=reachallEvents01
   docker compose restart n8n
   ```

Both workflows are safe to repeat. ReachAll owns the rules, so a double run cannot message a buyer twice.
The workflows read settings from environment variables, which is why `N8N_BLOCK_ENV_ACCESS_IN_NODE` is `false`. Use this n8n only for ReachAll.
