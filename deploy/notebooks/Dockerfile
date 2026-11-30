# Python kernels of PipeCrate notebooks. Jupyter Kernel Gateway starts one kernel per open
# notebook; the app sends it code and gets the outputs back. Kernels reach the app only
# (see deploy/compose.yaml), and read the lakehouse through it with sql().
FROM python:3.13.9-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 MPLBACKEND=module://matplotlib_inline.backend_inline \
    PYTHONSTARTUP=/opt/pipecrate/startup.py
COPY requirements.txt /tmp/requirements.txt
RUN pip install -r /tmp/requirements.txt && rm /tmp/requirements.txt
RUN useradd --create-home --uid 10002 notebook && mkdir -p /home/notebook/work \
    && chown notebook /home/notebook/work
COPY pipecrate_notebook.py startup.py /opt/pipecrate/
ENV PYTHONPATH=/opt/pipecrate
USER notebook
WORKDIR /home/notebook/work
EXPOSE 8888
HEALTHCHECK --interval=5s --timeout=5s --start-period=10s --retries=12 \
  CMD ["python", "-c", "import os,sys,urllib.request as u; r=u.Request('http://127.0.0.1:8888/api', headers={'Authorization': 'token ' + os.environ['KG_AUTH_TOKEN']}); sys.exit(0 if u.urlopen(r, timeout=4).status == 200 else 1)"]
# The token comes from KG_AUTH_TOKEN. Idle kernels stop after an hour; busy ones never.
CMD ["jupyter", "kernelgateway", "--KernelGatewayApp.ip=0.0.0.0", \
     "--KernelGatewayApp.port=8888", "--KernelGatewayApp.max_kernels=20", \
     "--MappingKernelManager.cull_idle_timeout=3600", \
     "--MappingKernelManager.cull_interval=60"]
