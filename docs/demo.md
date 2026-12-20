# Live demonstration

Start the project services and run the full pipeline before the demo. Keep one terminal in the lab container, the dashboard open in a browser, and the numbered evidence available in the Jupyter review notebook.

| Time | Show | Explain |
| --- | --- | --- |
| 0:00–0:45 | Title, track, source and `artifacts/manifest.json` | An invoice line is one product row. A basket is the set of distinct products on one invoice. |
| 0:45–1:30 | HDFS blocks, quality counts, and the two SQL engines | Show the full-row audit, then explain why positive merchandise sales and customer identification give different analysis populations. |
| 1:30–2:15 | MongoDB product, month and frequency queries | Show how each result document serves a reporting question. |
| 2:15–3:35 | Retention metrics, segment profiles and a later basket rule | Show the time split, compare with the majority baseline, and explain support, confidence and lift using actual counts. |
| 3:35–4:40 | Four dashboard charts and conclusions | Point to the unit leader, the highest-repeat segment and a bundle with enough later purchases to interpret. |

For the team recording, each member should speak about the work they actually completed. Show the notebook or terminal output alongside the running dashboard. The lab viva also requires the project to run live.

## Commands to have ready

```bash
hdfs dfs -ls -h /projects/bda-retail-retention/raw
hdfs fsck /projects/bda-retail-retention/raw -files -blocks -locations
cat artifacts/model_metrics.json
cat artifacts/mongo_queries.json
python3 code/09_validate.py artifacts dashboard/retail-retention.html
```
