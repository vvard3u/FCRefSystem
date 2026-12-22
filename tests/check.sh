#!/usr/bin/env bash
# Run from Maven's verify phase or directly against an existing JAR.
set -eo pipefail
cd "$(dirname "$0")/.."

env_dir="$HOME/.local/share/fcref"
if [[ -f "$env_dir/env.sh" ]]; then
    source "$env_dir/env.sh"
fi

case ${1:-system} in
    system)
        npm --prefix frontend run lint
        set -- -m unittest discover -s tests/system -p 'test_*.py' -v
        ;;
    show)
        set -- -m unittest -v test_browser.BrowserTests.test_cfg01_to_05_ui01_to_03 \
            test_delivery.LiveTests.test_e2e01_to_05_success_retry_rejection_and_history \
            test_contract.ContractTests.test_rec04_vote_and_session_survive_restart
        ;;
    model|delivery|browser|contract) set -- -m unittest -v "test_$1" ;;
    recovery) set -- -m unittest -v -k test_rec test_delivery test_contract ;;
    deadline) set -- -m unittest -v deadline ;;
    capacity) exec python tests/system/test_capacity.py ;;
    volume) set -- tests/system/volume.py ;;
    smoke|perf) set -- tests/system/load.py "$1" ;;
    stress) set -- tests/system/load.py stress --maximum 40 ;;
    *)
        echo "Группы: show, system, model, delivery, browser, contract, recovery, capacity, deadline, volume, smoke, perf, stress" >&2
        exit 2
        ;;
esac

if [[ -f "$env_dir/test.env" ]]; then
    source "$env_dir/test.env"
    docker start fcref-plan-pg >/dev/null
fi
if [[ ${PGPORT:-} != 55432 ]]; then
    echo "Для тестов нужен отдельный PostgreSQL 16 на порту 55432. См. tests/README.md." >&2
    exit 1
fi
export PGHOST=127.0.0.1 PGHOSTADDR=127.0.0.1
for i in {1..30}; do
    if pg_isready -q -t 1 -d postgres; then
        break
    fi
    sleep 1
done
pg_isready -d postgres
pg_dump --version
pg_restore --version
PYTHONPATH=tests/system exec python "$@"
