import asyncio
import unittest
from unittest.mock import AsyncMock, patch
import httpx
from owner_panel import ORIGIN, create_panel, desktop_auth


class DesktopTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.auth = AsyncMock(return_value=True)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(
            app=create_panel("unused", authenticate=self.auth)), base_url=ORIGIN,
            headers={"Origin": ORIGIN})
        self.addAsyncCleanup(self.client.aclose)

    async def pair(self):
        return await self.client.post("/pair-desktop", json={"pair": True})

    async def test_cancel_and_cooldown(self):
        self.auth.return_value = False
        self.assertEqual((await self.pair()).status_code, 403)
        blocked = await self.pair()
        self.assertEqual(blocked.status_code, 429)
        self.assertEqual(blocked.json()["reason"], "cooldown")
        self.assertTrue(1 <= blocked.json()["seconds"] <= 10)
        self.assertEqual((await self.client.get("/pending")).status_code, 403)
        self.auth.assert_awaited_once()

    async def test_origin_and_pin_disabled(self):
        self.assertTrue((await self.client.get("/pair-mode")).json()["desktop"])
        self.assertEqual((await self.client.post("/pair", json={"code":"unused"})).status_code, 403)
        self.client.headers["Origin"] = "http://127.0.0.1:8300"
        self.assertEqual((await self.pair()).status_code, 403)
        self.auth.assert_not_called()

    async def test_overlap_and_expiry(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def confirm():
            entered.set()
            await release.wait()
            return True
        self.auth.side_effect = confirm
        task = asyncio.create_task(self.pair())
        await asyncio.wait_for(entered.wait(), 2)
        self.assertEqual((await self.pair()).status_code, 429)
        self.assertEqual((await self.client.get("/pair-mode")).json()["reason"], "prompt")
        release.set()
        self.client.headers["X-Owner"] = (await task).json()["owner"]
        self.assertEqual((await self.client.get("/pending")).status_code, 200)
        with patch("owner_panel.time") as clock:
            clock.monotonic.return_value = 10**12
            self.assertEqual((await self.client.get("/pending")).status_code, 403)

    async def test_pending_blocks_without_exposing_or_replacing_request(self):
        client = httpx.AsyncClient(transport=httpx.ASGITransport(
            app=create_panel(None, timeout=1, authenticate=self.auth)), base_url=ORIGIN)
        self.addAsyncCleanup(client.aclose)
        origin = {"Origin": ORIGIN}
        response = await client.post("/pair-desktop", json={"pair":True}, headers=origin)
        owner = response.json()["owner"]
        task = asyncio.create_task(client.post("/request", json={
            "provider":"codex", "tool":"synthetic", "detail":"private"}))
        for _ in range(50):
            mode = (await client.get("/pair-mode")).json()
            if mode.get("reason") == "request":
                break
            await asyncio.sleep(.01)
        self.assertTrue(1 <= mode.pop("seconds") <= 30)
        self.assertEqual(mode, {"desktop":True, "reason":"request"})
        result = await client.post("/pair-desktop", json={"pair":True}, headers=origin)
        self.assertEqual(result.status_code, 429)
        self.assertEqual(result.json()["reason"], "request")
        self.auth.assert_awaited_once()
        self.assertEqual((await task).json(), {"decision":"defer"})
        self.assertEqual((await client.get("/pending", headers={"X-Owner":owner})).status_code, 200)
        with patch("owner_panel.time") as clock:
            clock.monotonic.return_value = 10**12
            self.assertNotIn("reason", (await client.get("/pair-mode")).json())

    async def test_recover_after_missing_checkins(self):
        import time
        with patch("owner_panel.time", wraps=time) as clock:
            start = time.monotonic()
            clock.monotonic.return_value = start
            old = {"X-Owner": (await self.pair()).json()["owner"]}
            hook = httpx.AsyncClient(transport=self.client._transport, base_url=ORIGIN)
            self.addAsyncCleanup(hook.aclose)
            task = asyncio.create_task(hook.post("/request", json={
                "provider":"codex", "tool":"synthetic", "detail":"sample"}))
            for _ in range(50):
                records = (await self.client.get("/pending", headers=old)).json()
                if records:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(len(records), 1)
            clock.monotonic.return_value = start + 29
            self.assertEqual((await self.pair()).status_code, 429)
            self.auth.assert_awaited_once()
            clock.monotonic.return_value = start + 31
            self.auth.return_value = False
            self.assertEqual((await self.pair()).status_code, 403)
            self.assertFalse(task.done())
            async def resume():
                self.assertEqual((await self.client.get("/pending", headers=old)).json(), records)
                return True
            self.auth.side_effect = resume
            clock.monotonic.return_value = start + 42
            self.assertEqual((await self.pair()).status_code, 403)
            clock.monotonic.return_value = start + 71
            self.assertEqual((await self.pair()).status_code, 429)
            clock.monotonic.return_value = start + 73
            self.auth.side_effect = None
            self.auth.return_value = True
            new = {"X-Owner": (await self.pair()).json()["owner"]}
            self.assertEqual(self.auth.await_count, 4)
            self.assertNotEqual(new, old)
            self.assertEqual((await self.client.get("/pending", headers=old)).status_code, 403)
            answer = {"id": records[0]["id"], "decision":"deny"}
            self.assertEqual((await self.client.post("/decide", headers=old, json=answer)).status_code, 403)
            self.assertEqual((await self.client.get("/pending", headers=new)).json(), records)
            self.assertFalse(task.done())
            self.assertEqual((await self.client.post("/decide", headers=new, json=answer)).status_code, 200)
            self.assertEqual((await asyncio.wait_for(task, 2)).json()["decision"], "deny")

    async def test_depart_reload_recover(self):
        import time
        with patch("owner_panel.time", wraps=time) as clock:
            start = time.monotonic()
            clock.monotonic.return_value = start
            old = {"X-Owner": (await self.pair()).json()["owner"]}
            hook = httpx.AsyncClient(transport=self.client._transport, base_url=ORIGIN)
            self.addAsyncCleanup(hook.aclose)
            body = {"provider":"codex", "tool":"synthetic", "detail":"sample"}
            task = asyncio.create_task(hook.post("/request", json=body))
            for _ in range(50):
                records = (await self.client.get("/pending", headers=old)).json()
                if records:
                    break
                await asyncio.sleep(.01)
            self.assertEqual(len(records), 1)
            clock.monotonic.return_value = start + 12
            self.assertEqual((await self.client.post("/depart", json={})).status_code, 403)
            self.assertEqual((await self.client.get("/pair-mode")).json()["reason"], "request")
            self.assertEqual((await self.client.post("/depart", headers=old, json={})).status_code, 204)
            self.assertEqual((await hook.post("/request", json=body)).json()["decision"], "defer")
            self.assertEqual((await self.client.get("/pending", headers=old)).json(), records)
            self.assertEqual((await self.pair()).status_code, 429)
            await self.client.post("/depart", headers=old, json={})
            new = {"X-Owner": (await self.pair()).json()["owner"]}
            self.assertEqual((await self.client.post("/depart", headers=old, json={})).status_code, 403)
            self.assertEqual((await self.client.get("/pending", headers=new)).json(), records)
            self.assertFalse(task.done())
            await self.client.post("/decide", headers=new, json={"id":records[0]["id"],"decision":"deny"})
            self.assertEqual((await asyncio.wait_for(task, 2)).json()["decision"], "deny")
            clock.monotonic.return_value = start + 43
            self.assertEqual((await hook.post("/request", json=body)).json()["decision"], "defer")

    async def test_browser_cannot_pair_or_use_a_session(self):
        import hmac
        secret = b"x" * 32
        app = create_panel(None, key=secret, authenticate=self.auth)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                     base_url=ORIGIN, headers={"Origin":ORIGIN}) as client:
            for path in ("/", "/?desktop=1", "/assets/owner.js", "/pair-mode", "/pending"):
                r = await client.get(path)
                self.assertEqual(r.status_code, 403)
                self.assertIn("desktop app", r.text)
            for path in ("/pair", "/pair-desktop", "/depart", "/decide", "/request"):
                self.assertEqual((await client.post(path, json={"pair":True})).status_code, 403)
            proof = "X-AgentChattr-Owner-App"
            self.assertEqual((await client.post("/pair-desktop", json={"pair":True},
                                                headers={proof:"wrong"})).status_code, 403)
            self.auth.assert_not_awaited()
            native = {proof:hmac.digest(secret, b"AgentChattr desktop owner v1", "sha256").hex()}
            r = await client.post("/pair-desktop", headers=native, json={"pair":True})
            self.auth.assert_awaited_once()
            owner = {"X-Owner":r.json()["owner"]}
            self.assertEqual((await client.get("/pending", headers=owner)).status_code, 403)
            self.assertEqual((await client.get("/pending", headers=native | owner)).status_code, 200)
            self.assertEqual((await client.post("/decide", headers=owner, json={})).status_code, 403)

    async def test_system_rejection(self):
        with patch("owner_panel.asyncio.create_subprocess_exec", new_callable=AsyncMock) as launch:
            launch.return_value.wait.return_value = 1
            self.assertFalse(await desktop_auth())
            self.assertEqual(launch.call_args.args[:3], ("/usr/bin/pkcheck", "--action-id", "org.agentchattr.pair"))
