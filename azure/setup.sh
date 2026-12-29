#!/usr/bin/env bash
# Creates the collector server on Azure. Run it once in Azure Cloud Shell (Bash):
#     bash azure/setup.sh
# It checks your DB key first, creates the smallest suitable server, installs the collector,
# connects it to your GitHub repository and closes the server to the outside again.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
RG=hub-monitor; VM=hub-collector; ADMIN=azureuser
say()  { printf '\n\033[1m%s\033[0m\n' "$*"; }
die()  { printf '\n\033[1;31m%s\033[0m\n' "$*"; exit 1; }

command -v az >/dev/null || die "Run this in Azure Cloud Shell (shell.azure.com, Bash), not on your Mac."
REPO_URL=$(git config --get remote.origin.url)
SLUG=$(sed -E 's#(https://github.com/|git@github.com:)##; s#\.git$##' <<<"$REPO_URL")
[[ "$SLUG" == */* ]] || die "This folder is not a GitHub repository. Clone your repository first."
say "Repository: $SLUG"

say "Step 1 of 5: your DB API key"
read -rp  "  Client ID: " CID
read -rsp "  API key (stays hidden while you paste): " KEY; echo
DB_CLIENT_ID="$CID" DB_API_KEY="$KEY" python3 collector/collector.py verify \
  || die "Nothing was created. Check the key and that your DB app is subscribed to 'Timetables'."

say "Step 2 of 5: creating the server (3 to 5 minutes)"
az group create -n $RG -l germanywestcentral -o none || die "Could not create the resource group. Is your student subscription active?"
if az vm show -g $RG -n $VM -o none 2>/dev/null; then
  echo "  The server already exists, so this continues with it. Nothing is deleted."
  az vm start -g $RG -n $VM -o none
  [ -f ~/.ssh/id_rsa ] || ssh-keygen -q -t rsa -b 4096 -N '' -f ~/.ssh/id_rsa
  az vm user update -g $RG -n $VM --username $ADMIN --ssh-key-value ~/.ssh/id_rsa.pub -o none
  az network nsg rule create -g $RG --nsg-name ${VM}NSG -n default-allow-ssh --priority 1000 \
     --destination-port-ranges 22 --protocol Tcp --access Allow -o none
  IP=$(az vm show -d -g $RG -n $VM --query publicIps -o tsv)
else
  IP=""
  for REGION in germanywestcentral westeurope northeurope swedencentral polandcentral francecentral switzerlandnorth italynorth spaincentral norwayeast austriaeast; do
    for SIZE in Standard_B2ats_v2 Standard_B1s; do
      printf '  trying %s in %s ... ' "$SIZE" "$REGION"
      if az vm create -g $RG -n $VM -l "$REGION" --size $SIZE --image Ubuntu2404 --admin-username $ADMIN \
           --generate-ssh-keys --public-ip-sku Standard --os-disk-size-gb 64 --storage-sku Premium_LRS \
           -o none 2>/tmp/az_error; then
        echo ok; IP=$(az vm show -d -g $RG -n $VM --query publicIps -o tsv); break 2
      fi
      echo "not available"
      # remove leftovers of the failed attempt so the next region starts clean
      az resource list -g $RG --query "[].id" -o tsv | xargs -r az resource delete --ids -o none 2>/dev/null
    done
  done
fi
[[ -n "$IP" ]] || { tail -5 /tmp/az_error; die "No region offered a small server. The message above says why. Hetzner is the backup, see SETUP.md."; }

say "Step 3 of 5: installing the collector"
OPT="-o StrictHostKeyChecking=accept-new -o ConnectTimeout=10"
SSH="ssh -n $OPT $ADMIN@$IP"
for _ in $(seq 30); do $SSH true 2>/dev/null && break; sleep 6; done
$SSH true || die "The server does not answer yet. Run this script again in two minutes, it continues here."
$SSH "sudo apt-get update -qq && sudo apt-get install -y -qq git python3 tzdata >/dev/null
      [ -d hub ] || git clone -q https://github.com/$SLUG.git hub" || die "Could not copy the code. Is the repository public?"
printf 'DB_CLIENT_ID=%s\nDB_API_KEY=%s\n' "$CID" "$KEY" | ssh $OPT "$ADMIN@$IP" "umask 077; cat > hub/collector/.env" \
  || die "Could not store the key on the server."
$SSH "bash hub/azure/on_server.sh $SLUG" || die "Installation failed, see above."

say "Step 4 of 5: let the server save its data to GitHub"
echo "  Copy this whole line:"; echo
$SSH "cat ~/.ssh/id_ed25519.pub"; echo
echo "  1. Open  https://github.com/$SLUG/settings/keys/new"
echo "  2. Title: hub-collector. Paste the line. Tick 'Allow write access'. Press 'Add key'."
while read -rp "  Press Enter when done " _; do
  $SSH "cd hub && git push --dry-run -q origin HEAD" 2>/dev/null && { echo "  GitHub accepts the server."; break; }
  echo "  Not yet. Check that 'Allow write access' is ticked and that the whole line was pasted."
done

say "Step 5 of 5: closing the door"
az network nsg rule delete -g $RG --nsg-name ${VM}NSG -n default-allow-ssh -o none 2>/dev/null \
  && echo "  The server no longer accepts connections from outside. Manage it with azure/manage.sh."
say "Done. The collector is running. Check it in 10 minutes with:  bash azure/manage.sh status"
