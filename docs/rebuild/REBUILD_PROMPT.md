You are an independent quant developer. Build a backtest from scratch in Python that
implements the attached spec exactly. Do not use or ask for any other code.

1. Download the data yourself. Use a different source than Binance if you can.
2. Report the metrics listed in the spec for the build period and the holdout period, at 1x and 2x costs.
3. Export your position for each coin on each of the last 250 days as a CSV with columns date,
   coin, position, where position is -1, 0 or 1.
4. List every day where your positions differ from the attached positions_last250.csv, and say why.
