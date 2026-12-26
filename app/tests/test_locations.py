from datetime import timedelta

from app.database import SessionLocal, utcnow
from app.models import Rider
from app.services import location_service


def test_validation_nearby_and_offline(world):
    a = world.actors(riders=1)
    rider = a["riders"][0]
    url = f"/api/riders/{rider['id']}/location"
    body = {"latitude": 99, "longitude": 80, "timestamp": utcnow().isoformat()}
    assert world.client.post(url, json=body, headers=world.auth(rider)).status_code == 422
    body["latitude"] = 13.0827
    assert world.client.post(url, json=body, headers=world.auth(rider)).status_code == 200
    assert location_service.nearby(13.0827, 80, 5)[0][0] == rider["id"]
    with SessionLocal() as db:
        db.get(Rider, rider["id"]).last_seen = utcnow() - timedelta(seconds=61)
        db.commit()
        assert location_service.mark_offline(db) == 1
    assert location_service.nearby(13.0827, 80, 5) == []
