# ColdScale Setup PS1
$ErrorActionPreference = "Stop"

Write-Host "--- ColdScale Setup ---"

# 1. Docker
Write-Host "[1/7] Docker..."
docker info > $null 2>&1
Write-Host "Docker OK"

# 2. Minikube
Write-Host "[2/7] Minikube..."
minikube start -p coldscale --cpus=4 --memory=4096 --driver=docker
minikube -p coldscale addons enable metrics-server
minikube -p coldscale addons enable ingress
Write-Host "Minikube OK"

# 3. Prometheus
Write-Host "[3/7] Prometheus..."
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update
helm upgrade --install kube-prom prometheus-community/kube-prometheus-stack --namespace monitoring --create-namespace --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false --wait --timeout=5m
Write-Host "Prometheus OK"

# 4. Image
Write-Host "[4/7] Image..."
& minikube -p coldscale docker-env --shell powershell | Out-String | Invoke-Expression
docker build -t coldscale-app:latest ./coldscale/app
Write-Host "Image OK"

# 5. K8s
Write-Host "[5/7] Manifests..."
kubectl apply -f ./coldscale/k8s/deployment.yaml
kubectl apply -f ./coldscale/k8s/service.yaml
kubectl apply -f ./coldscale/k8s/servicemonitor.yaml
Write-Host "Manifests OK"

# 6. Wait
Write-Host "[6/7] Waiting..."
kubectl wait --for=condition=ready pod -l app=coldscale-app --timeout=120s
Write-Host "Ready OK"

# 7. Info
Write-Host "[7/7] Done"
minikube -p coldscale service coldscale-app --url
