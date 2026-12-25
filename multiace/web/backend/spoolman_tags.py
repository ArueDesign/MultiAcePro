"""Card UIDs in Spoolman: which spool a tag belongs to, link, move, unlink,
and creating a spool the user confirmed.

Two places can hold the UIDs:
  native      the tag table of Spoolman 0.27.0 and newer. One tag belongs to
              one spool, the server guards that.
  card_uids   a text field on the spool (comma list), the one SpoolLink made
              and the only way with an older Spoolman.
New links go to the active store. A lookup also asks the other one, so links
made before an upgrade keep working.

Every function lets httpx errors through: "Spoolman did not answer" must never
look like "Spoolman does not know this tag".

API shapes checked against Spoolman 0.27.1 (MIT, github.com/Donkie/Spoolman).
"""
import json
import re

import httpx

NATIVE_SINCE = (0, 27, 0)
NATIVE, CARD_FIELD = "native", "card_uids"
VARIANT_FIELD = "variant"


class TagConflict(Exception):
    """The tag belongs to another spool (or to a filament)."""

    def __init__(self, uid, spool_id=None, filament_id=None):
        self.uid, self.spool_id = uid, spool_id
        self.filament_id = filament_id
        super().__init__(
            "Tag %s already belongs to %s in Spoolman." % (
                uid, "spool #%s" % spool_id if spool_id is not None
                else "filament #%s" % filament_id))


def norm_uid(text) -> str:
    """Card UID as upper-case hex without separators, '' when it is none."""
    s = re.sub(r"[\s:_.\-]+", "", str(text or "")).upper().removeprefix("0X")
    return s if re.fullmatch(r"(?:[0-9A-F]{2}){4,10}", s) else ""


def has_native(version: str) -> bool:
    m = re.match(r"v?(\d+)\.(\d+)(?:\.(\d+))?", str(version or ""))
    return bool(m) and tuple(int(g or 0) for g in m.groups()) >= NATIVE_SINCE


def extra_text(obj: dict, key: str) -> str:
    """A text extra field. Spoolman stores it as a JSON string."""
    raw = str((obj.get("extra") or {}).get(key) or "").strip()
    try:
        val = json.loads(raw)
    except ValueError:
        val = raw
    return val.strip() if isinstance(val, str) else ""


def native_uids(spool: dict) -> list:
    return [norm_uid(t.get("uid")) for t in spool.get("tags") or []
            if isinstance(t, dict) and norm_uid(t.get("uid"))]


def field_uids(spool: dict) -> list:
    """The card_uids entries as written, upper case."""
    return [u.replace(":", "").replace(" ", "").upper()
            for u in extra_text(spool, CARD_FIELD).split(",") if u.strip()]


def all_uids(spool: dict) -> list:
    out = native_uids(spool)
    return out + [u for u in field_uids(spool) if u not in out]


async def _json(resp: httpx.Response, kind):
    resp.raise_for_status()
    data = resp.json()
    if not isinstance(data, kind):
        raise ValueError("Spoolman gave an unexpected answer")
    return data


class Store:
    """One Spoolman server as seen through one HTTP client. `collection` is
    an async function that returns all spools (main.py keeps a short cache),
    `ensure_field` creates the card_uids field when it is missing."""

    def __init__(self, client, base, version, active, collection,
                 ensure_field):
        self.client, self.api = client, base + "/api/v1"
        self.version, self.native = version, has_native(version)
        self.active = active if self.native else CARD_FIELD
        self.collection, self.ensure_field = collection, ensure_field

    async def find(self, uid: str, archived=False) -> list:
        """The spools this tag is linked to: none, one, or (only possible in
        the text field) several. An archived spool still holds its native
        tags; `archived` asks for those too."""
        async def native():
            if not self.native or not norm_uid(uid):
                return []
            params = {"tag": norm_uid(uid)}
            if archived:
                params["allow_archived"] = "true"
            rows = await _json(await self.client.get(
                self.api + "/spool", params=params), list)
            # A server that ignores the parameter answers with every spool.
            return [s for s in rows if isinstance(s, dict)
                    and norm_uid(uid) in native_uids(s)]

        async def field():
            return [s for s in await self.collection()
                    if isinstance(s, dict) and not s.get("archived")
                    and uid in field_uids(s)]
        order = (native, field) if self.active == NATIVE else (field, native)
        for look in order:
            hits = await look()
            if hits:
                return hits
        return []

    async def spool(self, smid) -> dict:
        return await _json(await self.client.get(
            "%s/spool/%d" % (self.api, int(smid))), dict)

    async def _native_link(self, smid, uid, fmt=""):
        body = {"uid": uid}
        if fmt:
            body["format"] = fmt
        r = await self.client.post(
            "%s/spool/%d/tag" % (self.api, int(smid)), json=body)
        if r.status_code == 409:
            who = r.json() if r.content else {}
            raise TagConflict(uid, who.get("spool_id"),
                              who.get("filament_id"))
        r.raise_for_status()

    async def _native_unlink(self, smid, uid):
        r = await self.client.delete(
            "%s/spool/%d/tag/%s" % (self.api, int(smid), uid))
        if r.status_code != 404:            # 404: it is not linked any more
            r.raise_for_status()

    async def _field_write(self, spool, uids):
        # The whole extra object: its documentation says it is replaced.
        extra = dict(spool.get("extra") or {})
        extra[CARD_FIELD] = json.dumps(",".join(uids))
        r = await self.client.patch(
            "%s/spool/%d" % (self.api, int(spool["id"])),
            json={"extra": extra})
        r.raise_for_status()
        spool["extra"] = extra

    async def unlink(self, smid, uid: str) -> bool:
        """Take the tag off this spool, in both stores: left in one of them
        it would bind again at the next read. True when it was there."""
        spool = await self.spool(smid)
        found = False
        if uid in native_uids(spool):
            await self._native_unlink(smid, uid)
            found = True
        have = field_uids(spool)
        if uid in have:
            await self._field_write(spool, [u for u in have if u != uid])
            found = True
        return found

    async def link(self, smid, uid: str, move=False, fmt="") -> list:
        """Link the tag to this spool. Returns the ids of the spools it was
        taken from; without `move` a tag of another spool is TagConflict."""
        smid = int(smid)
        held = await self.find(uid, archived=True)
        others = [s["id"] for s in held if s["id"] != smid]
        if others and not move:
            raise TagConflict(uid, others[0])
        if self.active == NATIVE:
            # The UID is unique there, so it has to be free first.
            for old in others:
                await self.unlink(old, uid)
            if any(s["id"] == smid and uid in native_uids(s) for s in held):
                return others
            try:
                await self._native_link(smid, uid, fmt)
            except Exception:
                for old in others:
                    try:
                        await self._native_link(old, uid)
                        break
                    except Exception:
                        pass
                raise
            return others
        spool = await self.spool(smid)
        have = field_uids(spool)
        if uid not in have:
            if not await self.ensure_field():
                raise ValueError("the card_uids field could not be created")
            await self._field_write(spool, have + [uid])
        for old in others:
            await self.unlink(old, uid)
        return others

    def missing(self, spool: dict, uids: list) -> list:
        """Those of these UIDs the active store does not have here."""
        have = (native_uids if self.active == NATIVE else field_uids)(spool)
        return [u for u in uids if u not in have]

    async def add_missing(self, spool: dict, uids: list) -> list:
        """Learned UIDs of a linked spool go up to Spoolman; nothing is
        removed or taken from another spool. Returns [TagConflict, ...]."""
        if self.active == NATIVE:
            clash = []
            for uid in self.missing(spool, uids):
                try:
                    await self._native_link(spool["id"], uid)
                    spool.setdefault("tags", []).append({"uid": uid})
                except TagConflict as e:
                    clash.append(e)
            return clash
        new = self.missing(spool, uids)
        if new and await self.ensure_field():
            await self._field_write(spool, field_uids(spool) + new)
        return []

    # -- creating -----------------------------------------------------------

    async def vendor_id(self, name: str):
        """Id of the vendor with this name, created when there is none."""
        if not name:
            return None
        rows = await _json(await self.client.get(self.api + "/vendor"), list)
        for v in rows:
            if (v.get("name") or "").strip().casefold() == name.casefold():
                return v["id"]
        made = await _json(await self.client.post(
            self.api + "/vendor", json={"name": name}), dict)
        return made["id"]

    async def _variant_field(self) -> bool:
        rows = await _json(await self.client.get(
            self.api + "/field/filament"), list)
        for f in rows:
            if f.get("key") == VARIANT_FIELD:
                # The user can have made it with another type, for example
                # with fixed choices. Then the sub-type stays out.
                return f.get("field_type") == "text"
        r = await self.client.post(
            "%s/field/filament/%s" % (self.api, VARIANT_FIELD),
            json={"name": "Variant", "field_type": "text"})
        return r.status_code < 300

    async def filament_id(self, want: dict, same_material) -> tuple:
        """(id, created) of a filament that fits `want`, see main.py for the
        keys. An existing one is taken as it is and never changed.
        `same_material(theirs, ours)` compares two material names."""
        vid = await self.vendor_id(want["brand"])
        rows = await _json(await self.client.get(
            self.api + "/filament",
            params={"vendor.id": -1 if vid is None else vid}), list)
        hits = []
        for f in rows:
            if (f.get("vendor") or {}).get("id") != vid:
                continue
            if want["external_id"] and \
                    f.get("external_id") == want["external_id"]:
                return f["id"], False
            multi = f.get("multi_color_hexes") or ""
            colors = [c.strip().lstrip("#").upper()[:6] for c in
                      (multi or f.get("color_hex") or "").split(",")
                      if c.strip()]
            variant = extra_text(f, VARIANT_FIELD)
            if ((f.get("name") or "").strip().casefold()
                    == want["name"].casefold()
                    and same_material(f.get("material") or "",
                                      want["material"])
                    and colors == want["colors"]
                    and abs(float(f.get("diameter") or 0)
                            - want["diameter_mm"]) < 0.05
                    and (not variant or not want["subtype"] or
                         variant.casefold() == want["subtype"].casefold())):
                hits.append(f["id"])
        if hits:
            return min(hits), False
        body = {"name": want["name"], "vendor_id": vid,
                "material": want["material"], "density": want["density"],
                "diameter": want["diameter_mm"], "weight": want["weight_g"],
                "spool_weight": want["spool_g"],
                "settings_extruder_temp": want["extruder_temp"],
                "settings_bed_temp": want["bed_temp"],
                "external_id": want["external_id"]}
        if len(want["colors"]) > 1:
            body["multi_color_hexes"] = ",".join(want["colors"])
            body["multi_color_direction"] = want["direction"] or "coaxial"
        elif want["colors"]:
            body["color_hex"] = want["colors"][0]
        if want["subtype"] and await self._variant_field():
            body["extra"] = {VARIANT_FIELD: json.dumps(want["subtype"])}
        made = await _json(await self.client.post(
            self.api + "/filament",
            json={k: v for k, v in body.items() if v not in (None, "")}),
            dict)
        return made["id"], True

    async def new_spool(self, filament_id: int, weight_g, remaining_g) -> int:
        body = {"filament_id": filament_id}
        if weight_g or remaining_g:
            body["initial_weight"] = weight_g or remaining_g
        if remaining_g is not None:
            body["remaining_weight"] = remaining_g
        made = await _json(await self.client.post(
            self.api + "/spool", json=body), dict)
        return int(made["id"])
