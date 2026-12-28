#!/bin/bash
# The whole life of a server on a throw-away machine (docs/SERVER.md §6). Never run it on a server with real records.
set -euo pipefail
[ "${CI:-}" = true ] || { echo "Only for the throw-away machine of the tests."; exit 1; }
cd "$(dirname "$0")/../.."
export ERP_ROOT=/srv/erp ERP_IMAGES=erp-test VERSION=1 TLS_LINE="tls internal" CPUSET=0,1
W=$(mktemp -d); step() { printf '\n=== %s\n' "$*"; }
erp() {
  sudo env "PATH=$PATH" "ERP_ROOT=$ERP_ROOT" "ERP_IMAGES=$ERP_IMAGES" "VERSION=$VERSION" "TLS_LINE=$TLS_LINE" "CPUSET=$CPUSET" \
    "BACKUP_SETTINGS=${BACKUP_SETTINGS:-}" COMPOSE_PROGRESS=quiet deploy/erp "$@"
}
q() { sudo docker compose -p "erp-$1" exec -T db psql -XAtqU postgres -d erp -c "$2"; }
expect() { [ "$1" = "$2" ] || { echo "Expected '$2', found '$1'"; exit 1; }; }
rclone_image=rclone/rclone:1.69

step "A storage like the real one, and a key pair whose opening half stays outside"
command -v age-keygen >/dev/null || { sudo apt-get update -qq; sudo apt-get install -y -qq age; }
age-keygen -o "$W/opening.key" 2>/dev/null
sudo mkdir -p "$ERP_ROOT/gateway"; mkdir -p "$W/store/points" "$W/store/monthly"; chmod -R 777 "$W/store"
sudo docker run -d --name storage --network host -v "$W/store:/store" $rclone_image \
  serve s3 --addr 172.17.0.1:9000 --auth-key writer,only-for-this-test /store >/dev/null
cat > "$W/backup.env" <<END
STORE=store:points
MONTHLY_STORE=store:monthly
AGE_RECIPIENT=$(age-keygen -y "$W/opening.key")
RCLONE_CONFIG_STORE_TYPE=s3
RCLONE_CONFIG_STORE_PROVIDER=Other
RCLONE_CONFIG_STORE_ENDPOINT=http://172.17.0.1:9000
RCLONE_CONFIG_STORE_ACCESS_KEY_ID=writer
RCLONE_CONFIG_STORE_SECRET_ACCESS_KEY=only-for-this-test
RCLONE_CONFIG_STORE_FORCE_PATH_STYLE=true
END
export BACKUP_SETTINGS=$W/backup.env

step "Two instances"
echo "127.0.0.1 main.test second.test" | sudo tee -a /etc/hosts >/dev/null
erp gateway
erp new main main.test > "$W/main.txt"; erp new second second.test B > "$W/second.txt"
grep -c "password:" "$W/main.txt"
sudo docker cp erp-gateway:/data/caddy/pki/authorities/local/root.crt "$W/ca.crt"; sudo chmod 644 "$W/ca.crt"
export LOAD_CA=$W/ca.crt PYTHONPATH=backend

step "What the internet sees"
curl -sS --cacert "$W/ca.crt" https://main.test/api/health; echo
curl -sSI --cacert "$W/ca.crt" https://main.test/ | tee "$W/head"
for h in strict-transport-security content-security-policy x-content-type-options; do grep -qi "^$h" "$W/head"; done
for p in /docs /redoc /openapi.json /api/openapi.json; do
  curl -sS --cacert "$W/ca.crt" "https://main.test$p" | grep -qi "swagger\|\"openapi\"" && { echo "$p is open"; exit 1; } || true
done
expect "$(curl -sS -o /dev/null -w '%{http_code}' --cacert "$W/ca.crt" https://main.test/sales/1)" 200          # a page of the screens
expect "$(curl -sS -o /dev/null -w '%{http_code}' --cacert "$W/ca.crt" https://main.test/api/nothing)" 404
expect "$(curl -sS -o /dev/null -w '%{http_code}' --cacert "$W/ca.crt" -X POST -H 'X-Forwarded-For: 127.0.0.1' -H 'X-Render-Ticket: x' https://main.test/api/whatsapp/render)" 404
expect "$(sudo ss -ltnH | awk '{print $4}' | grep -cE ':(5432|8000)$' || true)" 0

step "The ERP's own user cannot change a table"
trigger=$(q main "SELECT tgname || ' ON ' || tgrelid::regclass FROM pg_trigger WHERE NOT tgisinternal ORDER BY 1 LIMIT 1")
[ -n "$trigger" ]
for s in "CREATE TABLE x(a int)" "DROP TRIGGER $trigger" "ALTER TABLE sales DROP COLUMN id" "TRUNCATE audit_logs" "UPDATE alembic_version SET version_num = 'x'"; do
  if q main "SET ROLE erp_app; $s" >/dev/null 2>&1; then echo "Allowed: $s"; exit 1; fi
done

step "First login of the Admin, second step, a login for the counter"
python deploy/load/first_login.py https://main.test "$W/main.txt" > "$W/main.login"
python deploy/load/first_login.py https://second.test "$W/second.txt" https://main.test > "$W/second.login"

step "Records"
# Only here: the made-up records are written past the ERP, so the database gets an address for a moment.
for i in main second; do
  set -a; . "$W/$i.login"; set +a
  ip=$(sudo docker inspect -f '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "erp-$i-db-1")
  export DATABASE_URL="postgresql+asyncpg://postgres:$(sudo cat $ERP_ROOT/$i/secrets/db_admin)@$ip:5432/erp"
  python deploy/load/load.py base "https://$i.test"
  python deploy/load/fill.py 20000 | sort -rn | head -12
  unset DATABASE_URL
done

step "A nightly copy, tested; a file; a point"
time sudo docker compose -p erp-main exec -T backup erp-backup night
sudo docker compose -p erp-main exec -T backup erp-backup month
erp check main

step "Load, while a copy is made and tested"
(sleep 30; sudo docker compose -p erp-main exec -T backup erp-backup night > "$W/night.txt" 2>&1 || true) &
(sleep 100; sudo docker stats --no-stream --format 'table {{.Name}}\t{{.CPUPerc}}' > "$W/busy.txt") &
set -a; . "$W/main.login"; set +a
sudo docker exec erp-main-db-1 psql -qU postgres -c 'CREATE EXTENSION pg_stat_statements'
python deploy/load/load.py work https://main.test https://second.test 120 | tee "$W/load.txt" || echo "LIMIT MISSED" >> "$W/load.txt"
wait; cat "$W/night.txt" "$W/busy.txt"
sudo docker exec erp-main-db-1 psql -XU postgres -c "SELECT calls, round(total_exec_time) AS ms, round(mean_exec_time) AS each, round(total_plan_time) AS plan,
  left(regexp_replace(query, '\s+', ' ', 'g'), 60) AS starts, right(regexp_replace(query, '\s+', ' ', 'g'), 90) AS ends
  FROM pg_stat_statements ORDER BY total_exec_time DESC LIMIT 14"
sudo docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.CPUPerc}}'

step "Main is lost completely and comes back; Second keeps working"
sudo docker compose -p erp-main exec -T backup erp-backup point
sudo docker compose -p erp-main exec -T backup erp-backup totals > "$W/before.json"
sudo docker compose -p erp-main down --volumes >/dev/null 2>&1
expect "$(curl -sS -o /dev/null -w '%{http_code}' --cacert "$W/ca.crt" https://second.test/api/health)" 200
time erp restore main "$W/opening.key"
sudo docker compose -p erp-main exec -T backup erp-backup totals > "$W/after.json"
python deploy/backup/backup.py compare "$W/before.json" "$W/after.json"
expect "$(q main 'SELECT count(*) > 24000 FROM sales')" t
if erp restore second "$W/opening.key" >/dev/null 2>&1; then echo "A recovery wrote over a database"; exit 1; fi

step "An update, and one that fails and is undone"
for _ in $(seq 90); do sudo docker compose -p erp-main exec -T backup test -s /state/tested.json && break; sleep 2; done
erp check main
for x in erp-test erp-test-database; do docker tag $x:1 $x:2; done
erp update main 2
printf 'FROM erp-test:1\nCMD ["false"]\n' | docker build -q -t erp-test:3 - ; docker tag erp-test-database:1 erp-test-database:3
if erp update main 3; then echo "A broken version was accepted"; exit 1; fi
expect "$(sudo sed -n 's/^ERP_IMAGE=//p' $ERP_ROOT/main/instance.env)" erp-test:2
expect "$(curl -sS -o /dev/null -w '%{http_code}' --cacert "$W/ca.crt" https://main.test/api/health)" 200
sudo docker compose -p erp-main exec -T backup erp-backup totals > "$W/undone.json"
python deploy/backup/backup.py compare "$W/before.json" "$W/undone.json"

step "The emergency command"
erp reset-admin main admin | grep -q "New password of admin"

if grep -q "LIMIT MISSED" "$W/load.txt"; then echo "Everything works, but a speed limit was missed."; exit 1; fi
echo "Everything was rehearsed."
