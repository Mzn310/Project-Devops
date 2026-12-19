# Expose the services of the "task-api" namespace on localhost.
# Needed when NodePorts are not published to the host (Docker Desktop in kind mode, minikube with the docker driver).
# Usage:  powershell -ExecutionPolicy Bypass -File k8s\port-forward.ps1      (Ctrl+C to stop)
$forwards = @(
    @{ Name = "API (Swagger)"; Svc = "task-api";   Ports = "8000:8000";   Url = "http://localhost:8000/docs" },
    @{ Name = "Prometheus";    Svc = "prometheus"; Ports = "9090:9090";   Url = "http://localhost:9090" },
    @{ Name = "Grafana";       Svc = "grafana";    Ports = "3000:3000";   Url = "http://localhost:3000" },
    @{ Name = "Jaeger UI";     Svc = "jaeger";     Ports = "16686:16686"; Url = "http://localhost:16686" }
)

$jobs = foreach ($f in $forwards) {
    Start-Job -Name $f.Svc -ArgumentList $f.Svc, $f.Ports -ScriptBlock {
        param($svc, $ports)
        # Restart the forward if it drops (e.g. after a pod restart)
        while ($true) { kubectl -n task-api port-forward "svc/$svc" $ports | Out-Null; Start-Sleep -Seconds 2 }
    }
}

foreach ($f in $forwards) { "{0,-14} {1}" -f $f.Name, $f.Url }
"Press Ctrl+C to stop."
try { while ($true) { Start-Sleep -Seconds 5 } }
finally { $jobs | Stop-Job -PassThru | Remove-Job; "Port-forwarding stopped." }
