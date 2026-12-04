# source this:  . lab/zbx-env.sh   -> exports ZBX_URL/ZBX_USER/ZBX_PASSWORD for the lab (reads lab/.env)
_d="$(cd "$(dirname "${BASH_SOURCE[0]:-$0}")" && pwd)"
export ZBX_URL=http://localhost:8080 ZBX_USER=Admin
ZBX_PASSWORD="$(grep '^ZBX_ADMIN_NEW_PASSWORD=' "$_d/.env" | cut -d= -f2-)"; export ZBX_PASSWORD
