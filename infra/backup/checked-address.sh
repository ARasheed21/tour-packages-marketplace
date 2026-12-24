# shellcheck shell=bash
# Sourced by backup.sh and restore.sh.

# The database address, with the server's certificate and name checked, unless it is on this
# machine. `sslmode=require` only encrypts: whoever can redirect the connection gets the password.
# The last value of an option counts, so this also replaces what the address says. Where the
# programs can't find the system's certificates, PGSSLROOTCERT can name a file with them.
checked_address() {
  local url="$1" rest host
  rest="${url#*://}"
  rest="${rest%%[/?]*}"
  host="${rest##*@}"
  # Only plain addresses: other forms could name a server that this does not see.
  if [[ "$url" != postgres://* && "$url" != postgresql://* ]] || [[ "$url" =~ [?\&]host(addr)?= ]]; then
    echo "Write the database address as postgresql://name:password@host/database" >&2
    return 1
  fi
  case "$host" in
    localhost | localhost:* | 127.0.0.1 | 127.0.0.1:*) printf '%s' "$url" ;;
    *)
      local sign='?'
      [[ "$url" == *\?* ]] && sign='&'
      printf '%s%ssslmode=verify-full&sslrootcert=%s' "$url" "$sign" "${PGSSLROOTCERT:-system}"
      ;;
  esac
}
