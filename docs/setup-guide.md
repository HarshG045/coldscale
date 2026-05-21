# ColdScale — Setup Guide

## Prerequisites

| Tool | Minimum Version | Purpose |
|------|----------------|---------|
| Docker Desktop | 4.x | Container runtime |
| Minikube | 1.30+ | Local Kubernetes cluster |
| kubectl | 1.28+ | Kubernetes CLI |
| Helm 3 | 3.12+ | Package manager for K8s |
| Python | 3.10+ | Scaler engine & dashboard |

## Quick Start (Docker Compose)

The fastest way to get ColdScale running locally:

```bash
cd coldscale

# Start all services
docker-compose up -d

# Verify services are running
docker-compose ps

# Access:
#   Demo App:    http://localhost:8001
#   Workload:    http://localhost:8000
#   Prometheus:  http://localhost:9090
#   Grafana:     http://localhost:3000 (admin/coldscale)
```

## Full Kubernetes Setup (Minikube)

### Step 1: Start Minikube

```bash
minikube start --cpus=4 --memory=4096 --driver=docker
minikube addons enable metrics-server
minikube addons enable ingress
```

### Step 2: Install Prometheus Stack

```bash
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

helm upgrade --install kube-prom \
    prometheus-community/kube-prometheus-stack \
    --namespace monitoring --create-namespace \
    --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false \
    --wait --timeout=5m
```

### Step 3: Build and Deploy Application

```bash
# Point Docker to Minikube's daemon
eval $(minikube docker-env)

# Build images
docker build -t coldscale-app:latest ./app
docker build -t coldscale-demo-app:latest ./demo_app

# Deploy
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
kubectl apply -f k8s/servicemonitor.yaml
kubectl apply -f k8s/demo-app-deployment.yaml
kubectl apply -f k8s/demo-app-service.yaml

# Wait for pods
kubectl wait --for=condition=ready pod -l app=coldscale-app --timeout=120s
```

### Step 4: Port Forwarding

```bash
# Prometheus
kubectl port-forward -n monitoring svc/kube-prom-kube-prometheus-prometheus 9090:9090 &

# Grafana
kubectl port-forward -n monitoring svc/kube-prom-grafana 3000:80 &

# Application
minikube service coldscale-app --url
```

### Step 5: Install Python Dependencies

```bash
pip install -r scaler/requirements.txt
pip install -r dashboard/requirements.txt
pip install -r load_test/requirements.txt
```

### Step 6: Measure Cold Start

```bash
# Takes ~15-20 minutes
python -m scaler.cold_start -n 20 --gap 30
```

### Step 7: Start Dashboard

```bash
python dashboard/app.py
# Open http://localhost:5000
```

## Running Experiments

### HPA Baseline

```bash
bash scripts/run_experiment.sh --mode hpa --scenario spike
```

### ColdScale Test

```bash
bash scripts/run_experiment.sh --mode coldscale --scenario spike
```

### Compare Results

```bash
python evaluation/compare.py \
  --hpa evaluation/results/hpa_spike_*/ \
  --coldscale evaluation/results/coldscale_spike_*/ \
  --output evaluation/results/comparison.csv
```

### Generate Report

```bash
python evaluation/report_generator.py \
  --hpa evaluation/results/hpa_spike_*/ \
  --coldscale evaluation/results/coldscale_spike_*/ \
  --output reports
```

## Windows Setup (PowerShell)

```powershell
# Run the PowerShell setup script
.\scripts\setup.ps1
```
