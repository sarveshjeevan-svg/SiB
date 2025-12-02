# ======================================================================
# Learning Portal Deployment Script
# Deploys Flask application to Google Cloud Run with safe data backup.
# ======================================================================

# ---- CONFIGURATION ----
$projectName = "learning-portal-test"
$region      = "asia-south1"
$bucket      = "gs://learning-portal-test-sync"
$dataFolder  = "data"

Write-Host "========================================================="
Write-Host "🚀  Starting Deployment for $projectName ..."
Write-Host "========================================================="

# ---- STEP 1: Activate Virtual Environment ----
if (Test-Path "venv/Scripts/activate.ps1") {
    Write-Host "Activating virtual environment..."
    .\venv\Scripts\activate.ps1
} else {
    Write-Host "No virtual environment found. Skipping activation."
}

# ---- STEP 2: Verify GCP Authentication ----
Write-Host "Checking Google Cloud authentication..."
gcloud auth list | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "❌ Not authenticated. Run 'gcloud auth login' before deploying." -ForegroundColor Red
    exit 1
}

# ---- STEP 3: Ensure Cloud Storage Bucket ----
Write-Host "Ensuring Cloud Storage bucket exists..."
gsutil ls $bucket 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "Bucket not found. Creating bucket $bucket ..."
    gsutil mb -l $region $bucket
} else {
    Write-Host "✅ Bucket exists: $bucket"
}

# ---- STEP 4: Local Backup to GCS ----
if (Test-Path $dataFolder) {
    Write-Host "Uploading local data backups to Cloud Storage..."
    gsutil -m cp "$dataFolder\*.json" "$bucket/data/" | Out-Null
    Write-Host "✅ Backup upload complete."
} else {
    Write-Host "⚠️  No data folder found. Skipping backup upload."
}

# ---- STEP 5: Deploy to Cloud Run ----
Write-Host "Deploying service to Cloud Run..."
gcloud run deploy $projectName `
    --source . `
    --region $region `
    --platform managed `
    --allow-unauthenticated `
    --quiet

if ($LASTEXITCODE -ne 0) {
    Write-Host "❌ Deployment failed. Exiting." -ForegroundColor Red
    exit 1
}

# ---- STEP 6: Verify Deployment ----
$serviceUrl = gcloud run services describe $projectName --region=$region --format="value(status.url)"
Write-Host ""
Write-Host "========================================================="
Write-Host "✅ Deployment Complete!"
Write-Host "🌐 Service URL: $serviceUrl"
Write-Host "========================================================="
Write-Host ""

# ---- STEP 7: Post-Deployment Data Sync ----
Write-Host "Re-uploading latest local data to GCS for persistence..."
gsutil -m cp "$dataFolder\*.json" "$bucket/data/" | Out-Null
Write-Host "✅ Data synchronization finished."

Write-Host ""
Write-Host "---------------------------------------------------------"
Write-Host "Learning Portal deployment successful!"
Write-Host "Open in browser: $serviceUrl"
Write-Host "---------------------------------------------------------"
