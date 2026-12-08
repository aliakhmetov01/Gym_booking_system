"""Admin session editing: the Update part of CRUD."""

import unittest
from datetime import timedelta
from unittest import mock

from tests._base import BaseBackendTestCase, db
from api.index import app


class SessionEditTests(BaseBackendTestCase):
    def edit(self, session, **changes):
        fields = {k: session[k] for k in
                  ("title", "trainer", "session_date", "session_time", "capacity", "category")}
        fields.update(changes)
        return db.update_session(session["id"], **fields)

    def test_edit_changes_every_field_but_the_code(self):
        s = self.create_upcoming_session("SES-601", capacity=5)
        new_date = (db._now() + timedelta(days=4)).strftime("%Y-%m-%d")
        res = self.edit(s, title="New title", trainer="New coach", session_date=new_date,
                        session_time="19:30", capacity=9, category="Boxing")
        self.assertTrue(res["success"], res)
        after = db.get_session_by_id(s["id"])
        self.assertEqual(
            (after["session_code"], after["title"], after["trainer"], after["session_date"],
             after["session_time"], after["capacity"], after["category"]),
            ("SES-601", "New title", "New coach", new_date, "19:30", 9, "Boxing"))

    def test_capacity_cannot_drop_below_booked_members(self):
        s = self.create_upcoming_session("SES-602", capacity=3)
        for n in range(2):
            uid = self.register_member(f"Member {n}", f"edit{n}@gym.kz")
            self.assertTrue(db.create_booking(s["id"], uid)["success"])
        res = self.edit(s, capacity=1)
        self.assertFalse(res["success"])
        self.assertIn("(2)", res["error"])
        self.assertTrue(self.edit(s, capacity=2)["success"])

    def test_extra_capacity_goes_to_the_waitlist_in_order(self):
        s = self.create_upcoming_session("SES-603", capacity=1)
        first = self.register_member("First", "wl1@gym.kz")
        db.create_booking(s["id"], first)
        queue = [self.register_member(f"Queued {n}", f"wlq{n}@gym.kz") for n in range(3)]
        for uid in queue:
            self.assertTrue(db.join_waitlist(s["id"], uid)["success"])
        res = self.edit(s, capacity=3)
        self.assertTrue(res["success"], res)
        self.assertIn("Booked from the waitlist: 2", res["message"])
        self.assertEqual(db.get_session_by_id(s["id"])["booked_count"], 3)
        self.assertEqual([bool(db.get_user_bookings(u)) for u in queue], [True, True, False])

    def test_started_class_and_past_time_are_refused(self):
        s = self.create_upcoming_session("SES-604")
        past = (db._now() - timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertIn("already passed", self.edit(s, session_date=past)["error"])
        with mock.patch.object(db, "_now", return_value=db._now() + timedelta(days=3)):
            self.assertIn("already started", self.edit(s, title="Too late")["error"])

    def test_bad_input_is_refused(self):
        s = self.create_upcoming_session("SES-605")
        for changes in ({"title": " "}, {"session_time": "25:00"}, {"session_date": "soon"},
                        {"capacity": 0}, {"capacity": "many"}, {"capacity": None}):
            self.assertFalse(self.edit(s, **changes)["success"], changes)
        self.assertFalse(db.update_session(99999, "T", "C", s["session_date"], "10:00", 5)["success"])

    def test_route_is_admin_only(self):
        s = self.create_upcoming_session("SES-606")
        client = app.test_client()
        body = {"title": "Edited", "trainer": "Coach", "session_date": s["session_date"],
                "session_time": "11:00", "capacity": 7, "category": "Boxing"}
        url = f"/api/sessions/{s['id']}/update"
        self.assertEqual(client.post(url, json=body).status_code, 401)
        member = client.post("/api/auth/register", json={
            "full_name": "Member", "email": "m606@gym.kz", "phone": "+7 701 000 0000",
            "password": "secret123"}).get_json()["data"]["token"]
        resp = client.post(url, json=body, headers={"Authorization": f"Bearer {member}"})
        self.assertEqual(resp.status_code, 403)
        conn = db._sqlite_get_conn()
        conn.execute("UPDATE users SET role = 'admin' WHERE email = 'm606@gym.kz'")
        conn.commit()
        conn.close()
        resp = client.post(url, json=body, headers={"Authorization": f"Bearer {member}"})
        self.assertEqual(resp.status_code, 200, resp.get_json())
        self.assertEqual(db.get_session_by_id(s["id"])["title"], "Edited")


class SessionResumeTests(BaseBackendTestCase):
    def finished_session(self, code):
        s = self.create_upcoming_session(code)
        date_str = (db._now() - timedelta(days=1)).strftime("%Y-%m-%d")
        conn = db._sqlite_get_conn()
        conn.execute("UPDATE sessions SET session_date = ? WHERE id = ?", (date_str, s["id"]))
        conn.commit()
        conn.close()
        return s

    def test_resume_on_a_chosen_date(self):
        s = self.finished_session("SES-611")
        day = (db._now() + timedelta(days=5)).strftime("%Y-%m-%d")
        res = db.resume_session(s["id"], "18:30", day)
        self.assertTrue(res["success"], res)
        self.assertIn(f"resumed for {day} at 18:30", res["message"])
        after = db.get_session_by_id(res["session_id"])
        self.assertEqual((after["session_date"], after["session_time"], after["booked_count"]), (day, "18:30", 0))

    def test_without_a_date_it_is_resumed_today(self):
        s = self.finished_session("SES-612")
        noon = db._now().replace(hour=12, minute=0)
        with mock.patch.object(db, "_now", return_value=noon):
            res = db.resume_session(s["id"], "18:30")
            self.assertIn("resumed for today", res["message"])
            self.assertEqual(db.get_session_by_id(s["id"])["session_date"], noon.strftime("%Y-%m-%d"))

    def test_past_or_invalid_date_is_refused(self):
        s = self.finished_session("SES-613")
        past = (db._now() - timedelta(days=1)).strftime("%Y-%m-%d")
        self.assertIn("already passed", db.resume_session(s["id"], "23:59", past)["error"])
        self.assertIn("Invalid date", db.resume_session(s["id"], "18:30", "soon")["error"])


if __name__ == "__main__":
    unittest.main()
