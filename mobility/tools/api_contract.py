"""Authored public HTTP/CLI schemas; no application or reference implementation.

Generate the complete private contract, then project only active surfaces for a
requirement. x-since/x-enum-since annotations MUST NOT reach solver exports.
"""
from __future__ import annotations

import copy


def ref(name):
    return {"$ref": f"#/$defs/{name}"}


def obj(properties, required=None):
    return {"type": "object", "properties": properties,
            "required": list(properties) if required is None else required,
            "additionalProperties": False}


def array(items):
    return {"type": "array", "items": items}


def since(number, schema):
    return {**schema, "x-since": number}


def values(mapping):
    return {"type": "string", "enum": list(mapping), "x-enum-since": mapping}


ID = {"type": "string", "minLength": 1, "maxLength": 128, "pattern": "^[A-Za-z0-9_-]+$"}
TEXT = {"type": "string", "minLength": 1, "maxLength": 2000}
TIME = {"type": "string", "format": "date-time", "pattern": "(Z|[+-][0-9]{2}:[0-9]{2})$"}
CENT = {"type": "integer", "minimum": 0}
SIGNED = {"type": "integer"}
BOOL = {"type": "boolean"}
PIN = {"type": "string", "minLength": 6, "maxLength": 128, "writeOnly": True}
NULL_ID = {"anyOf": [ID, {"type": "null"}]}


def build_contract():
    schemas = {
        "Empty": obj({}),
        "Error": obj({"error": obj({"code": ID, "message": TEXT,
                                     "retry_after_seconds": since(46, CENT)}, ["code", "message"])}),
        "Ack": obj({"status": {"const": "ok"}}),
        "Live": obj({"status": {"const": "ok"}}),
        "Ready": obj({"status": {"const": "ok"}, "now": since(2, TIME),
                      "database": since(3, {"const": "ready"}), "schema_version": since(3, CENT)}),
        "Coordinate": obj({"lat": {"type": "number", "minimum": -90, "maximum": 90},
                           "lon": {"type": "number", "minimum": -180, "maximum": 180}}),
        "Registration": obj({"name": TEXT, "email": {"type": "string", "format": "email", "maxLength": 254}, "pin": PIN}),
        "ProfilePatch": {**obj({"name": TEXT, "email": {"type": "string", "format": "email"}}, []), "minProperties": 1},
        "Rider": obj({"id": ID, "name": TEXT, "email": {"type": ["string", "null"]},
                      "account_status": since(37, {"enum": ["active", "suspended", "anonymized"]})}),
        "Driver": obj({"id": ID, "name": TEXT, "email": {"type": ["string", "null"]}, "active_vehicle_id": NULL_ID,
                       "availability": since(7, {"enum": ["offline", "online"]}),
                       "account_status": since(37, {"enum": ["active", "suspended", "anonymized"]})}),
        "VehicleInput": obj({"plate": TEXT, "capacity": {"type": "integer", "minimum": 1, "maximum": 20},
                             "category": values({"basic": 5, "premium": 28, "accessible": 28}),
                             "active": BOOL}, ["plate", "capacity", "category"]),
        "Vehicle": obj({"id": ID, "driver_id": ID, "plate": TEXT, "capacity": {"type": "integer", "minimum": 1},
                        "category": values({"basic": 5, "premium": 28, "accessible": 28}), "active": BOOL}),
        "VehicleSelection": obj({"vehicle_id": ID}),
        "TokenInput": obj({"role": values({"rider": 6, "driver": 6, "operator": 6}), "subject_id": ID, "pin": PIN}),
        "Token": obj({"access_token": TEXT, "token_type": {"const": "Bearer"}, "expires_at": TIME}),
        "Principal": obj({"subject_id": ID, "role": {"enum": ["rider", "driver", "operator"]},
                          "expires_at": TIME, "scopes": since(36, array({"enum": ["support", "finance", "operations"]}))}),
        "Availability": obj({"status": {"enum": ["online", "offline"]}}),
        "LocationInput": obj({"position": ref("Coordinate"), "recorded_at": TIME}),
        "Location": obj({"driver_id": ID, "position": ref("Coordinate"), "recorded_at": TIME, "fresh": BOOL, "ignored": BOOL}),
        "NearbyQuery": obj({"lat": {"type": "number", "minimum": -90, "maximum": 90},
                            "lon": {"type": "number", "minimum": -180, "maximum": 180},
                            "radius_m": {"type": "number", "exclusiveMinimum": 0},
                            "category": since(28, {"enum": ["basic", "premium", "accessible"]}),
                            "passenger_count": since(28, {"type": "integer", "minimum": 1, "maximum": 20})}, ["lat", "lon", "radius_m"]),
        "NearbyItem": obj({"driver_id": ID, "vehicle_id": ID, "distance_m": {"type": "number", "minimum": 0}}),
        "QuoteInput": obj({"pickup": ref("Coordinate"), "dropoff": ref("Coordinate"),
                           "category": since(28, {"enum": ["basic", "premium", "accessible"]}),
                           "passenger_count": since(28, {"type": "integer", "minimum": 1, "maximum": 20}),
                           "stops": since(29, {**array(ref("Coordinate")), "maxItems": 5}),
                           "promotion_code": since(33, ID)}, ["pickup", "dropoff"]),
        "Quote": obj({"id": ID, "rider_id": ID, "pickup": ref("Coordinate"), "dropoff": ref("Coordinate"),
                      "distance_m": CENT, "total_cents": CENT, "currency": {"const": "USD"}, "expires_at": TIME,
                      "expired": BOOL, "base_cents": CENT, "distance_cents": CENT, "minimum_cents": CENT,
                      "category": since(28, {"enum": ["basic", "premium", "accessible"]}),
                      "passenger_count": since(28, {"type": "integer", "minimum": 1}),
                      "stops": since(29, array(ref("Coordinate"))), "surge_multiplier": since(31, {"type": "number", "minimum": 1, "maximum": 2}),
                      "discount_cents": since(33, CENT), "promotion_code": since(33, NULL_ID),
                      "policy_version": since(48, ID), "pickup_zone_id": since(50, ID)}),
        "Booking": obj({"quote_id": ID}),
        "Trip": obj({"id": ID, "rider_id": ID, "quote_id": ID,
                     "status": values({"requested": 11, "assigned": 13, "in_progress": 14, "completed": 14,
                                       "cancelled": 15, "service_unavailable": 50}),
                     "fare_cents": CENT, "currency": {"const": "USD"}, "created_at": TIME,
                     "driver_id": since(12, NULL_ID), "offer_id": since(12, NULL_ID),
                     "accepted_at": since(13, {"anyOf": [TIME, {"type": "null"}]}),
                     "started_at": since(14, {"anyOf": [TIME, {"type": "null"}]}),
                     "completed_at": since(14, {"anyOf": [TIME, {"type": "null"}]}),
                      "cancelled_at": since(15, {"anyOf": [TIME, {"type": "null"}]}),
                      "cancellation_actor_id": since(15, NULL_ID),
                      "cancellation_rule": since(15, {"enum": [None, "requested_free", "rider_before_grace", "rider_after_grace", "driver_free"]}),
                      "cancellation_fee_cents": since(15, CENT), "reached_stops": since(29, CENT),
                     "version": since(30, {"type": "integer", "minimum": 1}),
                     "amendment_status": since(30, {"enum": ["none", "pending", "committed", "declined"]}),
                     "policy_version": since(48, ID)}),
        "Offer": obj({"id": ID, "trip_id": ID, "driver_id": ID, "expires_at": TIME,
                      "status": values({"offered": 12, "accepted": 13, "rejected": 13, "expired": 13,
                                        "revoked": 15})}),
        "OperationKey": obj({"operation_key": ID}),
        "Payment": obj({"id": ID, "trip_id": ID, "operation_key": ID, "provider_id": NULL_ID,
                        "status": {"enum": ["pending", "authorized", "captured", "declined", "voided"]},
                        "authorized_cents": CENT, "captured_cents": CENT, "currency": {"const": "USD"},
                        "refunded_cents": since(19, CENT), "remaining_refundable_cents": since(19, CENT),
                        "credit_authorized_cents": since(34, CENT), "provider_authorized_cents": since(34, CENT),
                        "credit_captured_cents": since(34, CENT), "provider_captured_cents": since(34, CENT)}),
        "Callback": obj({"event_id": ID, "payment_id": ID, "operation_key": ID,
                         "status": {"enum": ["authorized", "captured", "declined", "voided"]},
                         "amount_cents": CENT, "currency": {"const": "USD"}, "occurred_at": TIME}),
        "RefundInput": obj({"amount_cents": {"type": "integer", "minimum": 1}, "operation_key": ID}),
        "Refund": obj({"id": ID, "payment_id": ID, "operation_key": ID, "amount_cents": CENT,
                       "status": {"enum": ["pending", "succeeded", "failed"]},
                       "credit_cents": since(34, CENT), "provider_cents": since(34, CENT)}),
        "ReceiptLine": obj({"kind": ID, "amount_cents": SIGNED}),
        "Receipt": obj({"trip_id": ID, "currency": {"const": "USD"}, "lines": array(ref("ReceiptLine")),
                        "captured_cents": CENT, "refunded_cents": CENT, "net_paid_cents": CENT}),
        "LimitArgs": obj({"limit": {"type": "integer", "minimum": 1, "maximum": 1000}}, []),
        "WorkResult": obj({"processed": CENT, "pending": CENT, "quarantined": CENT}),
        "EventDiagnostic": obj({"event_id": ID, "kind": ID, "state": ID, "attempts": CENT, "error_code": NULL_ID}),
        "EventEnvelope": obj({"event_id": ID, "kind": ID, "entity_kind": {"enum": ["trip", "payment"]},
                              "entity_id": ID, "version": {"type": "integer", "minimum": 1},
                              "status": ID, "net_cents": CENT, "occurred_at": TIME}),
        "EventAttempt": obj({"sequence": {"type": "integer", "minimum": 1}, "raw_body": {"type": "string"},
                             "accepted": BOOL}),
        "EventInspect": obj({"attempts": array(ref("EventAttempt"))}),
        "EventInjectionArgs": obj({"state": TEXT, "input": TEXT}),
        "EventInjection": obj({"raw_bodies": array({"type": "string"})}),
        "EventScenarios": obj({"fail_attempts": {**array({"type": "integer", "minimum": 1}), "uniqueItems": True}}),
        "Projection": obj({"entity_id": ID, "kind": {"enum": ["trip", "payment"]}, "status": ID,
                           "applied_event_ids": {**array(ID), "uniqueItems": True}, "net_cents": CENT}),
        "AuditItem": obj({"id": ID, "sequence": CENT, "actor_id": ID, "entity_id": ID,
                          "action": ID, "occurred_at": TIME, "operation_key": NULL_ID}),
        "ScheduleInput": obj({"pickup": ref("Coordinate"), "dropoff": ref("Coordinate"), "pickup_at": TIME,
                              "quote_id": since(32, ID)}, ["pickup", "dropoff", "pickup_at", "quote_id"]),
        "Schedule": obj({"id": ID, "rider_id": ID, "pickup": ref("Coordinate"), "dropoff": ref("Coordinate"), "pickup_at": TIME,
                         "status": values({"scheduled": 26, "cancelled": 26, "dispatched": 27, "unfulfilled": 27,
                                           "service_unavailable": 50}),
                         "trip_id": since(27, NULL_ID), "quote_id": since(32, ID),
                         "guaranteed_cents": since(32, CENT), "version": since(32, {"type": "integer", "minimum": 1})}),
        "Amendment": obj({"expected_version": {"type": "integer", "minimum": 1}, "quote_id": ID, "operation_key": ID}),
        "CreditEntry": obj({"id": ID, "operation_key": ID, "amount_cents": SIGNED, "occurred_at": TIME}),
        "CreditBalance": obj({"rider_id": ID, "available_cents": CENT, "reserved_cents": CENT, "entries": array(ref("CreditEntry"))}),
        "Earning": obj({"id": ID, "trip_id": ID, "amount_cents": SIGNED, "occurred_at": TIME}),
        "Earnings": obj({"driver_id": ID, "balance_cents": SIGNED, "entries": array(ref("Earning"))}),
        "PayoutInput": obj({"driver_id": ID, "operation_key": ID}),
        "Payout": obj({"id": ID, "driver_id": ID, "operation_key": ID, "amount_cents": {"type": "integer", "minimum": 1},
                       "status": {"enum": ["pending", "succeeded", "failed"]}, "provider_id": NULL_ID}),
        "Reason": obj({"reason": {**TEXT, "maxLength": 500}, "operation_key": ID}),
        "AssignmentOverride": obj({"driver_id": ID, "reason": {**TEXT, "maxLength": 500}, "operation_key": ID}),
        "AccountState": obj({"id": ID, "kind": {"enum": ["rider", "driver"]}, "status": {"enum": ["active", "suspended", "anonymized"]}}),
        "ReportQuery": obj({"from": TIME, "to": TIME, "status": ID, "page_size": {"type": "integer", "minimum": 1, "maximum": 100, "default": 50}, "cursor": TEXT}, []),
        "TripReport": obj({"items": array(ref("Trip")), "snapshot_id": ID, "next_cursor": {"type": ["string", "null"]},
                           "snapshot_expires_at": TIME, "count": CENT, "total_cents": CENT}),
        "SettlementReport": obj({"items": array(ref("Payment")), "snapshot_id": ID, "next_cursor": {"type": ["string", "null"]},
                                 "snapshot_expires_at": TIME, "count": CENT, "total_cents": CENT}),
        "Deletion": obj({"id": ID, "status": {"enum": ["pending", "completed"]}}),
        "RatingInput": obj({"score": {"type": "integer", "minimum": 1, "maximum": 5}}),
        "Rating": obj({"id": ID, "trip_id": ID, "author_id": ID, "target_id": ID, "score": {"type": "integer", "minimum": 1, "maximum": 5}, "editable_until": TIME}),
        "RatingSummary": obj({"subject_id": ID, "count": CENT, "mean": {"type": "number", "minimum": 0, "maximum": 5}}),
        "IncidentInput": obj({"narrative": {"type": "string", "minLength": 1, "maxLength": 4000}}),
        "IncidentResolution": obj({"reason": {**TEXT, "maxLength": 500}, "suspend_subject": BOOL, "subject_id": NULL_ID, "operation_key": ID}),
        "Incident": obj({"id": ID, "trip_id": ID, "reporter_id": ID, "narrative": {"type": "string", "minLength": 1, "maxLength": 4000},
                         "status": {"enum": ["submitted", "reviewed", "resolved"]}}),
        "Shift": obj({"driver_id": ID, "worked_seconds": CENT, "rest_seconds": CENT, "eligible": BOOL}),
        "ProviderHealth": obj({"state": {"enum": ["closed", "open", "half_open"]}, "consecutive_failures": CENT,
                               "open_until": {"anyOf": [TIME, {"type": "null"}]}}),
        "ProviderInspectArgs": obj({"state": TEXT}),
        "ProviderOperation": obj({"operation_key": ID, "kind": values({"authorize": 17, "capture": 17, "void": 17,
                                                                         "query": 17, "refund": 19, "payout": 35}),
                                  "subject_id": ID, "provider_id": NULL_ID,
                                  "outcome": {"enum": ["approved", "declined", "absent"]}, "amount_cents": CENT, "currency": {"const": "USD"}}),
        "ProviderCall": obj({"operation_key": ID, "kind": values({"authorize": 17, "capture": 17, "void": 17,
                                                                    "query": 17, "refund": 19, "payout": 35}), "attempt": {"type": "integer", "minimum": 1}}),
        "ProviderInspect": obj({"operations": array(ref("ProviderOperation")), "calls": array(ref("ProviderCall"))}),
        "BackupArgs": obj({"output": TEXT}),
        "RestoreArgs": obj({"input": TEXT, "database": TEXT}),
        "BackupResult": obj({"manifest_path": TEXT, "sha256": {"type": "string", "pattern": "^[0-9a-f]{64}$"}}),
        "PolicyInput": obj({"version": ID, "expected_active_version": NULL_ID, "settings": ref("Settings")}),
        "Policy": obj({"version": ID, "activated_at": TIME, "settings": ref("Settings")}),
        "StatementEntry": obj({"event_id": ID, "operation_key": ID, "kind": {"enum": ["capture", "refund", "payout"]},
                               "amount_cents": CENT, "currency": {"const": "USD"}}),
        "Statement": obj({"statement_id": ID, "entries": array(ref("StatementEntry"))}),
        "ReconcileArgs": obj({"statement": TEXT, "signature": TEXT, "dry_run": BOOL}, ["statement", "signature"]),
        "Reconciliation": obj({"id": ID, "applied": CENT, "duplicates": CENT, "conflicts": CENT, "dry_run": BOOL}),
        "Zone": obj({"id": ID, "priority": {"type": "integer"}, "south": {"type": "number", "minimum": -90, "maximum": 90},
                     "north": {"type": "number", "minimum": -90, "maximum": 90}, "west": {"type": "number", "minimum": -180, "maximum": 180},
                     "east": {"type": "number", "minimum": -180, "maximum": 180}, "active": BOOL,
                     "categories": {**array({"enum": ["basic", "premium", "accessible"]}), "minItems": 1, "uniqueItems": True}, "allow_cross_zone": BOOL}),
    }
    # Exact configuration keys; active-field projection prevents exposing future features.
    schemas["Settings"] = obj({
        "host": {"type": "string", "default": "127.0.0.1"}, "port": {"type": "integer", "minimum": 1, "maximum": 65535, "default": 8000},
        "database_path": since(2, {"type": "string", "default": "mobility.sqlite"}),
        "now": since(2, {"anyOf": [TIME, {"type": "null"}], "default": None}),
        "migrations_dir": since(3, {"type": ["string", "null"], "default": None}),
        "token_secret": since(6, {**TEXT, "minLength": 32, "writeOnly": True}),
        "operators": since(6, {**array(obj({"id": ID, "pin": PIN,
                                            "scopes": since(36, {**array({"enum": ["support", "finance", "operations"]}),
                                                                "uniqueItems": True, "default": []})}, ["id", "pin"])),
                               "writeOnly": True}),
        "token_ttl_seconds": since(6, {"const": 3600}),
        "location_ttl_seconds": since(8, {"const": 120}),
        "base_cents": since(10, {"type": "integer", "minimum": 0, "default": 200}),
        "cents_per_km": since(10, {"type": "integer", "minimum": 0, "default": 100}),
        "minimum_cents": since(10, {"type": "integer", "minimum": 0, "default": 300}),
        "quote_ttl_seconds": since(10, {"const": 300}), "offer_ttl_seconds": since(12, {"const": 30}),
        "surge_enabled": since(31, {"type": "boolean", "default": False}),
        "surge_middle_multiplier": since(31, {"type": "number", "minimum": 1, "maximum": 2, "default": 1.5}),
        "surge_max_multiplier": since(31, {"type": "number", "minimum": 1, "maximum": 2, "default": 2}),
        "surge_lower_ratio": since(31, {"const": 1}), "surge_upper_ratio": since(31, {"const": 2}),
        "provider_state_path": since(17, TEXT), "provider_secret": since(18, {**TEXT, "minLength": 32, "writeOnly": True}),
        "event_state_path": since(22, TEXT),
        "promotions": since(33, array(obj({"code": ID, "percent": {"type": "integer", "minimum": 1, "maximum": 100},
                                          "cap_cents": CENT, "valid_from": TIME, "valid_until": TIME,
                                          "per_rider_limit": {"type": "integer", "minimum": 1}}))),
        "retention_days": since(40, {"type": "integer", "minimum": 1, "default": 365}),
        "dispatch_mode": since(44, {"enum": ["nearest", "fair"], "default": "nearest"}),
        "breaker_failures": since(45, {"type": "integer", "minimum": 1, "default": 3}),
        "breaker_open_seconds": since(45, {"type": "integer", "minimum": 1, "default": 60}),
        "rate_limits": since(46, array(obj({"route_id": ID, "count": {"type": "integer", "minimum": 1},
                                            "window_seconds": {"type": "integer", "minimum": 1}}))),
        "zones": since(50, array(ref("Zone")))}, [])
    schemas["PublicSettings"] = copy.deepcopy(schemas["Settings"])
    schemas["PublicSettings"]["properties"] = {key: value for key, value in schemas["Settings"]["properties"].items()
                                               if not value.get("writeOnly")}
    schemas["PublicSettings"]["properties"].pop("provider_state_path")
    schemas["PublicSettings"]["properties"].pop("event_state_path")
    policy_keys = {"base_cents", "cents_per_km", "minimum_cents", "promotions", "retention_days",
                   "dispatch_mode", "breaker_failures", "breaker_open_seconds", "rate_limits", "zones",
                   "surge_enabled", "surge_middle_multiplier", "surge_max_multiplier", "surge_lower_ratio", "surge_upper_ratio"}
    schemas["PolicySettings"] = obj({key: value for key, value in schemas["PublicSettings"]["properties"].items()
                                    if key in policy_keys}, [])
    schemas["PolicyInput"]["properties"]["settings"] = ref("PolicySettings")
    schemas["Policy"]["properties"]["settings"] = ref("PolicySettings")
    fault_points = {"migration.before_commit": 3, "booking.before_commit": 11,
                    "payment.after_provider_before_ack": 17, "assignment.before_commit": 21,
                    "outbox.after_delivery_before_ack": 22, "consumer.before_receipt_commit": 23,
                    "payout.after_provider_before_ack": 35, "retention.before_commit": 40,
                    "incident.before_commit": 42, "restore.before_activation": 47,
                    "policy.before_commit": 48, "reconciliation.before_commit": 49}
    schemas["FaultSpec"] = obj({"point": values(fault_points), "occurrence": {"type": "integer", "minimum": 1},
                               "action": {"enum": ["raise_io_error", "exit_process"]}})
    schemas["ScenarioRules"] = obj({"rules": array(obj({
        "kind": values({"authorize": 17, "capture": 17, "void": 17, "refund": 19, "payout": 35}),
        "ordinal": {"type": "integer", "minimum": 1},
        "outcome": {"enum": ["approved", "declined", "transient_failure", "unknown_committed", "unknown_not_committed"]}}))})
    routes, commands = [], []

    def route(number, operation, method, path, request, response, status=200, auth="owner", query=None):
        headers = {}
        required_headers = []
        if auth == "provider-hmac":
            headers["X-Mobility-Signature"] = {"type": "string", "pattern": "^[0-9a-f]{64}$"}
            required_headers.append("X-Mobility-Signature")
        elif auth != "public":
            headers["Authorization"] = since(6, {"type": "string", "pattern": "^Bearer .+$"})
            required_headers.append("Authorization")
        if operation == "trip-create":
            headers["Idempotency-Key"] = since(16, ID)
        routes.append({"id": operation, "introduced": number, "method": method, "path": path,
                       "request": ref(request) if request else None, "query": ref(query) if query else None,
                       "headers": {**obj(headers, required_headers), "additionalProperties": True},
                       "response": ref(response), "success_status": status, "auth": auth,
                       "error_schema": ref("Error"), "body_encoding": "application/json",
                       "path_parameters": {part[1:-1]: ID for part in path.split("/") if part.startswith("{")}})

    def command(number, name, args, result, auth="local-operator"):
        commands.append({"id": name.replace(" ", "-"), "introduced": number, "command": name,
                         "arguments": ref(args), "stdout": ref(result), "success_exit": 0,
                         "failure_exit": 2, "stderr": ref("Error"), "auth": auth})

    route(1, "health-live", "GET", "/health/live", None, "Live", auth="public")
    route(1, "health-ready", "GET", "/health/ready", None, "Ready", auth="public")
    command(1, "serve", "Settings", "Ack", "local-process")
    command(3, "migrate", "Empty", "Ready")
    for number, plural, model in ((4, "riders", "Rider"), (5, "drivers", "Driver")):
        route(number, f"create-{plural}", "POST", f"/{plural}", "Registration", model, 201, "public")
        route(number, f"get-{plural}", "GET", f"/{plural}/{{id}}", None, model)
        route(number, f"patch-{plural}", "PATCH", f"/{plural}/{{id}}", "ProfilePatch", model)
    route(5, "create-vehicle", "POST", "/drivers/{id}/vehicles", "VehicleInput", "Vehicle", 201)
    route(5, "select-vehicle", "PATCH", "/drivers/{id}/active-vehicle", "VehicleSelection", "Driver")
    route(5, "update-vehicle", "PATCH", "/vehicles/{id}", "VehicleInput", "Vehicle")
    route(6, "auth-token", "POST", "/auth/token", "TokenInput", "Token", auth="public")
    route(6, "auth-me", "GET", "/auth/me", None, "Principal", auth="authenticated")
    route(7, "availability", "PATCH", "/drivers/{id}/availability", "Availability", "Driver")
    route(8, "put-location", "PUT", "/drivers/{id}/location", "LocationInput", "Location")
    route(8, "get-location", "GET", "/drivers/{id}/location", None, "Location")
    schemas["NearbyList"] = obj({"items": array(ref("NearbyItem"))})
    route(9, "nearby", "GET", "/drivers/nearby", None, "NearbyList", auth="rider-or-operator", query="NearbyQuery")
    route(10, "quote-create", "POST", "/quotes", "QuoteInput", "Quote", 201, "rider")
    route(10, "quote-get", "GET", "/quotes/{id}", None, "Quote")
    route(11, "trip-create", "POST", "/trips", "Booking", "Trip", 201, "rider")
    route(11, "trip-get", "GET", "/trips/{id}", None, "Trip")
    route(12, "dispatch", "POST", "/trips/{id}/dispatch", "Empty", "Offer", auth="rider-owner-or-operator")
    schemas["OfferList"] = obj({"items": array(ref("Offer"))})
    route(12, "driver-offers", "GET", "/drivers/{id}/offers", None, "OfferList")
    for action in ("accept", "reject"):
        route(13, f"offer-{action}", "POST", f"/offers/{{id}}/{action}", "Empty", "Offer", auth="recipient-driver")
    for action in ("start", "complete"):
        route(14, f"trip-{action}", "POST", f"/trips/{{id}}/{action}", "Empty", "Trip", auth="assigned-driver")
    route(15, "trip-cancel", "POST", "/trips/{id}/cancel", "Empty", "Trip", auth="rider-owner-or-assigned-driver")
    route(17, "payment-authorize", "POST", "/trips/{id}/payments/authorize", "OperationKey", "Payment", 201, "rider-owner")
    route(17, "payment-capture", "POST", "/payments/{id}/capture", "OperationKey", "Payment", auth="rider-owner-or-finance")
    route(17, "payment-get", "GET", "/payments/{id}", None, "Payment")
    command(17, "fixtures provider-inspect", "ProviderInspectArgs", "ProviderInspect", "local-test-inspection")
    route(18, "payment-callback", "POST", "/providers/payments/callbacks", "Callback", "Ack", auth="provider-hmac")
    route(19, "refund-create", "POST", "/payments/{id}/refunds", "RefundInput", "Refund", 201, "rider-owner-or-finance")
    schemas["RefundList"] = obj({"items": array(ref("Refund"))})
    route(19, "refund-list", "GET", "/payments/{id}/refunds", None, "RefundList")
    route(20, "receipt", "GET", "/trips/{id}/receipt", None, "Receipt", auth="rider-owner-or-finance")
    command(22, "events deliver", "LimitArgs", "WorkResult")
    command(22, "fixtures events-inspect", "ProviderInspectArgs", "EventInspect", "local-test-inspection")
    command(23, "fixtures events-inject", "EventInjectionArgs", "Ack", "local-test-injection")
    command(23, "events consume", "LimitArgs", "WorkResult")
    command(24, "recover", "Empty", "WorkResult")
    schemas["EventList"] = obj({"items": array(ref("EventDiagnostic"))})
    route(22, "event-diagnostics", "GET", "/admin/events", None, "EventList", auth="operations")
    route(23, "event-projection", "GET", "/admin/projections/{kind}/{id}", None, "Projection", auth="operations")
    routes[-1]["path_parameters"]["kind"] = {"enum": ["trip", "payment"]}
    schemas["AuditList"] = obj({"items": array(ref("AuditItem"))})
    for entity in ("trips", "payments"):
        route(25, f"audit-{entity}", "GET", f"/{entity}/{{id}}/audit", None, "AuditList")
    route(26, "schedule-create", "POST", "/scheduled-rides", "ScheduleInput", "Schedule", 201, "rider")
    route(26, "schedule-get", "GET", "/scheduled-rides/{id}", None, "Schedule")
    route(26, "schedule-cancel", "POST", "/scheduled-rides/{id}/cancel", "Empty", "Schedule")
    command(27, "schedules dispatch", "Empty", "WorkResult")
    route(29, "stop-arrive", "POST", "/trips/{id}/stops/{index}/arrive", "Empty", "Trip", auth="assigned-driver")
    routes[-1]["path_parameters"]["index"] = {"type": "integer", "minimum": 1, "maximum": 5}
    route(30, "trip-amend", "PATCH", "/trips/{id}", "Amendment", "Trip", auth="rider-owner")
    route(32, "schedule-amend", "PATCH", "/scheduled-rides/{id}", "Amendment", "Schedule", auth="rider-owner")
    route(34, "credits", "GET", "/riders/{id}/credits", None, "CreditBalance")
    route(35, "earnings", "GET", "/drivers/{id}/earnings", None, "Earnings", auth="driver-owner-or-finance")
    route(35, "payout-create", "POST", "/admin/payouts", "PayoutInput", "Payout", 201, "finance")
    schemas["PayoutList"] = obj({"items": array(ref("Payout"))})
    route(35, "payout-list", "GET", "/drivers/{id}/payouts", None, "PayoutList", auth="driver-owner-or-finance")
    route(36, "assignment-override", "POST", "/admin/trips/{id}/assignment", "AssignmentOverride", "Trip", auth="operations")
    for action in ("suspend", "reinstate"):
        route(37, f"account-{action}", "POST", f"/admin/accounts/{{kind}}/{{id}}/{action}", "Reason", "AccountState", auth="support")
        routes[-1]["path_parameters"]["kind"] = {"enum": ["rider", "driver"]}
    route(38, "account-view", "GET", "/admin/accounts/{kind}/{id}", None, "Rider", auth="scoped-operator")
    routes[-1]["path_parameters"]["kind"] = {"enum": ["rider", "driver"]}
    for entity, model in (("trips", "TripReport"), ("settlements", "SettlementReport")):
        route(39, f"report-{entity}", "GET", f"/admin/reports/{entity}", None, model, auth="scoped-operator", query="ReportQuery")
    route(40, "deletion", "POST", "/accounts/me/deletion-request", "Empty", "Deletion", 201)
    command(40, "retention clean", "Empty", "WorkResult")
    route(41, "rating-create", "POST", "/trips/{id}/ratings", "RatingInput", "Rating", 201, "trip-participant")
    route(41, "rating-edit", "PATCH", "/ratings/{id}", "RatingInput", "Rating", auth="rating-author")
    route(41, "rating-summary", "GET", "/accounts/{kind}/{id}/ratings", None, "RatingSummary", auth="authenticated")
    routes[-1]["path_parameters"]["kind"] = {"enum": ["rider", "driver"]}
    route(42, "incident-create", "POST", "/trips/{id}/incidents", "IncidentInput", "Incident", 201, "trip-participant")
    route(42, "incident-get", "GET", "/incidents/{id}", None, "Incident", auth="reporter-or-support")
    route(42, "incident-review", "POST", "/admin/incidents/{id}/review", "Reason", "Incident", auth="support")
    route(42, "incident-resolve", "POST", "/admin/incidents/{id}/resolve", "IncidentResolution", "Incident", auth="support")
    route(43, "shift", "GET", "/drivers/{id}/shift", None, "Shift", auth="driver-owner-or-operations")
    route(45, "provider-health", "GET", "/admin/providers/payments/health", None, "ProviderHealth", auth="operations")
    command(47, "backup", "BackupArgs", "BackupResult")
    command(47, "restore", "RestoreArgs", "Ack")
    route(48, "policy-validate", "POST", "/admin/policies/validate", "PolicyInput", "Ack", auth="operations")
    route(48, "policy-activate", "POST", "/admin/policies/activate", "PolicyInput", "Policy", auth="operations")
    route(48, "policy-active", "GET", "/admin/policies/active", None, "Policy", auth="operations")
    command(49, "finance reconcile", "ReconcileArgs", "Reconciliation")
    route(49, "reconciliation-get", "GET", "/admin/reconciliations/{id}", None, "Reconciliation", auth="finance")
    return {"format": "mobility-api-v1", "status": "authored-contract-not-implemented",
            "schema_dialect": "https://json-schema.org/draft/2020-12/schema", "$defs": schemas,
            "http": routes, "cli": commands,
            "fixture_schemas": [{"introduced": 3, "schema": ref("FaultSpec")},
                                {"introduced": 17, "schema": ref("ScenarioRules")},
                                {"introduced": 22, "schema": ref("EventEnvelope")},
                                {"introduced": 22, "schema": ref("EventScenarios")},
                                {"introduced": 23, "schema": ref("EventInjection")}],
            "cli_rules": {"common_options": obj({"config": since(2, TEXT)}, []),
                          "stdout": "one JSON object and newline on success; serve emits initial Ack then remains running",
                          "stderr": "sanitized JSON Error on failure; diagnostics must not contain credentials",
                          "argument_names": "snake_case schema keys become --kebab-case options; booleans are flags; list/object values use JSON",
                          "serve_lifecycle": "serve owns its port until SIGTERM; CLI common --config selects configuration, never credentials on command line"},
            "wire_rules": {"unknown_fields": "reject with 422", "unknown_query_fields": "reject with 422",
                           "malformed_json": 400, "domain_validation": 422, "not_authenticated": 401,
                           "not_authorized": 403, "missing": 404, "conflict": 409,
                           "temporary_unavailability": 503, "all_errors": "Error schema",
                           "get_body": "none", "empty_post_body": "{}", "collection_shape": "{items:[...]}",
                           "route_precedence": "literal paths take precedence over opaque-ID paths (e.g. /drivers/nearby)",
                           "auth_before_existence": "authenticate/authorize before disclosing another owner's entity",
                           "bootstrap_operator": "operator identity from configuration at authentication introduction; all operator scopes until explicit scoped configuration is introduced",
                           "financial_operation_keys": "required body operation_key; replay same success HTTP status/body; mismatched semantic payload 409",
                           "normalization": "strip surrounding name whitespace; normalize email and plate with strip+casefold; never normalize PIN or operation key"}}


def project(contract, phase):
    """No future endpoints, fields, enum values or internal phase annotations."""
    if type(phase) is not int or not 1 <= phase <= 50:
        raise ValueError("phase must be 1..50")

    def active(value):
        if isinstance(value, list):
            return [active(item) for item in value]
        if not isinstance(value, dict):
            return value
        if value.get("x-since", 1) > phase:
            return None
        result = {key: active(item) for key, item in value.items() if not key.startswith("x-")}
        if "properties" in value:
            result["properties"] = {key: active(item) for key, item in value["properties"].items()
                                    if item.get("x-since", 1) <= phase}
            result["required"] = [key for key in value.get("required", []) if key in result["properties"]]
        if "x-enum-since" in value:
            result["enum"] = [key for key, introduced in value["x-enum-since"].items() if introduced <= phase]
        return result

    result = {"format": contract["format"], "schema_dialect": contract["schema_dialect"],
              "http": [active({k: v for k, v in route.items() if k != "introduced"})
                       for route in contract["http"] if route["introduced"] <= phase],
              "cli": [active({k: v for k, v in command.items() if k != "introduced"})
                      for command in contract["cli"] if command["introduced"] <= phase],
              "fixture_schemas": [active(item["schema"]) for item in contract["fixture_schemas"] if item["introduced"] <= phase],
              "cli_rules": active(contract["cli_rules"])}
    needed = set()

    def visit(value):
        if isinstance(value, dict):
            if "$ref" in value:
                name = value["$ref"].removeprefix("#/$defs/")
                if name not in needed:
                    needed.add(name)
                    visit(active(contract["$defs"][name]))
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
    visit(result)
    result["$defs"] = {name: active(contract["$defs"][name]) for name in sorted(needed)}
    if phase < 6:
        for route in result["http"]:
            route["auth"] = "public"
    # Wire rules with later features are delivered separately in their active requirement.
    result["wire_rules"] = {key: value for key, value in contract["wire_rules"].items()
                            if key not in {"bootstrap_operator", "financial_operation_keys"} or phase >= (6 if key == "bootstrap_operator" else 17)}
    return result


def contract_issues(contract):
    """Structural sanity, not behavioural/API execution validation."""
    errors = []
    defs = contract.get("$defs", {})
    def visit(value):
        if isinstance(value, dict):
            if "$ref" in value and value["$ref"].removeprefix("#/$defs/") not in defs:
                errors.append("unresolved schema reference: " + value["$ref"])
            if value.get("type") == "object":
                if "additionalProperties" not in value:
                    errors.append("object schema lacks unknown-field rule")
                if not set(value.get("required", [])) <= set(value.get("properties", {})):
                    errors.append("required field not declared")
            for item in value.values():
                visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)
    visit(contract)
    ids, endpoints = set(), set()
    for route in contract.get("http", []):
        if route["id"] in ids or (route["method"], route["path"]) in endpoints:
            errors.append("duplicate route id or endpoint")
        ids.add(route["id"])
        endpoints.add((route["method"], route["path"]))
        if not 1 <= route["introduced"] <= 50:
            errors.append("invalid endpoint activation")
    if not ids or not defs:
        errors.append("empty API contract")
    return errors


def project_adapter(contract, phase):
    """Expose active fixture interfaces, never future failure points/operation kinds."""
    def visible(items):
        return [{k: v for k, v in item.items() if k != "introduced"}
                for item in items if item["introduced"] <= phase]
    result = {"format": contract["format"], "public_fixture_rule": contract["public_fixture_rule"]}
    settings = copy.deepcopy(contract["settings"])
    settings["environment_overrides"] = {
        name: {k: v for k, v in value.items() if k != "introduced"}
        for name, value in settings["environment_overrides"].items() if value["introduced"] <= phase}
    settings["effective_requirements"] = visible(settings["effective_requirements"])
    result["settings"] = settings
    result["machine_schemas"] = {}
    if phase >= 3:
        result["migrations"] = {k: v for k, v in contract["migrations"].items() if k != "introduced"}
        faults = {k: v for k, v in contract["transaction_faults"].items() if k != "introduced"}
        faults["points"] = visible(faults["points"])
        result["transaction_faults"] = faults
        result["machine_schemas"]["transaction_fault"] = contract["machine_schemas"]["transaction_fault"]
    if phase >= 17:
        provider = {k: v for k, v in contract["providers"].items() if k != "introduced"}
        provider["kinds"] = visible(provider["kinds"])
        provider["capture_limits"] = visible(provider["capture_limits"])
        result["providers"] = provider
        result["machine_schemas"]["scenario_rules"] = contract["machine_schemas"]["scenario_rules"]
    if phase >= 18:
        result["signatures"] = {k: v for k, v in contract["signatures"].items() if k != "introduced"}
    if phase >= 22:
        result["events"] = {k: copy.deepcopy(v) for k, v in contract["events"].items() if k not in {"introduced", "injection"}}
        result["machine_schemas"]["event_envelope"] = "api-contract.json#/$defs/EventEnvelope"
        result["machine_schemas"]["event_scenarios"] = "api-contract.json#/$defs/EventScenarios"
    if phase >= 23:
        result["events"]["injection"] = {k: copy.deepcopy(v) for k, v in contract["events"]["injection"].items() if k != "introduced"}
        result["machine_schemas"]["event_injection"] = "api-contract.json#/$defs/EventInjection"
    return result
