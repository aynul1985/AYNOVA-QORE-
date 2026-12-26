#!/data/data/com.termux/files/usr/bin/bash
set -euo pipefail

APP_DIR="$HOME/AYNOVA-QORE"
REPO="https://github.com/aynul1985/AYNOVA-QORE-.git"

echo "=== AYNOVA ERP V29 setup ==="
pkg update -y
pkg install -y python git

if [ -d "$APP_DIR/.git" ]; then
  cd "$APP_DIR"
  git pull --ff-only
else
  git clone "$REPO" "$APP_DIR"
  cd "$APP_DIR"
fi

python -m pip install --upgrade pip
python -m pip install -r requirements.txt

echo
echo "AYNOVA V29 is ready."
echo "Starting local server at http://127.0.0.1:5000"
echo "Keep Termux running while using the ERP app."
echo "On first launch, create your administrator account at the setup screen."
echo "Use a strong password and keep it private."
echo
python app.py
