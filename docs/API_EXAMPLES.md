# API examples (bash, needs curl, jq, openssl)

```bash
B=http://localhost:8000
A=$(curl -s $B/api/eval/actors -H 'Content-Type: application/json' -d '{"riders":2,"restaurants":1,"customers":1,"near":{"lat":13.0827,"lng":80.2707},"rider_capacity":2}')
CT=$(echo $A | jq -r .customers[0].token); ST=$(echo $A | jq -r .restaurants[0].token)
SID=$(echo $A | jq -r .restaurants[0].id)

OID=$(curl -s $B/api/orders -H "Authorization: Bearer $CT" -H "Idempotency-Key: demo-1" -H 'Content-Type: application/json' \
  -d '{"restaurant_id":"'$SID'","items":[{"name":"Dosa","quantity":2,"price":125}],"delivery_address":"Anna Salai","delivery_latitude":13.09,"delivery_longitude":80.28}' | jq -r .id)

# pay (keep BODY byte-for-byte the same when signing and sending)
BODY='{"id":"evt_demo_1","type":"payment.succeeded","data":{"order_id":"'$OID'","amount":250}}'
T=$(date +%s)
SIG=$(printf '%s.%s' "$T" "$BODY" | openssl dgst -sha256 -hmac whsec_aiopen_r2_test | awk '{print $NF}')
curl -s $B/api/payments/webhook -H "X-Signature: t=$T,v1=$SIG" -d "$BODY"

curl -s $B/api/orders/$OID/status -H "Authorization: Bearer $ST" -H 'Content-Type: application/json' -d '{"status":"READY"}'

# offers: try each rider; the nearest one has it
for i in 0 1; do
  RID=$(echo $A | jq -r .riders[$i].id); RT=$(echo $A | jq -r .riders[$i].token)
  OFF=$(curl -s $B/api/riders/$RID/offers -H "Authorization: Bearer $RT" | jq -r '.offers[0].offer_id // empty')
  [ -n "$OFF" ] && break
done
curl -s -X POST $B/api/riders/$RID/offers/$OFF/accept -H "Authorization: Bearer $RT"

curl -N $B/api/orders/$OID/track -H "Authorization: Bearer $CT"      # second terminal
curl -s $B/api/riders/$RID/location -H "Authorization: Bearer $RT" -H 'Content-Type: application/json' \
  -d '{"latitude":13.085,"longitude":80.272,"timestamp":"'$(date -u +%FT%TZ)'"}'
curl -s $B/api/support/ask -H "Authorization: Bearer $CT" -H 'Content-Type: application/json' \
  -d '{"question":"Where is my order?","order_id":"'$OID'"}'
```

Errors always look like:
```json
{"error": {"code": "ILLEGAL_TRANSITION", "message": "Cannot go from PLACED to READY", "details": null}}
```
