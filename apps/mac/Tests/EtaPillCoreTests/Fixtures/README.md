# Recorded answers of a real eta-api

`busy.json` and `no_history.json` hold what the server answered to the requests the pill makes: the open tasks, their
forecasts, and the forecast of the one run with several open tasks. The events behind them are made up; the answers are not
edited. To record them again, start a server with an empty scratch database and run

```bash
python record.py --url http://127.0.0.1:PORT
npx prettier --write *.json
```
