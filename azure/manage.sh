#!/usr/bin/env bash
# Look after the server from Azure Cloud Shell:
#   bash azure/manage.sh status     is it collecting, and how much is there?
#   bash azure/manage.sh logs       the last 40 log lines
#   bash azure/manage.sh export     push finished days to GitHub now
#   bash azure/manage.sh update     fetch new code from GitHub and restart
#   bash azure/manage.sh stop       pause (the server stops costing compute time)
#   bash azure/manage.sh start      continue after a pause
#   bash azure/manage.sh delete     remove everything from Azure
set -uo pipefail
RG=hub-monitor; VM=hub-collector; AS="sudo -u azureuser bash -c"; H=/home/azureuser/hub
run() { az vm run-command invoke -g $RG -n $VM --command-id RunShellScript --scripts "$1" --query "value[0].message" -o tsv; }
case "${1:-status}" in
  status) run "$AS 'python3 $H/collector/collector.py status'; systemctl list-timers hub-nightly.timer --no-pager | head -2; df -h / | tail -1" ;;
  logs)   run "journalctl -u hub-collector -u hub-nightly -n 40 --no-pager -o cat" ;;
  export) run "$AS 'bash $H/azure/nightly.sh' 2>&1" ;;
  update) run "$AS 'cd $H && git pull -q --rebase' 2>&1; systemctl restart hub-collector; systemctl is-active hub-collector" ;;
  stop)   az vm deallocate -g $RG -n $VM -o none && echo "Paused. Nothing is collected until you run: start" ;;
  start)  az vm start -g $RG -n $VM -o none && echo "Running again." ;;
  delete) echo "This deletes the server and its database for good. Days already on GitHub stay there."
          read -rp "Type DELETE to continue: " a; [ "$a" = DELETE ] && az group delete -n $RG --yes --no-wait && echo "Being removed." ;;
  *)      sed -n '2,10p' "$0" ;;
esac
