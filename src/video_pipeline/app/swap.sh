#!/bin/sh
# Replaces the app once it has quit, starts the new one and puts the old one back if it does not come up.
# Every value arrives as an argument: nothing is pasted into this file. Folders are exchanged by renaming on the
# same volume, so a complete app exists at every moment.
#
# $1 pid of the running app    $2 the app            $3 the app to install     $4 kept previous version
# $5 where the old one waits   $6 start marker       $7 status file            $8 log
# $9 seconds to wait for exit  ${10} seconds to wait for the marker            ${11} settings backup ("" = keep)
# ${12} app support folder     ${13} command that opens an app
pid=$1 app=$2 new=$3 keep=$4 aside=$5 marker=$6 status=$7 log=$8
exit_wait=$9 start_wait=${10} backup=${11} support=${12} opener=${13}

say() { echo "$(date '+%Y-%m-%d %H:%M:%S') $1" >>"$log"; }
done_with() { echo "$1" >"$status.tmp" && mv -f "$status.tmp" "$status"; say "$1"; }

say "attente de la fermeture (processus $pid)"
i=0
while kill -0 "$pid" 2>/dev/null; do
  i=$((i + 1))
  if [ "$i" -gt "$exit_wait" ]; then
    done_with aborted
    exit 1
  fi
  sleep 1
done

rm -rf "$aside"
if ! mv "$app" "$aside" 2>>"$log"; then
  done_with refused
  "$opener" "$app" >>"$log" 2>&1
  exit 1
fi
if ! mv "$new" "$app" 2>>"$log"; then
  mv "$aside" "$app" 2>>"$log"
  done_with refused
  "$opener" "$app" >>"$log" 2>&1
  exit 1
fi

# Processes are found by name, never by path: ps writes accented paths as escapes under the C locale.
running() { pgrep -x "Video Generator" 2>/dev/null; }
before=" $(running | tr '\n' ' ') "

say "ouverture de la nouvelle version"
"$opener" "$app" >>"$log" 2>&1
i=0
while [ ! -f "$marker" ] && [ "$i" -lt "$start_wait" ]; do
  i=$((i + 1))
  sleep 1
done

if [ -f "$marker" ]; then
  # The version kept from the update before is only replaced now that this one has started.
  rm -rf "$keep"
  if [ -n "$backup" ]; then mv "$aside" "$keep" 2>>"$log"; else rm -rf "$aside"; fi
  done_with ok
  exit 0
fi

say "pas de démarrage en $start_wait s : retour à la version précédente"
# Only those that appeared with the new version.
for child in $(running); do
  case "$before" in *" $child "*) continue ;; esac
  kill "$child" 2>/dev/null
  sleep 2
  kill -9 "$child" 2>/dev/null
done
failed="$app.echec"
rm -rf "$failed"
if mv "$app" "$failed" 2>>"$log" && mv "$aside" "$app" 2>>"$log"; then
  rm -rf "$failed"
  if [ -n "$backup" ]; then
    for name in settings.json app.json; do
      if [ -f "$backup/$name" ]; then cp -f "$backup/$name" "$support/$name"; fi
    done
  fi
  done_with rolled_back
else
  done_with refused
fi
"$opener" "$app" >>"$log" 2>&1
exit 1
