#!/bin/bash
# ===========================================================================
# ColdScale — One-Shot Environment Setup
# Sets up Minikube, Prometheus, builds the app, and deploys to Kubernetes
# ===========================================================================
set -e

echo "==========================================="
echo "  ColdScale — Environment Setup"
echo "==========================================="

# 1. Check Docker is running
echo "[1/7] Checking Docker..."
docker info > /dev/null 2>&1 || {
    echo "ERROR: Docker is not running. Please start Docker Desktop first."
    exit 1
}
echo "       Docker is running ✓"

# 2. Start Minikube
echo "[2/7] Starting Minikube..."
minikube status > /dev/null 2>&1 && {
    echo "       Minikube is already running ✓"
} || {
    minikube start --cpus=4 --memory=4096 --driver=docker
    echo "       Minikube started ✓"
}

echo "       Enabling addons..."
minikube addons enable metrics-server
minikube addons enable ingress
echo "       Addons enabled ✓"

# 3. Install Prometheus stack via Helm
echo "[3/7] Installing Prometheus stack..."
helm repo add prometheus-community \
    https://prometheus-community.github.io/helm-charts 2>/dev/null || true
helm repo update

helm upgrade --install kube-prom \
    prometheus-community/kube-prometheus-stack \
    --namespace monitoring --create-namespace \
    --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false \
    --wait --timeout=5m
echo "       Prometheus stack installed ✓"

# 4. Build and load app image into Minikube
echo "[4/7] Building app Docker image..."
eval $(minikube docker-env)
docker build -t coldscale-app:latest ./app
echo "       Image built and loaded ✓"

# 5. Apply Kubernetes manifests
echo "[5/7] Applying Kubernetes manifests..."
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml
kubectl apply -f k8s/servicemonitor.yaml
echo "       Manifests applied ✓"

# 6. Wait for pods to be ready
echo "[6/7] Waiting for pods to be ready..."
kubectl wait --for=condition=ready pod \
    -l app=coldscale-app --timeout=120s
echo "       Pods are ready ✓"

# 7. Print access information
echo ""
echo "[7/7] Setup complete!"
echo "==========================================="
APP_URL=$(minikube service coldscale-app --url 2>/dev/null || echo "Run: minikube service coldscale-app --url")
echo "  App URL     : ${APP_URL}"
echo "  Grafana     : kubectl port-forward -n monitoring svc/kube-prom-grafana 3000:80"
echo "  Prometheus  : kubectl port-forward -n monitoring svc/kube-prom-kube-prometheus-prometheus 9090:9090"
echo "  Dashboard   : python dashboard/app.py"
echo ""
echo "  Default Grafana credentials: admin / prom-operator"
echo "==========================================="
