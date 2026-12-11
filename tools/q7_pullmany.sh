#!/bin/sh
# Pull several robot files, one read per call. Usage: q7_pullmany.sh PATH...
# Prints sizes only. Files land in ~/.config/roborock-q7b/pulls/ (0600).
BASE="$HOME/.config/roborock-q7b"
for p in "$@"; do
  name=$(printf '%s' "$p" | sed 's#^/##; s#/#_#g')
  printf '== %s\n' "$p"
  "$BASE/venv/bin/python" -I "$BASE/tools/q7_mqtt.py" pull service.upload_record_by_url "{\"url\": \"$p\"}" --name "$name" --settle 2 --timeout 15 2>&1 | grep -E "^(messages|rpc reply|frame|no map)" | cut -c1-200
done
