# The made-up plant and the check. The collector is Telegraf's own image and is not in here.
FROM python:3.12-slim
RUN useradd --create-home plant
WORKDIR /app
COPY plant/requirements.txt /app/plant/requirements.txt
RUN pip install --no-cache-dir -r /app/plant/requirements.txt
COPY plant /app/plant
USER plant
CMD ["python", "-m", "plant.simulator", "--host", "0.0.0.0"]
