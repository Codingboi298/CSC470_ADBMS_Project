#!/bin/sh
# CRLP commands for macOS and Linux. Run from any folder as: ./crlp.sh <command>
cd "$(dirname "$0")" || exit 1

fail() {
    echo "$1" >&2
    exit 1
}

need_docker() {
    command -v docker >/dev/null || fail "Docker was not found. Install Docker, then try again."
    docker version >/dev/null 2>&1 || fail "Docker is not running. Start it, then try again."
}

# Creates .env with random passwords, or adds settings that an older .env does not have yet
update_env() {
    first=no
    [ -f .env ] || { first=yes; ( umask 077; : > .env ); }
    [ -z "$(tail -c 1 .env)" ] || echo >> .env
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in
            [A-Z]*=*) grep -q "^${line%%=*}=" .env && continue ;;
            *) [ $first = yes ] || continue ;;
        esac
        case "$line" in
            *=change-me) line="${line%%=*}=$(od -An -N16 -tx1 /dev/urandom | tr -d ' \n')" ;;
        esac
        printf '%s\n' "$line" >> .env
    done < .env.example
}

# Data from another copy of this project has other passwords than the ones this folder would create
check_other_copy() {
    [ -f .env ] || [ "$1" = reset ] && return
    [ -z "$(docker volume ls --quiet --filter label=com.docker.compose.project=crlp)" ] && return
    fail 'This computer already has CRLP data, loaded from another folder.
To keep that data, copy the .env file of that folder into this one.
To delete it and load everything again, run "./crlp.sh reset".'
}

prepare() {
    need_docker
    check_other_copy "$command"
    update_env
}

# A rebuild needs internet now and then. Without it, the images from the last start are used.
update_images() {
    docker compose build core_db setup api worker demo && return
    for image in crlp-core-db crlp-setup crlp-services; do
        [ -n "$(docker image ls --quiet $image)" ] || fail "The containers could not be built. The first start needs internet access. See the messages above."
    done
    echo "The containers could not be rebuilt, perhaps because there is no internet. Starting the version that was built before."
}

start_stack() {
    began=$(date +%s)
    update_images
    docker compose up --detach --no-build setup || fail "The databases did not start. See the messages above."
    id=$(docker compose ps --all --quiet setup)
    docker logs --follow --since "$(docker inspect --format '{{.State.StartedAt}}' "$id")" "$id"
    code=$(docker wait "$id")
    [ "$code" = 0 ] || fail 'Setup failed. Run "./crlp.sh logs setup" for the full output.'
    docker compose up --detach --no-build --wait --no-deps api worker demo || fail 'The services did not start. Run "./crlp.sh logs api" for details.'
    echo "CRLP is ready. Total time: $(($(date +%s) - began)) seconds."
}

command=${1:-help}
case "$command" in
    start) prepare; start_stack ;;
    stop) prepare; docker compose stop ;;
    status) prepare; docker compose ps --all ;;
    logs) prepare; shift; docker compose logs "$@" ;;
    verify) prepare; docker compose run --rm --no-deps setup python verify.py ;;
    test) prepare; shift; image=tests; case " $* " in *" web "*) image=webtests ;; esac; docker compose build --quiet $image || [ -n "$(docker image ls --quiet crlp-$image)" ] || fail "The test programs could not be built. The first test needs internet access."; docker compose run --rm $image "$@" ;;
    simulate) prepare; shift; docker compose run --rm --no-deps simulator "$@" ;;
    backup) prepare; docker compose exec -T -u postgres core_db backup.sh ;;
    reset)
        prepare
        if [ "$2" != "yes" ]; then
            printf 'This deletes all CRLP data and loads it again. Type yes to continue: '
            read -r answer
            [ "$answer" = yes ] || fail "Cancelled."
        fi
        docker compose down --volumes || fail "The old data could not be removed."
        start_stack
        ;;
    *)
        cat <<'TEXT'
Usage: ./crlp.sh <command>

  start          Start everything; the first run also creates and loads the data
  stop           Stop everything and keep the data
  status         Show each container and its health
  verify         Check the data in every database
  test [part]    Run the course tests, or one part (2 to 7, api, spoilage, story, drills, load, web), and save the logs
  simulate ...   Send sensor readings as a truck (--help lists the scenarios)
  backup         Back up the core database and start archiving its log
  logs [name]    Show logs, for one service or all of them
  reset [yes]    Delete all data and load it again
TEXT
        [ "$command" = help ] ;;
esac
