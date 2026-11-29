"""External Windows daily orchestration. No Qlib or third-party dependencies."""

import datetime as dt
import hashlib
import json
import math
import os
import re
import uuid
from pathlib import Path

from qmt_clipboard import MAX_REQUEST_CHARS, PROTOCOL, SHANGHAI, TERMINAL, _identifier, dumps
from clipboard_settlement import confirmed_fill_prices, reconcile_day_orders

GUARDED_TOPK_PRICE_TYPE = "CLOSE_AUCTION_TOPK_CASH_V1"
EXPOSURE_TOPK_PRICE_TYPE = "CLOSE_AUCTION_TOPK_EXPOSURE_V1"
GUARDED_PRICE_TYPES = (GUARDED_TOPK_PRICE_TYPE, EXPOSURE_TOPK_PRICE_TYPE)
RELAY_SOURCE_VERSION = "2026-11-28-topk-exposure-v1"


class QuoteUnavailable(ValueError):
    """A never-submitted order may obtain a fresh quote within its original window."""


def quote_evidence(quote, now):
    quote = quote if isinstance(quote, dict) else {}
    evidence = dict(observed_at=now.isoformat(), timetag=quote.get("timetag"),
                    last=quote.get("last"), age_seconds=None, status="INVALID")
    try:
        stamp = dt.datetime.strptime(quote["timetag"], "%Y%m%d %H:%M:%S").replace(tzinfo=SHANGHAI)
        age = (now - stamp).total_seconds()
        evidence["age_seconds"] = age
        evidence["status"] = ("WRONG_DATE" if stamp.date() != now.date() else
                              "FUTURE" if age < -5 else "STALE" if age > 180 else "FRESH")
    except (KeyError, ValueError, TypeError):
        pass
    return evidence


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text)
        stream.flush()
        os.fsync(stream.fileno())
    temporary.replace(path)


def finite(value, name, minimum=0):
    if type(value) not in (int, float) or not math.isfinite(value) or value < minimum:
        raise ValueError("invalid " + name)
    return float(value)


def load_batch(path, strategy, today):
    """Validate the complete immutable v2 batch before preparing any order."""
    path = Path(path)
    if path.stat().st_size > MAX_REQUEST_CHARS:
        raise ValueError("signal file too large")
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    if not lines or any(not line.strip() for line in lines):
        raise ValueError("empty signal or blank record")
    header = json.loads(lines[0])
    checksum = "sha256:" + hashlib.sha256("".join(lines[1:]).encode("utf-8")).hexdigest()
    if checksum != header.get("checksum") or checksum != path.with_suffix(".done").read_text().strip():
        raise ValueError("signal checksum mismatch")
    batch_id = _identifier(header.get("batch_id"), "batch_id")
    if (
        header.get("type") != "batch_header"
        or header.get("schema_version") != "2.0"
        or header.get("strategy_id") != strategy
        or header.get("trade_date") != today
        or header.get("account_type") != "STOCK"
        or header.get("mode", "LIVE") not in ("", "LIVE")
        or path.name != "signal_" + batch_id + ".jsonl"
        or not batch_id.startswith(today.replace("-", "") + "_" + strategy + "_")
    ):
        raise ValueError("wrong batch identity/date/protocol/account type or simulation mode")
    orders = [json.loads(line) for line in lines[1:]]
    if type(header.get("order_count")) is not int or header["order_count"] != len(orders) or len(orders) > 40:
        raise ValueError("batch order count mismatch or exceeds 40")
    exposure = any(o.get("price_type") == EXPOSURE_TOPK_PRICE_TYPE for o in orders)
    guarded = exposure or any(o.get("price_type") == GUARDED_TOPK_PRICE_TYPE for o in orders)
    if exposure:
        maximum, cap = orders[0].get("max_positions"), orders[0].get("exposure_cap")
        if type(maximum) is not int or not 0 < maximum <= 40 or not 0 < finite(cap, "exposure cap") <= 1:
            raise ValueError("invalid guarded exposure contract")
        for order in orders:
            if (order.get("price_type") != EXPOSURE_TOPK_PRICE_TYPE
                    or type(order.get("max_positions")) is not int or order["max_positions"] != maximum
                    or finite(order.get("exposure_cap"), "exposure cap") != cap
                    or finite(order.get("cash_risk_degree", 0), "cash risk degree") != 0):
                raise ValueError("all orders must share one guarded exposure contract")
            weight = finite(order.get("target_weight", 0), "target weight")
            if order.get("side") == "BUY":
                if not 0 < weight <= cap or order.get("reason") not in ("topk_dropout", "exposure_topup"):
                    raise ValueError("invalid exposure BUY target weight/reason")
            elif weight != 0 or order.get("reason") not in ("topk_dropout", "force_sell", "exposure_trim"):
                raise ValueError("invalid exposure SELL target weight/reason")
    elif guarded:
        maximum, risk = orders[0].get("max_positions"), orders[0].get("cash_risk_degree")
        if type(maximum) is not int or not 0 < maximum <= 40 or not 0 < finite(risk, "cash risk degree") <= 1:
            raise ValueError("invalid guarded cash contract")
        if any(o.get("price_type") != GUARDED_TOPK_PRICE_TYPE
               or o.get("max_positions") != maximum or o.get("cash_risk_degree") != risk
               or type(o.get("max_positions")) is not int
               or type(o.get("cash_risk_degree")) not in (int, float) for o in orders):
            raise ValueError("all orders must share one guarded cash contract")
    elif any(o.get("max_positions", 0) != 0 or o.get("cash_risk_degree", 0) != 0 for o in orders):
        raise ValueError("cash contract requires guarded price_type")
    if guarded and len({o.get("stock_code") for o in orders}) != len(orders):
        raise ValueError("guarded contract forbids duplicate or paired symbols")
    if not exposure and any(finite(o.get("exposure_cap", 0), "exposure cap") != 0
                            or finite(o.get("target_weight", 0), "target weight") != 0 for o in orders):
        raise ValueError("exposure fields require exposure price_type")
    seen = set()
    for order in orders:
        identifier = _identifier(order.get("client_order_id"), "client_order_id")
        if identifier in seen or len(identifier) > 24:
            raise ValueError("duplicate or long client_order_id")
        seen.add(identifier)
        if (
            order.get("type") != "order"
            or order.get("batch_id") != batch_id
            or order.get("side") not in ("BUY", "SELL")
            or not isinstance(order.get("stock_code"), str)
            or not re.match(r"^(60\d{4}\.SH|68\d{4}\.SH|00\d{4}\.SZ|30\d{4}\.SZ)$", order["stock_code"])
            or order.get("price_type") != (EXPOSURE_TOPK_PRICE_TYPE if exposure else
                                           GUARDED_TOPK_PRICE_TYPE if guarded else "CLOSE_AUCTION_LIMIT")
            or finite(order.get("limit_price"), "limit_price") != 0
        ):
            raise ValueError("unsupported order instrument/type/price")
        qty = order.get("quantity")
        target = finite(order.get("target_value"), "target_value")
        cap = order.get("max_quantity", 0) or 0
        if type(qty) is not int or not 0 <= qty <= 10000000:
            raise ValueError("invalid quantity")
        if type(cap) is not int or cap < 0 or cap % 100 or type(order.get("priority")) is not int:
            raise ValueError("invalid cap or priority")
        if (order["side"] == "BUY" and (qty != 0 or (target != 0 if guarded else target <= 0))) or (
            order["side"] == "SELL" and (qty <= 0 or target != 0 or cap != 0)
        ):
            raise ValueError("invalid side quantity/target/cap")
    sort_key = (lambda o: (o["priority"], o["client_order_id"])) if exposure else (lambda o: o["priority"])
    return dict(header=header, orders=sorted(orders, key=sort_key))


def prepare_orders(orders, snapshot, now):
    """Resolve the existing live policy using current broker cash and price evidence."""
    cash = finite(snapshot["account"]["available_cash"], "available cash")
    positions = {p["stock_code"]: p for p in snapshot["positions"]}
    prepared, skipped = [], []
    for item in orders:
        code, side = item["stock_code"], item["side"]
        quote = snapshot.get("quotes", {}).get(code)
        evidence = quote_evidence(quote, now)
        if evidence["status"] != "FRESH":
            raise QuoteUnavailable(
                "stale quote for %s: status=%s timetag=%s observed_at=%s age_seconds=%s; "
                "required same day and -5 <= age <= 180; check Windows time sync" %
                (code, evidence["status"], evidence["timetag"], evidence["observed_at"], evidence["age_seconds"]))
        try:
            last = finite(quote.get("last"), "last price", minimum=0.000001)
        except ValueError as exc:
            raise QuoteUnavailable("unavailable price for %s: %s" % (code, exc)) from exc
        if side == "BUY":
            price = math.ceil(round(last * 1.002 * 100, 6)) / 100
            if quote.get("upper") is not None and finite(quote["upper"], "upper limit") > 0:
                price = min(price, quote["upper"])
        else:
            price = math.floor(round(last * 0.998 * 100, 6)) / 100
            if quote.get("lower") is not None and finite(quote["lower"], "lower limit") > 0:
                price = max(price, quote["lower"])
        price = round(price, 2)
        finite(price, "resolved price", minimum=0.01)
        minimum = 200 if code.startswith("688") else 100
        reason = ""
        if side == "BUY":
            quantity = int((item["target_value"] / last + 0.1) // 100) * 100
            quantity = min(quantity, int((item["target_value"] / price + 0.1) // 100) * 100)
            if item.get("max_quantity"):
                quantity = min(quantity, item["max_quantity"])
            quantity = min(quantity, int(cash / price / 100) * 100)

            def cost(qty):
                amount = qty * price
                return amount + max(amount * 0.0000854, 5) + amount * 0.00001

            while quantity > 0 and cost(quantity) > cash + 1e-9:
                quantity -= 100
            if quantity < minimum:
                quantity = 0
                reason = "available cash/budget below minimum order size"
            else:
                cash -= cost(quantity)
        else:
            quantity = item["quantity"]
            holding = positions.get(code, {"shares": 0, "can_use_volume": 0})
            if quantity > holding["can_use_volume"]:
                reason = "requested sell exceeds broker sellable position"
            elif (quantity < minimum or quantity % 100) and quantity != holding["shares"]:
                reason = "odd/minimum sell must clear the entire position"
        if reason:
            skipped.append(
                dict(
                    id=item["client_order_id"],
                    status="SKIPPED",
                    error=reason,
                    quantity=quantity,
                    filled_quantity=0,
                    average_price=0,
                    broker_orders=[],
                )
            )
        else:
            prepared.append(dict(id=item["client_order_id"], symbol=code, side=side, quantity=quantity, price=price))
    return prepared, skipped


def unsubmitted(order, reason, status="SKIPPED"):
    return dict(id=order["client_order_id"], status=status, error=reason,
                quantity=order["quantity"], filled_quantity=0, average_price=0, broker_orders=[])


def buy_cost(order):
    amount = order["quantity"] * order["price"]
    return amount + max(amount * 0.0000854, 5) + amount * 0.00001


def guarded_snapshot(snapshot):
    """Fail closed on incomplete broker evidence, including unrelated holdings/orders."""
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("account"), dict):
        raise ValueError("invalid guarded account snapshot")
    finite(snapshot["account"].get("available_cash"), "available cash")
    finite(snapshot["account"].get("frozen_cash"), "frozen cash")
    if not isinstance(snapshot.get("positions"), list) or not isinstance(snapshot.get("working_orders"), list):
        raise ValueError("complete positions and working_orders snapshot required")
    held, seen = set(), set()
    for position in snapshot["positions"]:
        code = position.get("stock_code")
        if not isinstance(code, str) or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", code) or code in seen:
            raise ValueError("invalid guarded positions")
        seen.add(code)
        shares, usable = position.get("shares"), position.get("can_use_volume")
        if type(shares) is not int or type(usable) is not int or not 0 <= usable <= shares:
            raise ValueError("invalid guarded position volume")
        if shares:
            held.add(code)
    for order in snapshot["working_orders"]:
        if (not isinstance(order, dict) or not isinstance(order.get("remark"), str)
                or not isinstance(order.get("broker_order_id"), str)
                or type(order.get("status")) is not int or order["status"] not in (48, 49, 50, 51, 52, 55)
                or type(order.get("quantity")) is not int or order["quantity"] <= 0
                or type(order.get("filled_quantity")) is not int
                or not 0 <= order["filled_quantity"] <= order["quantity"]
                or order.get("side") not in ("BUY", "SELL")
                or not isinstance(order.get("stock_code"), str)
                or not re.fullmatch(r"\d{6}\.(SH|SZ|BJ)", order["stock_code"])):
            raise ValueError("invalid working_orders snapshot")
    return held


def exposure_held_values(snapshot, observed_at):
    """Value every actual holding from fresh ticks, never broker market_value."""
    held = guarded_snapshot(snapshot)
    positions = {p["stock_code"]: p for p in snapshot["positions"]}
    values = {}
    for code in sorted(held):
        quote = snapshot.get("quotes", {}).get(code)
        evidence = quote_evidence(quote, observed_at)
        if evidence["status"] != "FRESH":
            raise QuoteUnavailable("held quote not fresh: %s (%s)" % (code, evidence["status"]))
        try:
            last = finite(quote.get("last"), "held last price", minimum=0.000001)
        except ValueError as exc:
            raise QuoteUnavailable("held quote unavailable: " + code) from exc
        values[code] = positions[code]["shares"] * last
    return values


class AutoRelay:
    """One strategy/day; persisted requests are never rebound to a new QMT session."""

    def __init__(self, bridge_root, strategy, state_dir, exchange, now=None):
        self.root = Path(bridge_root)
        self.strategy = _identifier(strategy, "strategy")
        self.state_dir = Path(state_dir)
        self.exchange = exchange
        self.now = now or (lambda: dt.datetime.now(SHANGHAI))
        self.day = self.now().astimezone(SHANGHAI).date().isoformat()
        self.journal_path = self.state_dir / (self.day + "_" + strategy + ".json")
        self.journal = json.loads(self.journal_path.read_text(encoding="utf-8")) if self.journal_path.exists() else None

    def save(self):
        atomic_write(self.journal_path, dumps(self.journal))

    def guarded(self):
        return bool(self.journal and self.journal["batch"]["orders"]
                    and self.journal["batch"]["orders"][0]["price_type"] in GUARDED_PRICE_TYPES)

    def exposure(self):
        return bool(self.journal and self.journal["batch"]["orders"]
                    and self.journal["batch"]["orders"][0]["price_type"] == EXPOSURE_TOPK_PRICE_TYPE)

    def has_requests(self):
        return any(p["request"] or p.get("requests") for p in self.journal["phases"].values())

    def request(self, kind, **fields):
        session = self.journal.get("session")
        if kind == "poll" and not self.has_requests():
            session = None  # Safe discovery until the first durable trade request.
        return dict(protocol=PROTOCOL, type=kind, session=session, request_id=uuid.uuid4().hex, **fields)

    def call(self, request, allow_expired=False):
        reply = self.exchange(request)
        expected = self.journal.get("session")
        if expected and reply.get("session") != expected and self.has_requests():
            raise RuntimeError("QMT session changed; automatic rebinding forbidden")
        if (
            reply.get("protocol") != PROTOCOL
            or reply.get("type") != "response"
            or reply.get("request_id") != request["request_id"]
        ):
            raise RuntimeError("invalid clipboard response")
        if "snapshot-v1" not in reply.get("capabilities", []):
            raise RuntimeError("update QMT strategy: snapshot-v1 capability missing")
        if self.guarded() and "topk-cash-v1" not in reply.get("capabilities", []):
            raise RuntimeError("update QMT strategy: topk-cash-v1 capability missing")
        if reply.get("day") != self.day:
            raise RuntimeError("QMT has unresolved orders from a previous day")
        self.journal["session"] = _identifier(reply.get("session"), "session")
        self.journal["latest"] = reply
        self.save()
        if not reply.get("ok") and not (allow_expired and "expired" in reply.get("error", "")):
            raise RuntimeError(reply.get("error") or "QMT rejected request")
        return reply

    def discover(self):
        prefix = "signal_" + self.day.replace("-", "") + "_" + self.strategy + "_"
        paths = sorted((self.root / "inbox").glob(prefix + "*.done"))
        if len(paths) > 1:
            raise ValueError("multiple batches for today; refusing ambiguous orders")
        batch = load_batch(paths[0].with_suffix(".jsonl"), self.strategy, self.day) if paths else None
        if self.journal:
            if self.journal.get("day") != self.day or self.journal.get("strategy") != self.strategy:
                raise ValueError("journal identity mismatch")
            if batch and batch != self.journal["batch"]:
                raise ValueError("batch changed after journal creation")
        elif batch:
            for path in self.state_dir.glob("????-??-??_" + self.strategy + ".json"):
                previous = json.loads(path.read_text(encoding="utf-8"))
                closed = previous.get("day_order_reconciliation")
                unsettled_close = closed and (not closed.get("acknowledged")
                                              or previous["latest"].get("query_error")
                                              or previous["latest"]["orders"] != closed["evidence"]["observation"]["orders"])
                if previous["day"] < self.day and (not previous["exported"] or unsettled_close):
                    raise RuntimeError("previous day has unresolved journal: " + path.name)
            self.journal = dict(
                day=self.day,
                strategy=self.strategy,
                batch=batch,
                session=None,
                phases={},
                latest=None,
                exported=False,
                snapshot_exported=False,
            )
            self.save()

    def dispatch(self, phase):
        request = phase["request"]
        reply = self.call(request, allow_expired=True)
        known = {item["id"] for item in reply["orders"]}
        if not reply["ok"]:
            phase["skipped"].extend(
                dict(
                    id=o["id"],
                    status="EXPIRED",
                    quantity=o["quantity"],
                    filled_quantity=0,
                    average_price=0,
                    broker_orders=[],
                    error=reply["error"],
                )
                for o in request["orders"]
                if o["id"] not in known
            )
        phase["acknowledged"] = True
        self.save()

    def check(self):
        """Deployment preflight: query only, even during a trading window."""
        self.discover()
        if self.journal is None:
            return dict(day=self.day, status="NO_SIGNAL", batch_id=None)
        if any(not p["acknowledged"] for p in self.journal["phases"].values()):
            raise RuntimeError("pending trade in journal; use auto to resume the original request")
        self.call(self.request("poll"))
        symbols = sorted({o["stock_code"] for o in self.journal["batch"]["orders"]})
        response = self.call(self.request("snapshot", symbols=symbols))
        if self.exposure():
            response, symbols = self.complete_exposure_quotes(response, symbols)
        if response.get("query_error"):
            raise RuntimeError(response["query_error"])
        if self.guarded():
            held = guarded_snapshot(response.get("snapshot"))
            if "BUY" in self.journal["phases"]:
                self.validate_guarded_plan(self.journal["phases"]["BUY"])
            reconciled = self.working_orders_clear(response["snapshot"])
            if len(held) > self.journal["batch"]["orders"][0]["max_positions"]:
                raise ValueError("held positions exceed guarded max_positions")
        result = dict(
            day=self.day,
            status="READY",
            batch_id=self.journal["batch"]["header"]["batch_id"],
            session=self.journal["session"],
            available_cash=response["snapshot"]["account"]["available_cash"],
            positions=response["snapshot"]["positions"],
            quotes=response["snapshot"]["quotes"],
            relay_version=RELAY_SOURCE_VERSION,
            qmt_system_time=response.get("ts"),
            quote_diagnostics={code: quote_evidence(response["snapshot"].get("quotes", {}).get(code),
                                                    self.now().astimezone(SHANGHAI))
                               for code in symbols},
        )
        if self.guarded():
            contract = self.journal["batch"]["orders"][0]
            result.update(max_positions=contract["max_positions"], cash_risk_degree=contract["cash_risk_degree"],
                          working_orders=response["snapshot"]["working_orders"], held_names=len(held),
                          reconciled_prior_orders=reconciled)
            if self.exposure():
                result.update(exposure_cap=contract["exposure_cap"], price_type=EXPOSURE_TOPK_PRICE_TYPE)
        return result

    def reconciled_prior_order(self, active, account_id):
        """Recognize an operator-closed day order; never infer expiry from age alone."""
        try:
            date, time = active.get("insert_date"), active.get("insert_time")
            if not isinstance(date, str) or not re.fullmatch(r"\d{8}", date):
                return False
            day = dt.datetime.strptime(date, "%Y%m%d").date().isoformat()
            if isinstance(time, str) and re.fullmatch(r"\d{6}", time):
                time = time[:2] + ":" + time[2:4] + ":" + time[4:]
            # Insert date is not a trading day. Reject overnight submissions, which
            # may be queued for the next session despite an earlier calendar date.
            if (day >= self.day or not isinstance(time, str)
                    or not re.fullmatch(r"\d{2}:\d{2}:\d{2}", time)
                    or not "09:15:00" <= time <= "15:00:00"
                    or active["filled_quantity"] != 0 or not active["broker_order_id"]):
                return False
            dt.datetime.strptime(time, "%H:%M:%S")
            path = self.state_dir / (day + "_" + self.strategy + ".json")
            previous = json.loads(path.read_text(encoding="utf-8"))
            automatic = "day_order_reconciliation" in previous
            meta = previous["day_order_reconciliation" if automatic else "operator_reconciliation"]
            header = previous["batch"]["header"]
            batch_id = _identifier(header["batch_id"], "batch_id")
            closed_at = dt.datetime.fromisoformat(meta["at"])
            # The operator's display snapshot may be redacted. Account identity
            # must come from the original durable execution budget observation.
            prior_snapshot = (previous["settlement_baseline"]["snapshot"] if automatic else
                              previous["phases"]["BUY"]["cash_plan"]["snapshot"])
            prior_account = prior_snapshot["account"]["account_id"]
            earliest_close = dt.datetime.fromisoformat(day + "T17:00:00+08:00")
            if (previous["day"] != day or previous["strategy"] != self.strategy
                    or previous["exported"] is not True or previous["snapshot_exported"] is not True
                    or header["trade_date"] != day or header["strategy_id"] != self.strategy
                    or header["account_type"] != "STOCK" or header.get("mode", "LIVE") not in ("", "LIVE")
                    or not batch_id.startswith(date + "_" + self.strategy + "_")
                    or meta["method"] != ("verified_postclose_day_order_expiry" if automatic else
                                          "operator_confirmed_day_order_expiry")
                    or not account_id or prior_account != account_id
                    or closed_at.tzinfo is None or closed_at > self.now().astimezone(SHANGHAI)
                    or closed_at < earliest_close):
                return False
            if automatic:
                proof = meta["evidence"]
                checked = reconcile_day_orders(previous, proof["observation"], closed_at,
                                               ignored_prior_orders=proof["ignored_prior_orders"])
                if (checked["zero_fill_orders"] != meta["zero_fill_orders"]
                        or checked["exact_fills"] != meta["exact_fills"]
                        or previous["latest"]["orders"] != proof["observation"]["orders"]):
                    return False
                prior_working = [item for item in proof["observation"]["snapshot"]["working_orders"]
                                 if item["broker_order_id"] == active["broker_order_id"]]
                current_raw = dict(active, insert_time=active["insert_time"].replace(":", ""))
                if len(prior_working) != 1:
                    return False
                prior_raw = dict(prior_working[0], insert_time=prior_working[0]["insert_time"].replace(":", ""))
                # QMT reconnect can clear its client remark. The broker ID and
                # all other saved order facts still have to match exactly.
                if current_raw.get("remark") == "":
                    prior_raw["remark"] = ""
                if prior_raw != current_raw:
                    return False
            evidence = dict(broker_order_id=active["broker_order_id"], stock_code=active["stock_code"],
                            quantity=active["quantity"], filled_quantity=0, terminal_status="EXPIRED")
            matches = [item for item in meta["zero_fill_orders"]
                       if all(item.get(key) == value for key, value in evidence.items())]
            if len(matches) != 1:
                return False
            # Use the local bridge root, not the Mac absolute path in the audit.
            receipt = self.root / "archive" / ("fills_" + batch_id + ".jsonl")
            if not receipt.with_suffix(".done").is_file():
                return False
            raw = receipt.read_bytes()
            if hashlib.sha256(raw).hexdigest() != meta["fill_receipt_sha256"]:
                return False
            rows = [json.loads(line) for line in raw.decode("utf-8-sig").splitlines()]
            matches = [row for row in rows if row.get("qmt_order_id") == active["broker_order_id"]]
            if len(matches) != 1:
                return False
            row = matches[0]
            expected = dict(type="fill_event", batch_id=batch_id, mode="LIVE", status="EXPIRED",
                            stock_code=active["stock_code"], side=active["side"],
                            requested_qty=active["quantity"], filled_qty=0, avg_price=0)
            if any(row.get(key) != value for key, value in expected.items()):
                return False
            planned = [o for o in previous["batch"]["orders"] if o["client_order_id"] == row["client_order_id"]]
            parents = [o for o in previous["latest"]["orders"] if o["id"] == row["client_order_id"]]
            if (len(planned) != 1 or len(parents) != 1
                    or planned[0]["stock_code"] != active["stock_code"] or planned[0]["side"] != active["side"]):
                return False
            parent = parents[0]
            if (parent["symbol"] != active["stock_code"] or parent["side"] != active["side"]
                    or parent["quantity"] != active["quantity"] or parent["filled_quantity"] != 0
                    or len(parent["broker_orders"]) != 1):
                return False
            child = parent["broker_orders"][0]
            return (child["broker_order_id"] == active["broker_order_id"]
                    and child["quantity"] == active["quantity"] and child["filled_quantity"] == 0
                    and child["status"] == active["status"] == 50
                    and (active["remark"] == "" or parent.get("remark", active["remark"]) == active["remark"]))
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            # Missing, corrupt or incompatible evidence retains the normal block.
            return False

    def working_orders_clear(self, snapshot, allow_sells=False):
        """Require own reservations or exact archived prior-day expiry evidence."""
        buy = self.journal["phases"].get("BUY", {})
        reserved = set(buy.get("cash_plan", {}).get("reserved", []))
        known = {}
        for child in buy.get("requests", []):
            if not child.get("attempted"):
                continue
            for order in child["request"]["orders"]:
                if order["id"] in reserved:
                    remark = "qc" + hashlib.sha256((self.journal["session"] + "/" + order["id"]).encode("ascii")).hexdigest()[:20]
                    known[remark] = order
        if allow_sells:
            for child in self.journal["phases"].get("SELL", {}).get("requests", []):
                if child.get("attempted"):
                    for order in child["request"]["orders"]:
                        remark = "qc" + hashlib.sha256((self.journal["session"] + "/" + order["id"]).encode("ascii")).hexdigest()[:20]
                        known[remark] = order
        remarks, broker_ids, reconciled = set(), set(), []
        for active in snapshot["working_orders"]:
            if active["broker_order_id"] and active["broker_order_id"] in broker_ids:
                raise RuntimeError("multiple working broker orders exceed one guarded reservation")
            broker_ids.add(active["broker_order_id"])
            if self.reconciled_prior_order(active, snapshot["account"].get("account_id")):
                reconciled.append(active)
                continue
            order = known.get(active["remark"])
            if (order is None or active["side"] != order["side"] or active["stock_code"] != order["symbol"]
                    or active["quantity"] != order["quantity"]):
                raise RuntimeError("foreign or unreserved working order blocks guarded trading")
            if active["remark"] in remarks:
                raise RuntimeError("multiple working broker orders exceed one guarded reservation")
            remarks.add(active["remark"])
        return reconciled

    def complete_exposure_quotes(self, observation, symbols):
        """A snapshot discovers all holdings; query the union before exposure sizing."""
        if observation.get("query_error"):
            raise RuntimeError(observation["query_error"])
        held = guarded_snapshot(observation.get("snapshot"))
        requested = set(symbols)
        if not held.issubset(requested):
            requested.update(held)
            observation = self.call(self.request("snapshot", symbols=sorted(requested)))
            if observation.get("query_error"):
                raise RuntimeError(observation["query_error"])
            if not guarded_snapshot(observation.get("snapshot")).issubset(requested):
                raise RuntimeError("holdings changed while requesting exposure quotes; retry observation")
        return observation, sorted(requested)

    def guarded_observation(self, symbols, allow_sells=False):
        if self.exposure():
            previous = (self.journal.get("latest") or {}).get("snapshot") or {}
            symbols = sorted(set(symbols) | {p["stock_code"] for p in previous.get("positions", []) if p["shares"]})
        observation = self.call(self.request("snapshot", symbols=symbols))
        if self.exposure():
            observation, symbols = self.complete_exposure_quotes(observation, symbols)
        if observation.get("query_error"):
            raise RuntimeError(observation["query_error"])
        guarded_snapshot(observation.get("snapshot"))
        self.working_orders_clear(observation["snapshot"], allow_sells=allow_sells)
        if not self.has_requests() and "settlement_baseline" not in self.journal:
            self.journal["settlement_baseline"] = dict(snapshot=observation["snapshot"], ts=observation["ts"])
        observed_at = self.now().astimezone(SHANGHAI)
        diagnostics = self.journal.setdefault("quote_diagnostics", {})
        for symbol in symbols:
            diagnostics[symbol] = quote_evidence(observation["snapshot"].get("quotes", {}).get(symbol), observed_at)
        self.save()
        return observation

    def guarded_sells(self, now):
        """Retry quote reads only; every submitted sell keeps its original request."""
        phases = self.journal["phases"]
        sells = [o for o in self.journal["batch"]["orders"] if o["side"] == "SELL"]
        phase = phases.get("SELL")
        if phase is None:
            if sells and now.strftime("%H:%M:%S") < "14:55:00":
                return
            phase = phases["SELL"] = dict(request=None, requests=[], skipped=[], acknowledged=False, quote_errors={})
            self.save()
        # Old, already-finalized skips and requests are never reinterpreted/replayed.
        if "requests" not in phase:
            if phase["request"] and not phase["acknowledged"]:
                self.dispatch(phase)
            return
        for child in phase["requests"]:
            if not child["acknowledged"]:
                self.resume_guarded_sell(child)
            for skipped in child["skipped"]:
                if skipped not in phase["skipped"]:
                    phase["skipped"].append(skipped)
        reserved = {o["id"] for c in phase["requests"] for o in c["request"]["orders"]}
        reserved.update(o["id"] for o in phase["skipped"])
        pending = [o for o in sells if o["client_order_id"] not in reserved]
        current = self.now().astimezone(SHANGHAI)
        if pending and "14:55:00" <= current.strftime("%H:%M:%S") < "14:57:05":
            observed = self.guarded_observation([o["stock_code"] for o in pending], allow_sells=True)
            current = self.now().astimezone(SHANGHAI)
            prepared = []
            if "14:55:00" <= current.strftime("%H:%M:%S") < "14:57:05":
                for order in pending:
                    try:
                        ready, rejected = prepare_orders([order], observed["snapshot"], current)
                        prepared.extend(ready)
                        phase["skipped"].extend(rejected)
                        reserved.add(order["client_order_id"])
                    except QuoteUnavailable as exc:
                        phase["quote_errors"][order["client_order_id"]] = str(exc)
                    except (ValueError, KeyError, TypeError, OverflowError) as exc:
                        phase["skipped"].append(unsubmitted(order, "guarded sell unavailable: " + str(exc)))
                        reserved.add(order["client_order_id"])
                if prepared:
                    child = dict(request=self.request("trade", orders=prepared, expires_at=self.day + "T14:57:05+08:00"),
                                 skipped=[], acknowledged=False, attempted=True,
                                 quotes={o["symbol"]: dict(observed["snapshot"]["quotes"][o["symbol"]]) for o in prepared})
                    phase["requests"].append(child)
                    self.save()  # Freeze identity, quantities and limits before any possible submission.
                    self.dispatch(child)
                    phase["skipped"].extend(child["skipped"])
            pending = [o for o in pending if o["client_order_id"] not in reserved]
        if pending and current.strftime("%H:%M:%S") >= "14:57:05":
            for order in pending:
                reason = "submission window missed"
                if order["client_order_id"] in phase["quote_errors"]:
                    reason += "; last quote error: " + phase["quote_errors"][order["client_order_id"]]
                phase["skipped"].append(unsubmitted(order, reason, "EXPIRED"))
            pending = []
        phase["acknowledged"] = not pending and all(c["acknowledged"] for c in phase["requests"])
        self.save()

    def resume_guarded_sell(self, child):
        """Executor evidence distinguishes a replay from a possible first submission."""
        known = {o["id"]: o for o in self.journal["latest"]["orders"]}
        orders = child["request"]["orders"]
        for order in orders:
            if order["id"] in known and any(known[order["id"]].get(k) != v for k, v in order.items()):
                raise RuntimeError("executor sell differs from frozen guarded request")
        missing = [o for o in orders if o["id"] not in known]
        if not missing:
            self.dispatch(child)  # Known IDs cannot cause a second submission.
            return

        def expire(reason):
            original = {o["client_order_id"]: o for o in self.journal["batch"]["orders"]}
            child["skipped"].extend(unsubmitted(original[o["id"]], reason, "EXPIRED") for o in missing)
            child["acknowledged"] = True
            self.save()

        current = self.now().astimezone(SHANGHAI)
        if current.strftime("%H:%M:%S") < "14:55:00":
            return
        if current.strftime("%H:%M:%S") >= "14:57:05":
            expire("submission window missed before original sell request reached executor")
            return
        observed = self.guarded_observation([o["symbol"] for o in missing], allow_sells=True)
        current = self.now().astimezone(SHANGHAI)
        if current.strftime("%H:%M:%S") < "14:55:00":
            return
        if current.strftime("%H:%M:%S") >= "14:57:05":
            expire("submission window missed while rechecking original sell request")
            return
        holdings = {p["stock_code"]: p for p in observed["snapshot"]["positions"]}
        for order in missing:
            frozen = quote_evidence(child.get("quotes", {}).get(order["symbol"]), current)
            if frozen["status"] in ("STALE", "WRONG_DATE", "INVALID"):
                expire("frozen sell quote no longer fresh; original request not submitted")
                return
            fresh = quote_evidence(observed["snapshot"].get("quotes", {}).get(order["symbol"]), current)
            if frozen["status"] != "FRESH" or fresh["status"] != "FRESH":
                return  # Wait within the original window; never change the frozen request.
            try:
                finite(fresh["last"], "fresh sell price", minimum=0.000001)
            except ValueError:
                return
            if order["quantity"] > holdings.get(order["symbol"], {}).get("can_use_volume", 0):
                expire("fresh sellable holding below frozen original quantity")
                return
        self.dispatch(child)

    def guarded_plan(self, orders, observation, observed_at):
        snapshot = observation["snapshot"]
        held = guarded_snapshot(snapshot)
        contract = self.journal["batch"]["orders"][0]
        slots = max(0, contract["max_positions"] - len(held))
        candidates = [o for o in orders if o["stock_code"] not in held][:slots]
        cash = snapshot["account"]["available_cash"]
        allocation = cash * contract["cash_risk_degree"] / len(candidates) if candidates else 0
        prepared, skipped = [], []
        identifiers = {o["client_order_id"] for o in candidates}
        for order in orders:
            if order["client_order_id"] not in identifiers:
                skipped.append(unsubmitted(order, "no executable guarded position slot"))
                continue
            # A failed quote or minimum lot leaves this original allocation idle.
            local = dict(snapshot, account=dict(snapshot["account"], available_cash=allocation))
            try:
                ready, rejected = prepare_orders([dict(order, target_value=allocation)], local, observed_at)
                prepared.extend(ready)
                skipped.extend(rejected)
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                skipped.append(unsubmitted(order, "guarded quote/sizing unavailable: " + str(exc)))
        plan = dict(cash=cash, allocation=allocation, held=sorted(held),
                    candidates=[o["client_order_id"] for o in candidates],
                    reserved=[o["id"] for o in prepared], prepared=prepared,
                    snapshot=snapshot, observed_at=observed_at.isoformat())
        children = [dict(request=self.request("trade", orders=[o], expires_at=self.day + "T14:59:00+08:00"),
                         skipped=[], acknowledged=False, attempted=False) for o in prepared]
        return dict(request=None, requests=children, cash_plan=plan, skipped=skipped, acknowledged=not children)

    def exposure_plan(self, orders, observation, observed_at):
        snapshot = observation["snapshot"]
        held_value = exposure_held_values(snapshot, observed_at)
        held = set(held_value)
        contract = self.journal["batch"]["orders"][0]
        cap = contract["exposure_cap"]
        cash = finite(snapshot["account"]["available_cash"], "available cash")
        total = cash + sum(held_value.values())
        slots = max(0, contract["max_positions"] - len(held))
        orders = sorted(orders, key=lambda o: (o["priority"], o["client_order_id"]))
        new = [o for o in orders if o["reason"] != "exposure_topup" and o["stock_code"] not in held][:slots]
        topups = [o for o in orders if o["reason"] == "exposure_topup" and o["stock_code"] in held]
        candidates = sorted(new + topups, key=lambda o: o["client_order_id"])
        want = {o["client_order_id"]: max(0.0, o["target_weight"] * total - held_value.get(o["stock_code"], 0.0))
                for o in candidates}
        fee_buffer = 0.0006 * total + 2 * 5.0 * len(want)
        headroom = max(0.0, cap * total - sum(held_value.values()) - fee_buffer)
        requested = sum(want.values())
        scale = min(1.0, min(cash, headroom) / requested) if requested else 0.0
        allocations = {cid: amount * scale for cid, amount in want.items()}
        prepared, skipped = [], []
        for order in sorted(orders, key=lambda o: o["client_order_id"]):
            allocation = allocations.get(order["client_order_id"])
            if allocation is None:
                skipped.append(unsubmitted(order, "no executable exposure position slot or topup holding"))
                continue
            local = dict(snapshot, account=dict(snapshot["account"], available_cash=allocation))
            try:
                ready, rejected = prepare_orders([dict(order, target_value=allocation)], local, observed_at)
                prepared.extend(ready)
                skipped.extend(rejected)
            except (ValueError, KeyError, TypeError, OverflowError) as exc:
                skipped.append(unsubmitted(order, "exposure quote/sizing unavailable: " + str(exc)))
        plan = dict(cash=cash, exposure_cap=cap, total=total, held_value=held_value, held=sorted(held),
                    requested=requested, fee_buffer=fee_buffer, headroom=headroom, allocations=allocations,
                    candidates=[o["client_order_id"] for o in candidates], reserved=[o["id"] for o in prepared],
                    prepared=prepared, snapshot=snapshot, observed_at=observed_at.isoformat())
        children = [dict(request=self.request("trade", orders=[o], expires_at=self.day + "T14:59:00+08:00"),
                         skipped=[], acknowledged=False, attempted=False) for o in prepared]
        return dict(request=None, requests=children, cash_plan=plan, skipped=skipped, acknowledged=not children)

    def buy_plan(self, orders, observation, observed_at):
        planner = self.exposure_plan if self.exposure() else self.guarded_plan
        return planner(orders, observation, observed_at)

    def validate_guarded_plan(self, phase):
        """Recompute every frozen ceiling from saved evidence before a resume can trade."""
        plan = phase.get("cash_plan")
        if plan is None:
            if phase.get("requests"):
                raise ValueError("guarded BUY requests have no durable cash plan")
            return
        snapshot = plan["snapshot"]
        held = guarded_snapshot(snapshot)
        orders = [o for o in self.journal["batch"]["orders"] if o["side"] == "BUY"]
        reference = self.buy_plan(orders, {"snapshot": snapshot}, dt.datetime.fromisoformat(plan["observed_at"]))
        if reference["cash_plan"] != plan:
            raise ValueError("guarded frozen cash plan changed or exceeds its ceilings")
        children = phase.get("requests", [])
        if len(children) != len(plan["prepared"]):
            raise ValueError("guarded requests differ from frozen reservations")
        identifiers = set()
        for child, order in zip(children, plan["prepared"]):
            request = child["request"]
            identifier = _identifier(request.get("request_id"), "request_id")
            if (identifier in identifiers or request.get("orders") != [order]
                    or request.get("session") != self.journal["session"]
                    or request.get("expires_at") != self.day + "T14:59:00+08:00"
                    or request.get("type") != "trade" or request.get("protocol") != PROTOCOL):
                raise ValueError("guarded original trade request changed")
            identifiers.add(identifier)
        names = held | {o["symbol"] for o in plan["prepared"]}
        if len(names) > self.journal["batch"]["orders"][0]["max_positions"]:
            raise ValueError("guarded reservations exceed max_positions")

    def guarded_step(self, now):
        phases = self.journal["phases"]
        if "BUY" in phases:
            self.validate_guarded_plan(phases["BUY"])
        # Capability and session discovery always precede any resumed submission.
        reply = self.call(self.request("poll"))
        if reply.get("query_error"):
            return reply
        self.guarded_sells(now)
        sell = phases.get("SELL")
        reply = self.journal["latest"]
        orders = self.journal["batch"]["orders"]
        wall = self.now().astimezone(SHANGHAI).strftime("%H:%M:%S")
        if "BUY" not in phases and wall >= "14:57:05":
            buys = [o for o in orders if o["side"] == "BUY"]
            states = {o["id"]: o["status"] for o in reply["orders"]}
            if sell:
                states.update({o["id"]: o["status"] for o in sell["skipped"]})
            if wall >= "14:59:00":
                phases["BUY"] = dict(request=None, skipped=[unsubmitted(o, "submission window missed", "EXPIRED") for o in buys], acknowledged=True)
            elif sell is None or any(states.get(o["client_order_id"]) not in TERMINAL + ("SKIPPED",) for o in orders if o["side"] == "SELL"):
                return reply
            elif buys:
                observed = self.guarded_observation(sorted({o["stock_code"] for o in buys}))
                observed_at = self.now().astimezone(SHANGHAI)
                if observed_at.strftime("%H:%M:%S") >= "14:59:00":
                    return observed
                phases["BUY"] = self.buy_plan(buys, observed, observed_at)
            else:
                phases["BUY"] = dict(request=None, skipped=[], acknowledged=True)
            self.save()  # Freeze ALL budgets, quantities, prices and original request IDs before the first BUY.
        buy = phases.get("BUY")
        if buy and buy.get("cash_plan"):
            self.validate_guarded_plan(buy)
            reserved_cost = sum(buy_cost(c["request"]["orders"][0]) for c in buy["requests"] if c["attempted"])
            for child in buy["requests"]:
                if child["acknowledged"]:
                    continue
                order = child["request"]["orders"][0]
                if child["attempted"]:
                    known = next((o for o in self.journal["latest"]["orders"] if o["id"] == order["id"]), None)
                    if known is not None:
                        if any(known.get(k) != v for k, v in order.items()):
                            raise RuntimeError("executor order differs from frozen guarded request")
                        # Only executor evidence proves this replay cannot submit a new order.
                        self.dispatch(child)
                        continue
                    # A crash can occur after reserving but BEFORE writing the clipboard.
                    # An absent executor ID must pass all current gates using the same frozen request.
                observed = self.guarded_observation([])
                current = self.now().astimezone(SHANGHAI)
                held = guarded_snapshot(observed["snapshot"])
                reserved_names = {o["symbol"] for o in buy["cash_plan"]["prepared"]}
                ceiling = orders[0]["max_positions"]
                remaining = buy["cash_plan"]["cash"] - reserved_cost + (buy_cost(order) if child["attempted"] else 0)
                cash = min(observed["snapshot"]["account"]["available_cash"], remaining)
                reason = ""
                if current.strftime("%H:%M:%S") >= "14:59:00":
                    reason = "submission window missed"
                elif self.exposure() and next(o for o in orders if o["client_order_id"] == order["id"])["reason"] == "exposure_topup":
                    if order["symbol"] not in held:
                        reason = "exposure topup holding no longer exists"
                    elif len(held | reserved_names) > ceiling:
                        reason = "guarded residual positions/reservations exceed position slot"
                elif order["symbol"] in held or len(held | set(buy["cash_plan"]["held"]) | reserved_names) > ceiling:
                    reason = "guarded residual positions/reservations exceed position slot"
                if not reason and buy_cost(order) > cash + 1e-9:
                    reason = "fresh cash below frozen guarded order cost"
                if not reason and self.exposure():
                    values = exposure_held_values(observed["snapshot"], current)
                    held_total = sum(values.values())
                    known = {o["id"]: o for o in self.journal["latest"]["orders"]}
                    pending_value = 0.0
                    for reserved in buy["requests"]:
                        pending = reserved["request"]["orders"][0]
                        if reserved is child or not reserved["attempted"] or reserved["skipped"]:
                            continue
                        evidence = known.get(pending["id"], {})
                        if evidence.get("status") not in TERMINAL:
                            pending_value += max(0, pending["quantity"] - evidence.get("filled_quantity", 0)) * pending["price"]
                    account = observed["snapshot"]["account"]
                    # Our pending buys can move available cash into frozen cash.
                    # Include only that evidenced reservation in NAV, then count
                    # its unfilled stock value once against the exposure ceiling.
                    own_frozen = min(account["frozen_cash"], pending_value)
                    total = account["available_cash"] + held_total + own_frozen
                    fee_buffer = 0.0006 * total + 10.0 * len(buy["cash_plan"]["candidates"])
                    headroom = max(0.0, orders[0]["exposure_cap"] * total - held_total - fee_buffer)
                    if pending_value + order["quantity"] * order["price"] > headroom + 1e-9:
                        reason = "fresh exposure headroom below frozen guarded order value"
                if reason:
                    original = next(o for o in orders if o["client_order_id"] == order["id"])
                    child["skipped"].append(unsubmitted(original, reason, "EXPIRED" if "window" in reason else "SKIPPED"))
                    child["acknowledged"] = True
                    buy["skipped"].extend(child["skipped"])
                    self.save()
                    continue
                if not child["attempted"]:
                    reserved_cost += buy_cost(order)
                child["attempted"] = True
                self.save()  # Reserve names and cash even when submit/response is uncertain.
                self.dispatch(child)
            buy["acknowledged"] = all(c["acknowledged"] for c in buy["requests"])
            for child in buy["requests"]:
                for skipped in child["skipped"]:
                    if skipped not in buy["skipped"]:
                        buy["skipped"].append(skipped)
            self.save()
        self.export_fills()
        if now.strftime("%H:%M:%S") >= "17:00:00":
            self.postclose()
        return self.journal["latest"]

    def closure_matches(self):
        meta = self.journal.get("day_order_reconciliation")
        return not meta or (not self.journal["latest"].get("query_error")
                            and self.journal["latest"]["orders"] == meta["evidence"]["observation"]["orders"])

    def postclose(self):
        """Reconcile all account evidence before overlaying expiry; never rewrite raw orders."""
        state = self.journal
        meta = state.get("day_order_reconciliation")
        if not self.closure_matches():
            state["postclose_reconcile_error"] = "ORDER evidence changed after day-order reconciliation"
            self.save()
            return
        if state["snapshot_exported"] and state["exported"] and (not meta or meta.get("acknowledged")):
            return
        try:
            observed = self.call(self.request("snapshot", symbols=[]))
            if observed.get("query_error"):
                raise ValueError(observed["query_error"])
            guarded_snapshot(observed.get("snapshot"))
            if not state["snapshot_exported"]:
                self.export_account(observed["snapshot"], observed["ts"])
            if state["exported"] and not meta:
                return
            if "day-close-v1" not in observed.get("capabilities", []):
                raise ValueError("update QMT strategy: day-close-v1 capability missing")
            ignored = self.working_orders_clear(observed["snapshot"], allow_sells=True)
            now = self.now().astimezone(SHANGHAI)
            result = reconcile_day_orders(state, observed, now, ignored_prior_orders=ignored)
            if not result["zero_fill_orders"]:
                raise ValueError("no verified zero-fill day orders to close")
            if meta is None:
                meta = dict(method="verified_postclose_day_order_expiry", at=now.isoformat(),
                            evidence=dict(observation=observed, ignored_prior_orders=ignored),
                            acknowledged=False, **result)
                state["day_order_reconciliation"] = meta
                self.save()
            elif (result["zero_fill_orders"] != meta["zero_fill_orders"]
                  or result["exact_fills"] != meta["exact_fills"] or not self.closure_matches()):
                raise ValueError("postclose evidence changed before close acknowledgment")
            self.export_fills()
            if not state["exported"]:
                raise ValueError("final receipt not durably published")
            if "request" not in meta:
                meta["request"] = self.request("close_day", orders=meta["evidence"]["observation"]["orders"])
                self.save()
            reply = self.call(meta["request"])
            if reply.get("day_closed") is not True or not self.closure_matches():
                raise ValueError("QMT did not acknowledge reconciled day closure")
            meta["acknowledged"] = True
            state.pop("postclose_reconcile_error", None)
        except (OSError, ValueError, RuntimeError, KeyError, TypeError) as exc:
            state["postclose_reconcile_error"] = str(exc)
        self.save()

    def step(self):
        now = self.now().astimezone(SHANGHAI)
        if now.date().isoformat() != self.day:
            raise RuntimeError("daily process crossed midnight; start a new scheduled run")
        self.discover()
        if not self.journal:
            return None
        if self.guarded():
            return self.guarded_step(now)
        phases = self.journal["phases"]
        # Resume an in-flight request before poll: never overwrite a pending trade.
        for phase in phases.values():
            if phase["request"] and not phase["acknowledged"]:
                self.dispatch(phase)
        reply = self.call(self.request("poll"))
        for side, start, end in (("SELL", "14:55:00", "14:57:05"), ("BUY", "14:57:05", "14:59:00")):
            if side in phases:
                continue
            orders = [o for o in self.journal["batch"]["orders"] if o["side"] == side]
            wall = now.strftime("%H:%M:%S")
            if orders and wall < start:
                continue
            prepared, skipped = [], []
            if orders and wall >= end:
                skipped = [
                    dict(
                        id=o["client_order_id"],
                        status="EXPIRED",
                        quantity=o["quantity"],
                        filled_quantity=0,
                        average_price=0,
                        broker_orders=[],
                        error="submission window missed",
                    )
                    for o in orders
                ]
            elif orders:
                if reply.get("query_error"):
                    return reply
                if side == "BUY":
                    states = {o["id"]: o["status"] for o in reply["orders"]}
                    sell = phases.get("SELL")
                    if sell is None or any(
                        states.get(o["id"]) in (None, "UNKNOWN", "SUBMITTED")
                        for o in (sell["request"] or {}).get("orders", [])
                    ):
                        return reply
                observation = self.call(self.request("snapshot", symbols=sorted({o["stock_code"] for o in orders})))
                if observation.get("query_error"):
                    return observation
                # The observation may have taken seconds; never submit outside the window.
                observed_at = self.now().astimezone(SHANGHAI)
                if observed_at.strftime("%H:%M:%S") >= end:
                    return observation
                prepared, skipped = prepare_orders(orders, observation["snapshot"], observed_at)
            request = (
                self.request("trade", orders=prepared, expires_at=self.day + "T" + end + "+08:00") if prepared else None
            )
            phase = dict(request=request, skipped=skipped, acknowledged=not prepared)
            phases[side] = phase
            self.save()  # Durable journal BEFORE any clipboard write that can trade.
            if request:
                self.dispatch(phase)
                reply = self.journal["latest"]
        self.export_fills()
        if now.strftime("%H:%M:%S") >= "17:00:00" and not self.journal["snapshot_exported"]:
            observed = self.call(self.request("snapshot", symbols=[]))
            self.export_account(observed["snapshot"], observed["ts"])
        return self.journal["latest"]

    def publish(self, prefix, rows, suffix=""):
        batch_id = self.journal["batch"]["header"]["batch_id"]
        path = self.root / "outbound" / (prefix + "_" + batch_id + suffix + ".jsonl")
        wire = "".join(dumps(row) + "\n" for row in rows)
        if prefix == "fills":
            archived = self.root / "archive" / path.name
            if archived.exists():
                if archived.read_text(encoding="utf-8") != wire or not archived.with_suffix(".done").exists():
                    raise ValueError("archived fill receipt differs from durable publication")
                return
            if path.with_suffix(".done").exists():
                if not path.exists() or path.read_text(encoding="utf-8") != wire:
                    raise ValueError("completed fill receipt differs from durable publication")
                return
        atomic_write(path, wire)
        atomic_write(path.with_suffix(".done"), "done\n")

    def export_fills(self):
        state = self.journal
        if state["exported"] or len(state["phases"]) != 2 or state["latest"].get("query_error"):
            return
        if not self.closure_matches():
            raise ValueError("ORDER evidence changed after day-order reconciliation")
        publications = state.setdefault("receipt_exports", {})
        # Complete every persisted intent in order, even if the next poll has
        # advanced an order. Publication may have crashed after exposing .done.
        for publication in sorted(publications.values(), key=lambda item: item["sequence"]):
            if not publication["published"]:
                self.publish("fills", publication["rows"], suffix=publication["suffix"])
                publication["published"] = True
                self.save()
        prices = {}
        independent_prices = "day-close-v1" in state["latest"].get("capabilities", [])
        if independent_prices and any(o["status"] in TERMINAL and o["filled_quantity"]
                                      for o in state["latest"]["orders"]):
            observation = state["latest"]
            if observation.get("snapshot") is None:
                observation = self.call(self.request("snapshot", symbols=[]))
            errors = []
            for parent in observation["orders"]:
                if parent["status"] not in TERMINAL or not parent["filled_quantity"]:
                    continue
                try:
                    prices.update(confirmed_fill_prices(dict(observation, orders=[parent])))
                except (ValueError, KeyError, TypeError) as exc:
                    errors.append(parent["id"] + ": " + str(exc))
            if errors:
                state["receipt_reconcile_error"] = "; ".join(errors)
            else:
                state.pop("receipt_reconcile_error", None)
            self.save()
            if not self.closure_matches():
                raise ValueError("ORDER evidence changed after day-order reconciliation")
        known = {item["id"]: item for item in state["latest"]["orders"]}
        for phase in state["phases"].values():
            if not phase["acknowledged"]:
                return
            known.update({item["id"]: item for item in phase["skipped"]})
        closure = state.get("day_order_reconciliation", {})
        for expiry in closure.get("zero_fill_orders", []):
            original = known[expiry["client_order_id"]]
            known[expiry["client_order_id"]] = dict(original, status="EXPIRED",
                                                  error="当日未成交：17点委托、成交及持仓核对一致")
        rows, all_terminal = [], True
        for order in state["batch"]["orders"]:
            result = known.get(order["client_order_id"])
            if result is None or result["status"] not in TERMINAL + ("SKIPPED",):
                all_terminal = False
                continue
            filled = result["filled_quantity"]
            if filled and independent_prices and order["client_order_id"] not in prices:
                all_terminal = False
                continue
            average = finite(result["average_price"], "fill price")
            average = prices.get(order["client_order_id"], average)
            exact = closure.get("exact_fills", {}).get(order["client_order_id"])
            if exact:
                average = exact["average_price"]
            if filled and average <= 0:
                raise ValueError("positive fill has no usable price")
            status = result["status"]
            if status == "CANCELED":
                status = "PARTIAL" if filled else "SKIPPED"
            requested = result["quantity"]
            message = result.get("error", "")
            if order["side"] == "BUY" and requested == 0 and filled == 0:
                # Legacy importer requires positive requested_qty even when no
                # order was submitted; match the old bridge's 100-share marker.
                requested = 100
                message = "not submitted (legacy requested_qty marker=100); " + message
            rows.append(
                dict(
                    type="fill_event",
                    batch_id=state["batch"]["header"]["batch_id"],
                    client_order_id=order["client_order_id"],
                    mode="LIVE",
                    stock_code=order["stock_code"],
                    side=order["side"],
                    status=status,
                    requested_qty=requested,
                    filled_qty=filled,
                    avg_price=average,
                    qmt_order_id=",".join(o["broker_order_id"] for o in result["broker_orders"]),
                    message=message,
                    ts=state["latest"]["ts"],
                    netted_qty=0,
                    netting_close=0.0,
                    intended_qty=requested,
                )
            )
        if not rows and not all_terminal:
            return
        # Freeze publication bytes before exposing .done. A restart after Mac
        # archival must use this exact receipt, including its original timestamp.
        identity = [{key: value for key, value in row.items() if key != "ts"} for row in rows]
        digest = hashlib.sha256(dumps(identity).encode("utf-8")).hexdigest()
        key = "final" if all_terminal else digest
        publication = publications.get(key)
        if publication is None:
            sequence = len(publications) + 1
            publication = dict(rows=rows, suffix="" if all_terminal else "_partial_%06d_%s" % (sequence, digest[:16]),
                               published=False, fingerprint=digest, sequence=sequence)
            publications[key] = publication
            self.save()
        elif publication["fingerprint"] != digest:
            raise ValueError("final receipt changed after durable publication intent")
        if not publication["published"]:
            self.publish("fills", publication["rows"], suffix=publication["suffix"])
            publication["published"] = True
        state["exported"] = all_terminal
        if all_terminal and closure:
            wire = "".join(dumps(row) + "\n" for row in publication["rows"])
            closure["fill_receipt_sha256"] = hashlib.sha256(wire.encode("utf-8")).hexdigest()
        self.save()

    def export_account(self, snapshot, stamp):
        common = dict(batch_id=self.journal["batch"]["header"]["batch_id"], trade_date=self.day, ts=stamp)
        rows = [dict(type="account_snapshot", **common, **snapshot["account"])]
        rows.extend(dict(type="broker_position", **common, **position) for position in snapshot["positions"])
        self.publish("account", rows)
        self.journal["snapshot_exported"] = True
        self.save()

    def complete(self):
        return self.journal is None or (self.journal["exported"] and self.journal["snapshot_exported"]
                                       and self.closure_matches()
                                       and self.journal.get("day_order_reconciliation", {}).get("acknowledged", True))
