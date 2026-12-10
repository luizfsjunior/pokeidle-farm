#!/bin/sh
# Vigia do Tailscale na máquina do worker (deploy.md, seção 3c, passo 8).
#
# Por quê: em 04/12, 09/12 e 10/12 o worker ficou horas sem rede ("Temporary failure in name
# resolution" / ConnectTimeout) depois que o celular trocou de rede de madrugada. O processo
# seguiu vivo e voltou sozinho assim que o tailscaled foi reiniciado (reboot). Este vigia faz
# esse reinício sozinho.
#
# Roda a cada minuto (vigia-tailscale.timer). Testa a saída pela internet do celular; depois de
# FALHAS_MAX falhas seguidas, reinicia o tailscaled, no máximo uma vez a cada ESPERA_S segundos.
# Nunca mexe no exit node (`tailscale set --exit-node=` tiraria a trava de IP do caminho).
# Enquanto o tailscaled reinicia, a trava (killswitch) recusa o tráfego dos containers.
set -u

FALHAS_MAX=${FALHAS_MAX:-3}
ESPERA_S=${ESPERA_S:-600}
ESTADO=/run/vigia-tailscale
mkdir -p "$ESTADO"

ok() {
  # Só pela tailscale0 (o caminho dos containers): com o tailscaled fora, a máquina sairia pela
  # eth0 e o teste passaria sem o worker ter rede. Dois destinos, o segundo com DNS.
  curl -fsS -m 10 --interface tailscale0 -o /dev/null https://1.1.1.1/cdn-cgi/trace 2>/dev/null \
    || curl -fsS -m 10 --interface tailscale0 -o /dev/null https://www.google.com/generate_204 2>/dev/null
}

if ok; then
  [ -s "$ESTADO/falhas" ] && logger -t vigia-tailscale "rede de volta"
  : > "$ESTADO/falhas"
  exit 0
fi

falhas=$(( $(wc -c < "$ESTADO/falhas") + 1 ))
printf x >> "$ESTADO/falhas"
logger -t vigia-tailscale "sem rede pelo celular ($falhas/$FALHAS_MAX)"
[ "$falhas" -lt "$FALHAS_MAX" ] && exit 0

agora=$(date +%s)
ultimo=$(cat "$ESTADO/ultimo" 2>/dev/null || echo 0)
if [ $(( agora - ultimo )) -lt "$ESPERA_S" ]; then
  exit 0
fi
echo "$agora" > "$ESTADO/ultimo"
logger -t vigia-tailscale "reiniciando o tailscaled; status antes: $(tailscale status --peers=false 2>&1 | head -3 | tr '\n' ' ')"
systemctl restart tailscaled
