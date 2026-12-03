FROM python:3.11-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PORT=7860
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates tzdata && rm -rf /var/lib/apt/lists/* && useradd --create-home --uid 1000 atlas && mkdir -p /app/public /app/runtime && chown -R atlas:atlas /app
COPY --chown=1000:1000 server.py atlas_core.py atlas_futures_v2.py atlas_futures_costs.py atlas_futures_backtest_18m.py atlas_macro_events.py atlas_coinglass_snapshot.py iran_data_collector_v2.py /app/
COPY --chown=1000:1000 atlas/trading/futures_costs.py /app/atlas/trading/futures_costs.py
COPY --chown=1000:1000 index.html 404.html atlas-dashboard.html atlas_state.jev.json coinglass_snapshot.json /app/public/
COPY --chown=1000:1000 assets/ /app/public/assets/
COPY --chown=1000:1000 desk/ /app/public/desk/
COPY --chown=1000:1000 docs/ /app/public/docs/
COPY --chown=1000:1000 jev/ /app/public/jev/
USER 1000
RUN python server.py --self-test
EXPOSE 7860
CMD ["python","server.py"]
