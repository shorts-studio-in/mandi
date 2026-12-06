#!/usr/bin/env bash
# One-time setup on the Oracle server (India IP, which data.gov.in accepts).
# Run:  curl -s https://raw.githubusercontent.com/shorts-studio-in/mandi/main/server/setup.sh | bash
set -euo pipefail
trap 'echo "Setup stopped at line $LINENO. Send this to Claude."' ERR
DIR="$HOME/mandi"
[ -d "$DIR/.git" ] || git clone -q https://github.com/shorts-studio-in/mandi "$DIR"
cd "$DIR"

# Deploy key: lets this server push only to the mandi repo.
mkdir -p ~/.ssh && chmod 700 ~/.ssh
[ -f ~/.ssh/mandi_deploy ] || ssh-keygen -q -t ed25519 -N "" -C "oracle-mandi-fetch" -f ~/.ssh/mandi_deploy
grep -q "Host github-mandi" ~/.ssh/config 2>/dev/null || cat >> ~/.ssh/config <<CFG
Host github-mandi
  HostName github.com
  User git
  IdentityFile ~/.ssh/mandi_deploy
  IdentitiesOnly yes
CFG
chmod 600 ~/.ssh/config
ssh-keyscan -q github.com >> ~/.ssh/known_hosts 2>/dev/null || true
git remote set-url --push origin git@github-mandi:shorts-studio-in/mandi.git
git config user.name "Mandi bot (Oracle)"
git config user.email "actions@users.noreply.github.com"

# Key file for data.gov.in (you type the key in; never share it).
[ -f "$HOME/mandi.env" ] || { echo "DATAGOV_KEY=" > "$HOME/mandi.env"; }
chmod 600 "$HOME/mandi.env"

# Twice a day, India time: 19:10 and 08:10.
( crontab -l 2>/dev/null | grep -v mandi/server/fetch.sh || true; echo "10 19,8 * * * bash $DIR/server/fetch.sh >> $HOME/mandi-fetch.log 2>&1" ) | crontab -

echo
echo "Setup done. Two things left:"
echo "1. nano ~/mandi.env   -> put your data.gov.in key after DATAGOV_KEY="
echo "2. Add this PUBLIC key in GitHub: repo shorts-studio-in/mandi -> Settings -> Deploy keys -> Add deploy key,"
echo "   title 'Oracle server', tick 'Allow write access':"
echo
cat ~/.ssh/mandi_deploy.pub
echo
echo "Then test once:  bash ~/mandi/server/fetch.sh"
